"""Backend compile dispatcher bridging PaperStore and the isolated latex-compiler spool."""

from __future__ import annotations

import json
import logging
import os
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID

from astroagent.errors import ServiceError
from astroagent.latex_diagnostics import (
    DEFAULT_COMPILE_TIMEOUT_SECONDS,
    MAX_COMPILE_TIMEOUT_SECONDS,
    MAX_LOG_BYTES,
    MAX_PDF_BYTES,
    heartbeat_fresh,
    spool_root,
    write_json_atomic,
)
from astroagent.paper_schemas import PaperCompileJobSummary
from astroagent.paper_store import PaperStore

LOGGER = logging.getLogger(__name__)


class PaperCompileDispatcher:
    """Dispatches frozen paper versions to the offline latex-compiler worker container."""

    def __init__(self, store: PaperStore, hub=None):
        self.store = store
        self.hub = hub
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="paper-compile")
        self._closed = False

    def is_enabled(self) -> bool:
        return os.getenv("ASTROAGENT_LATEX_ENABLED", "1") != "0"

    def is_ready(self) -> bool:
        return self.is_enabled() and heartbeat_fresh()

    def trigger(
        self,
        paper_id: UUID,
        user: dict[str, Any],
        *,
        main_file: str | None = None,
        timeout_seconds: int | None = None,
    ) -> PaperCompileJobSummary:
        if not self.is_enabled():
            raise ServiceError(503, "latex_compiler_disabled", "当前部署未启用 LaTeX 编译服务。")
        if not heartbeat_fresh():
            raise ServiceError(
                503,
                "latex_compiler_unavailable",
                "隔离 XeLaTeX 编译服务暂未就绪，请稍后重试或检查 latex-compiler 容器状态。",
            )
        timeout = int(timeout_seconds or DEFAULT_COMPILE_TIMEOUT_SECONDS)
        timeout = max(10, min(MAX_COMPILE_TIMEOUT_SECONDS, timeout))
        job, frozen_files = self.store.create_compile_job(paper_id, user, main_file=main_file)
        self._notify(paper_id, job)
        self.executor.submit(self._run_job, job, frozen_files, timeout)
        return job

    def _notify(self, paper_id: UUID, job: PaperCompileJobSummary) -> None:
        if self.hub is not None:
            try:
                self.hub.notify_compile_sync(paper_id, job)
            except Exception:
                LOGGER.debug(
                    "Failed to broadcast compile update for paper %s", paper_id, exc_info=True
                )

    def _run_job(
        self,
        job: PaperCompileJobSummary,
        frozen_files: list[tuple[str, bytes]],
        timeout_seconds: int,
    ) -> None:
        root = spool_root()
        jobs_dir = root / "jobs"
        job_dir = jobs_dir / job.id.hex
        src_dir = job_dir / "src"
        out_dir = job_dir / "out"
        try:
            src_dir.mkdir(parents=True, exist_ok=True)
            out_dir.mkdir(parents=True, exist_ok=True)
            for rel_path, content in frozen_files:
                target = (src_dir / rel_path).resolve()
                if src_dir.resolve() not in target.parents:
                    raise ValueError(f"Unsafe compile path: {rel_path}")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)

            write_json_atomic(
                job_dir / "spec.json",
                {
                    "job_id": str(job.id),
                    "paper_id": str(job.paper_id),
                    "version_id": str(job.version_id),
                    "main_file": job.main_file,
                    "engine": job.engine,
                    "timeout_seconds": timeout_seconds,
                },
            )
            write_json_atomic(job_dir / "ready", {"ts": time.time()})
            self.store.mark_compile_running(job.id)
            running_copy = job.model_copy(update={"status": "running"})
            self._notify(job.paper_id, running_copy)

            deadline = time.monotonic() + timeout_seconds + 25
            done_path = job_dir / "done"
            while not done_path.exists():
                if self._closed:
                    return
                if time.monotonic() >= deadline:
                    finished = self.store.complete_compile_job(
                        job.id,
                        job.paper_id,
                        job.version_id,
                        status="timeout",
                        pdf_bytes=None,
                        log_text="编译调度等待超时，隔离编译容器未在规定时间内返回结果。",
                        diagnostics=[],
                        error_summary="编译超时，隔离编译容器未能在规定时间内完成任务。",
                        duration_ms=int((timeout_seconds + 25) * 1000),
                        compiler_meta={"engine": "xelatex"},
                    )
                    self._notify(job.paper_id, finished)
                    return
                time.sleep(0.25)

            result_path = out_dir / "result.json"
            result_data = (
                json.loads(result_path.read_text(encoding="utf-8")) if result_path.is_file() else {}
            )
            status = str(result_data.get("status") or "failed")
            if status not in {"succeeded", "failed", "timeout"}:
                status = "failed"
            log_path = out_dir / "compile.log"
            log_text = (
                log_path.read_bytes()[:MAX_LOG_BYTES].decode("utf-8", errors="replace")
                if log_path.is_file()
                else ""
            )
            pdf_path = out_dir / "output.pdf"
            pdf_bytes: bytes | None = None
            synctex_bytes: bytes | None = None
            if status == "succeeded" and pdf_path.is_file():
                raw_pdf = pdf_path.read_bytes()
                if len(raw_pdf) <= MAX_PDF_BYTES and raw_pdf.startswith(b"%PDF-"):
                    pdf_bytes = raw_pdf
                    synctex_path = out_dir / "output.synctex.gz"
                    if synctex_path.is_file():
                        raw_sync = synctex_path.read_bytes()
                        if len(raw_sync) <= 15 * 1024 * 1024 and raw_sync.startswith(b"\x1f\x8b"):
                            synctex_bytes = raw_sync
                else:
                    status = "failed"

            diagnostics = result_data.get("diagnostics") or []
            if not isinstance(diagnostics, list):
                diagnostics = []
            error_summary = str(result_data.get("error_summary") or "")
            duration_ms = int(result_data.get("duration_ms") or 0)
            compiler_meta = result_data.get("compiler_meta") or {}
            if not isinstance(compiler_meta, dict):
                compiler_meta = {}

            finished = self.store.complete_compile_job(
                job.id,
                job.paper_id,
                job.version_id,
                status=status,
                pdf_bytes=pdf_bytes,
                synctex_bytes=synctex_bytes,
                log_text=log_text,
                diagnostics=diagnostics,
                error_summary=error_summary,
                duration_ms=duration_ms,
                compiler_meta=compiler_meta,
            )
            self._notify(job.paper_id, finished)
        except Exception as exc:
            LOGGER.exception("Paper compile job %s failed unexpectedly", job.id)
            try:
                finished = self.store.complete_compile_job(
                    job.id,
                    job.paper_id,
                    job.version_id,
                    status="failed",
                    pdf_bytes=None,
                    log_text=str(exc),
                    diagnostics=[],
                    error_summary=f"编译执行异常：{exc}",
                    duration_ms=0,
                    compiler_meta={"engine": "xelatex"},
                )
                self._notify(job.paper_id, finished)
            except Exception:
                LOGGER.debug("Failed to record compile failure", exc_info=True)
        finally:
            shutil.rmtree(job_dir, ignore_errors=True)

    def close(self) -> None:
        self._closed = True
        self.executor.shutdown(wait=False, cancel_futures=True)
