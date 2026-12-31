"""V2.7 M3 isolated multi-language sandbox client, capability registry, and workspace bridge."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from astroagent import compute_tasks
from astroagent.errors import ServiceError
from astroagent.sandbox_schemas import (
    SandboxCapabilitiesResponse,
    SandboxEnvironmentStatus,
    SandboxExecuteRequest,
    SandboxExecuteResponse,
    SandboxOutputFile,
)
from astroagent.workspace_schemas import WorkspaceScopeKind

EXECUTOR_URL = "http://plot-executor:8090"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _executor_token() -> str:
    raw = os.getenv("ASTROAGENT_PLOT_EXECUTOR_TOKEN", "").strip()
    if raw:
        return raw
    secret_path = Path("/run/secrets/executor_token")
    if secret_path.exists():
        return secret_path.read_text(encoding="utf-8").strip()
    return ""


def _call_executor(
    path: str, method: str = "GET", payload: dict | None = None, timeout: int = 65
) -> dict:
    token = _executor_token()
    if not token:
        raise ServiceError(
            503,
            "sandbox_unavailable",
            "隔离科研沙箱执行器未启用；请在开发环境启用绘图/沙箱执行器并构建沙箱镜像。",
        )
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {
        "Host": "plot-executor:8090",
        "Authorization": f"Bearer {token}",
    }
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(EXECUTOR_URL + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            err = json.loads(exc.read().decode("utf-8"))
            code = err.get("error", {}).get("code") or "sandbox_executor_error"
        except Exception:
            code = "sandbox_executor_error"
        raise ServiceError(
            exc.code if 400 <= exc.code < 600 else 503,
            code,
            f"隔离沙箱执行失败（{code}），未在宿主机回退执行。",
        ) from exc
    except Exception as exc:
        raise ServiceError(
            503,
            "sandbox_unavailable",
            "无法连接隔离科研沙箱执行器，请检查 plot-executor 与沙箱镜像状态。",
        ) from exc


class SandboxService:
    """Unified V2.7 scientific sandbox capability registry & isolated execution service."""

    def __init__(self, conversation_service, settings) -> None:
        self.service = conversation_service
        self.settings = settings
        self._recent_runs: dict[str, list[SandboxExecuteResponse]] = {}

    def capabilities(self) -> SandboxCapabilitiesResponse:
        envs: list[SandboxEnvironmentStatus] = []
        sandbox_ready = False
        image_id = ""
        isolation = ""
        versions: dict[str, str] = {}

        try:
            st = _call_executor("/v1/sandbox/status", "GET", timeout=8)
            sandbox_ready = bool(st.get("ready"))
            image_id = str(st.get("image_id") or "")
            isolation = str(st.get("isolation") or "")
            versions = dict(st.get("versions") or {})
        except ServiceError as exc:
            reason = exc.error.message
        else:
            reason = (
                ""
                if sandbox_ready
                else "尚未构建或配置多语言沙箱镜像（运行 scripts/dev.ps1 -Action BuildSandbox）"
            )

        for lang_key, label, ver_key in (
            ("python", "Python", "python"),
            ("jupyter", "Jupyter Notebook", "nbformat"),
            ("r", "R", "r"),
            ("c", "C (gcc)", "gcc"),
            ("cpp", "C++ (g++)", "g++"),
            ("fortran", "Fortran (gfortran)", "gfortran"),
        ):
            ver = versions.get(ver_key, "")
            avail = sandbox_ready and bool(ver or lang_key == "python")
            envs.append(
                SandboxEnvironmentStatus(
                    name=label,
                    available=avail,
                    version=ver,
                    isolation=isolation if avail else "",
                    reason="" if avail else reason,
                )
            )

        # Plot sandbox (Python Matplotlib + Gnuplot)
        plot_enabled = bool(getattr(self.settings, "plot_execution_enabled", False))
        envs.append(
            SandboxEnvironmentStatus(
                name="Python Plotting / Gnuplot",
                available=plot_enabled,
                version="protocol-2" if plot_enabled else "",
                isolation=isolation or "container-offline" if plot_enabled else "",
                reason="" if plot_enabled else "绘图执行器未启用",
            )
        )

        # SQL / ADQL
        envs.append(
            SandboxEnvironmentStatus(
                name="SQL / ADQL",
                available=True,
                version="sqlglot + read-only PostgreSQL",
                isolation="read-only-service",
            )
        )

        # LaTeX compiler
        latex_enabled = os.getenv("ASTROAGENT_LATEX_ENABLED") == "1"
        envs.append(
            SandboxEnvironmentStatus(
                name="LaTeX (XeLaTeX)",
                available=latex_enabled,
                version="TeX Live offline" if latex_enabled else "",
                isolation="network-none-spool" if latex_enabled else "",
                reason="" if latex_enabled else "LaTeX 编译容器未启用",
            )
        )

        # PeTar & REBOUND compute worker
        engines = compute_tasks.worker_engines() if compute_tasks.enabled() else []
        for eng_id, eng_label in (("rebound", "REBOUND (N-body)"), ("petar", "PeTar (N-body)")):
            ok = eng_id in engines
            envs.append(
                SandboxEnvironmentStatus(
                    name=eng_label,
                    available=ok,
                    version="isolated compute-worker" if ok else "",
                    isolation="network-none-spool" if ok else "",
                    reason="" if ok else "计算 Worker 未启用或未就绪",
                )
            )

        return SandboxCapabilitiesResponse(
            sandbox_ready=sandbox_ready,
            image_id=image_id,
            isolation=isolation,
            environments=envs,
        )

    def execute(
        self,
        scope_kind: WorkspaceScopeKind,
        scope_id: str,
        req: SandboxExecuteRequest,
        *,
        author_id: str | None = None,
        publish_on_success: bool = False,
        validate_outputs: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> SandboxExecuteResponse:
        exec_id = str(uuid4())
        ws = getattr(self.service, "workspace", None)
        input_files: dict[str, str] = {}

        paths = list(req.input_paths)
        ids = list(req.input_file_ids)
        store = getattr(getattr(self.service, "runs", None), "store", None)
        by_id, by_path = {}, {}
        # Only the artifacts from this run are eligible, even in a shared project.
        if req.run_id and store is not None and (paths or ids or "/input/" in req.code):
            snap = store.get_run(req.run_id)
            owner = snap.project_id if scope_kind == "project" else snap.conversation_id
            if owner != scope_id:
                raise ServiceError(404, "run_not_found", "当前工作区没有该运行。")
            for art in snap.artifacts:
                if not art.preview_url or (art.source_ref or {}).get("type") == "catalog_plot":
                    continue
                by_id[art.id] = art
                if art.path:
                    by_path[art.path] = art
            # Literal references only. Never mount unrelated files or infer
            # access to project documents from code supplied by the model.
            for name in re.findall(
                r"""["']/input/([A-Za-z0-9._\-\u4e00-\u9fff ()\[\]+]{1,120})["']""", req.code
            ):
                if any(Path(path).name == name for path in by_path) and not any(
                    Path(path).name == name for path in paths
                ):
                    paths.append("/input/" + name)

        total = 0

        def mount(path, raw):
            nonlocal total
            name = Path(path).name
            if (
                not re.fullmatch(r"[A-Za-z0-9._\-\u4e00-\u9fff ()\[\]+]{1,120}", name)
                or len(name.encode("utf-8")) > 255
                or ".." in name
                or name == "."
            ):
                raise ServiceError(
                    422,
                    "sandbox_input_name",
                    f"无法挂载 {name}，请使用中英文、数字或安全文件名字符命名。",
                )
            encoded = base64.b64encode(raw).decode("ascii")
            if name in input_files:
                if input_files[name] != encoded:
                    raise ServiceError(409, "sandbox_input_conflict", f"不同输入文件同名：{name}。")
                return
            total += len(raw)
            if len(raw) > 2 * 1024**2 or total > 4 * 1024**2 or len(input_files) >= 20:
                raise ServiceError(
                    413,
                    "sandbox_inputs_too_large",
                    f"{name} 超出沙箱输入限制（单个 2 MiB、合计 4 MiB、最多 20 个）。",
                )
            input_files[name] = encoded

        def mount_artifact(art):
            raw, _, _ = store.get_artifact_content(req.run_id, art.id)
            if art.sha256 and hashlib.sha256(raw).hexdigest() != art.sha256:
                raise ServiceError(409, "sandbox_input_changed", "运行产物内容与记录不一致。")
            mount(art.path or art.title, raw)

        if paths:
            from astroagent.workspace_files import normalize_workspace_path

            workspace = (
                {f.path: f.id for f in ws.list_tree(scope_kind, scope_id).files} if ws else {}
            )
            for requested in dict.fromkeys(paths):
                path = normalize_workspace_path(
                    requested.removeprefix("/input/").removeprefix("/output/")
                )
                art = by_path.get(path)
                if art is None and "/" not in path:
                    matches = [a for key, a in by_path.items() if Path(key).name == path]
                    if len(matches) > 1:
                        raise ServiceError(
                            409,
                            "sandbox_input_ambiguous",
                            f"存在同名产物 {path}，请使用完整路径或产物 ID。",
                        )
                    art = next(iter(matches), None)
                if art:
                    mount_artifact(art)
                elif path in workspace:
                    ids.append(workspace[path])
                else:
                    raise ServiceError(
                        404,
                        "sandbox_input_missing",
                        f"未找到输入文件 {path}，请核对上一步 outputs 中的路径或 ID。",
                    )
        for fid in dict.fromkeys(ids):
            if fid in by_id:
                mount_artifact(by_id[fid])
                continue
            if ws is None:
                raise ServiceError(404, "sandbox_input_missing", "找不到输入文件。")
            detail = ws.get_file(scope_kind, scope_id, fid, full_text=True)
            if detail.binary:
                raise ServiceError(
                    422, "sandbox_binary_input", "二进制输入请使用本次运行产物的路径或 ID。"
                )
            mount(detail.file.path, detail.content.encode("utf-8"))

        code_text = req.code
        loaded_from_workspace = False
        if not code_text.strip():
            if ws is not None and req.entry_path:
                from astroagent.workspace_files import normalize_workspace_path

                norm_entry = normalize_workspace_path(req.entry_path)
                tree = ws.list_tree(scope_kind, scope_id)
                match = next((f for f in tree.files if f.path == norm_entry), None)
                if match is None:
                    raise ServiceError(
                        404,
                        "workspace_file_not_found",
                        f"找不到待运行的工作区脚本 {norm_entry}；请提供 code 或先创建该文件。",
                    )
                entry_detail = ws.get_file(scope_kind, scope_id, match.id, full_text=True)
                code_text = entry_detail.content
                loaded_from_workspace = True
            else:
                raise ServiceError(
                    422,
                    "sandbox_empty_code",
                    "请提供可执行代码（code），或指定已存在于工作区的脚本路径（entry_path）。",
                )

        # Save source script to workspace before executing if new code and entry_path provided.
        if ws is not None and req.entry_path and req.save_outputs and not loaded_from_workspace:
            ws.write_file(
                scope_kind,
                scope_id,
                path=req.entry_path,
                content=code_text,
                summary=f"终端执行入口（{req.language}）",
                author_kind="user" if author_id else "agent",
                author_id=author_id,
                run_id=req.run_id,
                step_id=req.step_id,
            )

        code_bytes = code_text.encode("utf-8")
        payload = {
            "language": req.language,
            "code": code_text,
            "code_sha256": hashlib.sha256(code_bytes).hexdigest(),
            "inputs": input_files,
        }
        # A 409 plot_executor_busy is emitted before the single-slot executor
        # admits or records the request. Keep the same ID and payload and wait
        # inside this tool call: re-running the whole tool would stage files twice.
        # No replay on a timeout, lost response, duplicate ID or execution failure.
        from astroagent.agent_runtime_hooks import active_run_hooks

        hooks = active_run_hooks.get()
        queued = False
        while True:
            if hooks is not None and hooks.stop_event.is_set():
                raise ServiceError(409, "generation_stopped", "已停止当前任务。")
            try:
                result = _call_executor(
                    f"/v1/sandbox/runs/{exec_id}", "POST", payload=payload, timeout=70
                )
                break
            except ServiceError as exc:
                if (
                    hooks is None
                    or hooks.run_id != req.run_id
                    or exc.status_code != 409
                    or exc.error.code != "plot_executor_busy"
                ):
                    raise
                if not queued and store is not None:
                    label = "等待空闲沙箱，随后自动执行"
                    store.append_event(
                        req.run_id,
                        event_type="step.progress",
                        step_id=req.step_id,
                        summary=label,
                        payload={"phase": "sandbox_queue", "label": label},
                    )
                queued = True
                if hooks.stop_event.wait(1.0):
                    raise ServiceError(409, "generation_stopped", "已停止当前任务。") from exc
        status = result.get("status") or {}
        # Escape NUL visibly in the textual console view before storing JSON/text in
        # PostgreSQL. File contents, hashes and the process exit code are not changed.
        stdout = str(result.get("stdout") or "").replace("\x00", "␀")
        stderr = str(result.get("stderr") or "").replace("\x00", "␀")
        raw_files = result.get("files") or {}
        # Built-in document generation is atomic: failed attempts may have
        # produced temporary files, but none are registered as final artifacts.
        if publish_on_success:
            if int(status.get("exit_code", 1)) != 0:
                raw_files = {}
            elif validate_outputs is not None:
                try:
                    validate_outputs(stdout, raw_files)
                except (ValueError, TypeError, KeyError) as exc:
                    raw_files = {}
                    status = {**status, "exit_code": 1}
                    stderr += f"\n交付物未通过发布前验证：{exc}"

        saved_outputs: list[SandboxOutputFile] = []
        recorded_artifact_urls: dict[str, dict[str, str]] = {}
        mime_by_ext = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
            ".svg": "image/svg+xml",
            ".pdf": "application/pdf",
            ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ".html": "text/html; charset=utf-8",
            ".htm": "text/html; charset=utf-8",
            ".csv": "text/csv; charset=utf-8",
            ".md": "text/markdown; charset=utf-8",
            ".json": "application/json",
            ".zip": "application/zip",
            ".ipynb": "application/x-ipynb+json",
        }
        for rel_name, meta in raw_files.items():
            raw = base64.b64decode(meta["base64"])
            sha = str(meta.get("sha256") or hashlib.sha256(raw).hexdigest())
            ws_fid: str | None = None
            ws_ver: int | None = None
            lower_rel = rel_name.lower()
            ext = Path(lower_rel).suffix
            is_image_ext = ext in (".png", ".svg", ".jpg", ".jpeg", ".webp")
            target_path = (
                f"figures/{rel_name}"
                if is_image_ext
                else f"notebooks/{rel_name}"
                if ext == ".ipynb"
                else f"results/{rel_name}"
            )
            detected_mime = mime_by_ext.get(ext, "application/octet-stream")
            if ws is not None and req.save_outputs:
                is_binary_doc = ext in (
                    ".pptx",
                    ".docx",
                    ".xlsx",
                    ".pdf",
                    ".zip",
                    ".png",
                    ".jpg",
                    ".jpeg",
                    ".webp",
                )
                if not is_binary_doc:
                    try:
                        text_val = raw.decode("utf-8")
                    except UnicodeDecodeError:
                        is_binary_doc = True
                    else:
                        item, _ = ws.write_file(
                            scope_kind,
                            scope_id,
                            path=target_path,
                            content=text_val,
                            summary=f"沙箱运行输出（{req.language}）",
                            author_kind="agent",
                            run_id=req.run_id,
                            step_id=req.step_id,
                        )
                        ws_fid, ws_ver = item.id, item.current_version
                        if (
                            ext in (".svg", ".html", ".htm")
                            and req.run_id
                            and getattr(self.service, "runs", None) is not None
                        ):
                            art_kind = "figure" if ext == ".svg" else "report"
                            art, _ = self.service.runs.store.record_artifact(
                                req.run_id,
                                kind=art_kind,
                                title=rel_name,
                                path=target_path,
                                step_id=req.step_id,
                                mime_type=detected_mime,
                                content_bytes=raw,
                                source_ref={"type": "workspace", "file_id": item.id},
                                binary=False,
                            )
                            if art.preview_url:
                                recorded_artifact_urls[target_path] = {
                                    "artifact_id": art.id,
                                    "preview_url": art.preview_url,
                                    "download_url": f"{art.preview_url}?download=1",
                                }
                if is_binary_doc:
                    # Binary deliverables (PPTX, DOCX, XLSX, PDF, PNG, etc.) persisted in
                    # content-addressed run artifact store.
                    if req.run_id and getattr(self.service, "runs", None) is not None:
                        art_kind = (
                            "figure" if is_image_ext else ("report" if ext == ".pdf" else "file")
                        )
                        art, _ = self.service.runs.store.record_artifact(
                            req.run_id,
                            kind=art_kind,
                            title=rel_name,
                            path=target_path,
                            step_id=req.step_id,
                            mime_type=detected_mime,
                            content_bytes=raw,
                            binary=True,
                        )
                        ws_fid = art.id
                        if art.preview_url:
                            recorded_artifact_urls[target_path] = {
                                "artifact_id": art.id,
                                "preview_url": art.preview_url,
                                "download_url": f"{art.preview_url}?download=1",
                            }
            art_meta = recorded_artifact_urls.get(target_path) or {}
            saved_outputs.append(
                SandboxOutputFile(
                    path=target_path,
                    sha256=sha,
                    size_bytes=len(raw),
                    workspace_file_id=ws_fid,
                    workspace_version=ws_ver,
                    artifact_id=art_meta.get("artifact_id"),
                    preview_url=art_meta.get("preview_url"),
                    download_url=art_meta.get("download_url"),
                )
            )

        history = self._recent_runs.setdefault(f"{scope_kind}:{scope_id}", [])
        attempt_no = 1
        if req.parent_exec_id:
            prev = next((r for r in history if r.exec_id == req.parent_exec_id), None)
            if prev:
                attempt_no = prev.attempt + 1

        response = SandboxExecuteResponse(
            exec_id=exec_id,
            attempt=attempt_no,
            language=req.language,
            command=str(status.get("command") or req.language),
            cwd="/output",
            mounted_inputs=[f"/input/{name}" for name in input_files],
            exit_code=int(status.get("exit_code", 1)),
            wall_ms=int(status.get("wall_ms") or 0),
            peak_rss_kb=int(status.get("peak_rss_kb") or 0),
            stdout=stdout,
            stderr=stderr,
            versions=dict(status.get("versions") or {}),
            image_id=str(result.get("image_id") or ""),
            isolation=str(result.get("isolation") or ""),
            outputs=saved_outputs,
            created_at=_now_iso(),
        )
        history.append(response)
        if len(history) > 40:
            del history[:-40]
        return response

    def list_runs(
        self, scope_kind: WorkspaceScopeKind, scope_id: str
    ) -> list[SandboxExecuteResponse]:
        return list(reversed(self._recent_runs.get(f"{scope_kind}:{scope_id}", [])))

    def execute_tool(
        self,
        tool_name: str,
        args: dict[str, Any],
        *,
        project_id: str | None,
        conversation_id: str,
        run_id: str,
        step_id: str | None = None,
    ) -> dict[str, Any]:
        scope_kind: WorkspaceScopeKind = "project" if project_id else "conversation"
        scope_id = project_id or conversation_id
        if tool_name == "sandbox_capabilities":
            return {"status": "success", **self.capabilities().model_dump(mode="json")}
        if tool_name in ("sandbox_execute", "sandbox_run_notebook"):
            lang = (
                "jupyter"
                if tool_name == "sandbox_run_notebook"
                else str(args.get("language") or "python")
            )
            req = SandboxExecuteRequest(
                language=lang,
                code=str(args.get("code") or ""),
                entry_path=str(args.get("entry_path") or ""),
                input_file_ids=list(args.get("input_file_ids") or ()),
                input_paths=list(args.get("input_paths") or ()),
                save_outputs=bool(args.get("save_outputs", True)),
                run_id=run_id,
                step_id=step_id,
            )
            res = self.execute(scope_kind, scope_id, req)
            return {
                "status": "success" if res.exit_code == 0 else "error",
                "exec_id": res.exec_id,
                "exit_code": res.exit_code,
                "wall_ms": res.wall_ms,
                "mounted_inputs": res.mounted_inputs,
                "stdout": res.stdout[:12000],
                "stderr": res.stderr[:8000],
                "outputs": [
                    {
                        **o.model_dump(mode="json"),
                        **(
                            {"next_input": f"/input/{Path(o.path).name}"}
                            if o.workspace_file_id
                            else {}
                        ),
                    }
                    for o in res.outputs
                ],
                "versions": res.versions,
            }
        if tool_name in ("create_presentation", "create_document", "create_spreadsheet"):
            from astroagent.deliverable_tools import execute_deliverable_tool

            return execute_deliverable_tool(
                self,
                tool_name,
                args,
                project_id=project_id,
                conversation_id=conversation_id,
                run_id=run_id,
                step_id=step_id,
            )
        raise ServiceError(400, "unsupported_sandbox_tool", f"不支持的沙箱工具：{tool_name}")
