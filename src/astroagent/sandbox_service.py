"""V2.7 M3 isolated multi-language sandbox client, capability registry, and workspace bridge."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import urllib.error
import urllib.request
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
    ) -> SandboxExecuteResponse:
        exec_id = str(uuid4())
        ws = getattr(self.service, "workspace", None)
        input_files: dict[str, str] = {}

        # Attach requested workspace files (by file_id or relative path) AND binary run
        # artifacts read-only into /input.
        if (
            ws is not None or (req.run_id and getattr(self.service, "runs", None) is not None)
        ) and (req.input_file_ids or req.input_paths):
            resolved_ids: list[str] = list(req.input_file_ids)
            unmatched_paths: list[str] = []
            if ws is not None and req.input_paths:
                from astroagent.workspace_files import normalize_workspace_path

                tree = ws.list_tree(scope_kind, scope_id)
                by_path = {f.path: f.id for f in tree.files}
                for raw_path in req.input_paths:
                    try:
                        norm = normalize_workspace_path(str(raw_path))
                    except ServiceError:
                        continue
                    fid_match = by_path.get(norm)
                    if fid_match:
                        if fid_match not in resolved_ids:
                            resolved_ids.append(fid_match)
                    else:
                        unmatched_paths.append(norm)
            elif req.input_paths:
                unmatched_paths.extend(
                    str(p).strip().lstrip("/") for p in req.input_paths if str(p).strip()
                )

            def _safe_input_name(raw_name: str, fallback_idx: int) -> str:
                import re as _re

                cleaned = _re.sub(r"[^A-Za-z0-9._-]+", "_", raw_name).strip("._-")
                if not cleaned or cleaned in (".", ".."):
                    cleaned = f"input_{fallback_idx}.dat"
                return cleaned[:120]

            total_in_bytes = 0
            if ws is not None:
                for idx_f, fid in enumerate(resolved_ids):
                    try:
                        detail = ws.get_file(scope_kind, scope_id, fid, full_text=True)
                        if not detail.binary:
                            raw_bytes = detail.content.encode("utf-8")
                            if (
                                len(raw_bytes) <= 2 * 1024 * 1024
                                and total_in_bytes + len(raw_bytes) <= 4 * 1024 * 1024
                            ):
                                safe_name = _safe_input_name(Path(detail.file.path).name, idx_f)
                                input_files[safe_name] = base64.b64encode(raw_bytes).decode("ascii")
                                total_in_bytes += len(raw_bytes)
                    except ServiceError:
                        continue

            # Resolve binary figures/artifacts (e.g., PNG charts generated earlier in the
            # run) into /input/.
            if unmatched_paths and req.run_id and getattr(self.service, "runs", None) is not None:
                try:
                    snap = self.service.runs.store.get_run(req.run_id)
                    arts_by_path: dict[str, Any] = {}
                    arts_by_name: dict[str, Any] = {}
                    for art in snap.artifacts:
                        if art.path:
                            arts_by_path[art.path.lstrip("/")] = art
                            arts_by_name[Path(art.path).name] = art
                        if art.title:
                            arts_by_name[art.title] = art
                    for idx_u, want in enumerate(unmatched_paths):
                        art = arts_by_path.get(want) or arts_by_name.get(Path(want).name)
                        if art is None:
                            continue
                        content_hit = self.service.runs.store.get_artifact_content(
                            req.run_id, art.id
                        )
                        if not content_hit:
                            continue
                        raw_bytes, _, _ = content_hit
                        if (
                            raw_bytes
                            and len(raw_bytes) <= 2 * 1024 * 1024
                            and total_in_bytes + len(raw_bytes) <= 4 * 1024 * 1024
                        ):
                            safe_name = _safe_input_name(
                                Path(art.path or art.title or want).name, idx_u + 100
                            )
                            if safe_name and safe_name not in input_files:
                                input_files[safe_name] = base64.b64encode(raw_bytes).decode("ascii")
                                total_in_bytes += len(raw_bytes)
                except Exception:
                    pass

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
        result = _call_executor(f"/v1/sandbox/runs/{exec_id}", "POST", payload=payload, timeout=70)
        status = result.get("status") or {}
        # Escape NUL visibly in the textual console view before storing JSON/text in
        # PostgreSQL. File contents, hashes and the process exit code are not changed.
        stdout = str(result.get("stdout") or "").replace("\x00", "␀")
        stderr = str(result.get("stderr") or "").replace("\x00", "␀")
        raw_files = result.get("files") or {}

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
            mounted_inputs: list[str] = []
            ws = getattr(self.service, "workspace", None)
            if ws is not None and (req.input_file_ids or req.input_paths):
                for raw_path in req.input_paths:
                    name_part = Path(str(raw_path)).name
                    if name_part and f"/input/{name_part}" not in mounted_inputs:
                        mounted_inputs.append(f"/input/{name_part}")
            return {
                "status": "success" if res.exit_code == 0 else "error",
                "exec_id": res.exec_id,
                "exit_code": res.exit_code,
                "wall_ms": res.wall_ms,
                "mounted_inputs": mounted_inputs,
                "stdout": res.stdout[:12000],
                "stderr": res.stderr[:8000],
                "outputs": [o.model_dump(mode="json") for o in res.outputs],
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
