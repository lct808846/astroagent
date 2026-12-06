"""Isolated offline XeLaTeX / BibTeX compile worker.

Runs inside a dedicated container with network_mode: none, read-only rootfs,
dropped capabilities, disabled shell-escape, and per-job ephemeral /tmp scratch.
"""

from __future__ import annotations

import fcntl
import gzip
import json
import os
import re
import resource
import shutil
import signal
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory

try:
    from astroagent.latex_diagnostics import (
        DEFAULT_COMPILE_TIMEOUT_SECONDS,
        MAX_COMPILE_TIMEOUT_SECONDS,
        MAX_LOG_BYTES,
        MAX_PDF_BYTES,
        parse_latex_log,
        spool_root,
        summarize_diagnostics,
        write_json_atomic,
    )
except ImportError:
    from latex_diagnostics import (  # type: ignore[no-redef]
        DEFAULT_COMPILE_TIMEOUT_SECONDS,
        MAX_COMPILE_TIMEOUT_SECONDS,
        MAX_LOG_BYTES,
        MAX_PDF_BYTES,
        parse_latex_log,
        spool_root,
        summarize_diagnostics,
        write_json_atomic,
    )

JOB_ID_RE = re.compile(r"^[0-9a-f]{32}$")
MAX_JOB_SOURCE_BYTES = 100 * 1024 * 1024
MAX_JOB_FILES = 260
MAX_SYNCTEX_COMPRESSED_BYTES = 15 * 1024 * 1024
MAX_SYNCTEX_UNCOMPRESSED_BYTES = 80 * 1024 * 1024


def _validate_synctex_gz(path: Path) -> bool:
    """Validate synctex.gz header, compressed size (<=15 MiB), and uncompressed size (<=80 MiB)."""
    try:
        size = path.stat().st_size
        if size <= 2 or size > MAX_SYNCTEX_COMPRESSED_BYTES:
            return False
        with path.open("rb") as fh:
            if fh.read(2) != b"\x1f\x8b":
                return False
        total = 0
        with gzip.open(path, "rb") as gz:
            while True:
                chunk = gz.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_SYNCTEX_UNCOMPRESSED_BYTES:
                    return False
        return total > 0
    except Exception:
        return False


def probe_compiler_meta() -> dict[str, str]:
    meta: dict[str, str] = {"engine": "xelatex", "shell_escape": "disabled", "network": "none"}
    for key, cmd in (
        ("xelatex_version", ["xelatex", "--version"]),
        ("bibtex_version", ["bibtex", "--version"]),
    ):
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            first_line = (proc.stdout or proc.stderr or "").splitlines()
            if first_line:
                meta[key] = first_line[0].strip()[:200]
        except Exception:
            meta[key] = "unavailable"
    return meta


def _apply_child_limits() -> None:
    # Limit single file write size (64 MiB) and CPU time to guard against runaway TeX loops.
    fsize_limit = 64 * 1024 * 1024
    with suppress(ValueError, OSError):
        resource.setrlimit(resource.RLIMIT_FSIZE, (fsize_limit, fsize_limit))
    with suppress(ValueError, OSError):
        resource.setrlimit(
            resource.RLIMIT_CPU, (MAX_COMPILE_TIMEOUT_SECONDS, MAX_COMPILE_TIMEOUT_SECONDS)
        )


def _safe_copy_sources(src_root: Path, work_dir: Path) -> set[str]:
    known: set[str] = set()
    total_bytes = 0
    file_count = 0
    src_resolved = src_root.resolve()
    work_resolved = work_dir.resolve()
    for item in sorted(src_resolved.rglob("*")):
        if item.is_symlink():
            raise ValueError("Symlinks are forbidden inside compile workspace")
        rel = item.relative_to(src_resolved)
        if any(part in ("", ".", "..") for part in rel.parts):
            raise ValueError("Invalid relative path in compile workspace")
        target = (work_resolved / rel).resolve()
        if target != work_resolved and work_resolved not in target.parents:
            raise ValueError("Resolved target escapes compile workspace")
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        file_count += 1
        if file_count > MAX_JOB_FILES:
            raise ValueError("Compile workspace exceeds file count limit")
        size = item.stat().st_size
        total_bytes += size
        if total_bytes > MAX_JOB_SOURCE_BYTES:
            raise ValueError("Compile workspace exceeds byte limit")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target)
        known.add(rel.as_posix())
    return known


def _run_subprocess(
    cmd: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    deadline: float,
    root: Path,
    job_dir: Path,
) -> tuple[int | None, str, bool]:
    """Run one TeX/BibTeX pass with process-group deadline enforcement."""
    stdout_chunks: list[bytes] = []
    captured = 0
    timed_out = False
    with subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        close_fds=True,
        start_new_session=True,
        preexec_fn=_apply_child_limits,
    ) as proc:
        assert proc.stdout is not None
        os.set_blocking(proc.stdout.fileno(), False)
        try:
            while True:
                (root / "heartbeat").touch()
                (job_dir / "heartbeat").touch()
                with suppress(BlockingIOError):
                    chunk = proc.stdout.read(16384)
                    if chunk:
                        if captured < MAX_LOG_BYTES:
                            keep = chunk[: MAX_LOG_BYTES - captured]
                            stdout_chunks.append(keep)
                            captured += len(keep)
                if proc.poll() is not None:
                    # Drain any remaining buffered output
                    while True:
                        try:
                            rem = proc.stdout.read(16384)
                        except BlockingIOError:
                            break
                        if not rem:
                            break
                        if captured < MAX_LOG_BYTES:
                            keep = rem[: MAX_LOG_BYTES - captured]
                            stdout_chunks.append(keep)
                            captured += len(keep)
                    break
                if time.monotonic() >= deadline:
                    timed_out = True
                    break
                time.sleep(0.1)
        finally:
            with suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGKILL)
            with suppress(Exception):
                proc.wait(timeout=5)
    output_text = b"".join(stdout_chunks).decode("utf-8", errors="replace")
    return (None if timed_out else proc.returncode), output_text, timed_out


def _needs_bibtex(aux_path: Path) -> bool:
    if not aux_path.is_file():
        return False
    try:
        text = aux_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return "\\bibdata{" in text and ("\\citation{" in text or "\\abx@aux@cite" in text)


def _needs_rerun(log_text: str) -> bool:
    needles = (
        "Rerun to get cross-references right",
        "Label(s) may have changed",
        "There were undefined references",
        "Citation(s) may have changed",
        "Rerun LaTeX",
    )
    return any(needle in log_text for needle in needles)


def execute_job(root: Path, job_dir: Path, compiler_meta: dict[str, str]) -> None:
    if (job_dir / "done").exists():
        return
    out_dir = job_dir / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    if (job_dir / "started").exists():
        write_json_atomic(
            out_dir / "result.json",
            {
                "status": "failed",
                "exit_code": None,
                "duration_ms": 0,
                "diagnostics": [],
                "error_summary": "编译任务因容器重启被中断，请重新发起编译。",
                "passes": [],
                "compiler_meta": compiler_meta,
            },
        )
        write_json_atomic(job_dir / "done", {"status": "failed"})
        return

    write_json_atomic(job_dir / "started", {"ts": time.time()})
    started_mono = time.monotonic()

    try:
        spec = json.loads((job_dir / "spec.json").read_text(encoding="utf-8"))
        main_file = str(spec["main_file"]).replace("\\", "/").lstrip("/")
        engine = str(spec.get("engine") or "xelatex")
        if engine != "xelatex":
            raise ValueError(f"Unsupported engine: {engine}")
        timeout_seconds = int(spec.get("timeout_seconds") or DEFAULT_COMPILE_TIMEOUT_SECONDS)
        timeout_seconds = max(5, min(MAX_COMPILE_TIMEOUT_SECONDS, timeout_seconds))
    except Exception as exc:
        write_json_atomic(
            out_dir / "result.json",
            {
                "status": "failed",
                "exit_code": None,
                "duration_ms": 0,
                "diagnostics": [],
                "error_summary": f"编译任务参数无效：{exc}",
                "passes": [],
                "compiler_meta": compiler_meta,
            },
        )
        write_json_atomic(job_dir / "done", {"status": "failed"})
        return

    deadline = started_mono + timeout_seconds
    log_sections: list[str] = []
    passes: list[dict[str, object]] = []
    status = "failed"
    exit_code: int | None = None
    fallback_error = ""
    known_files: set[str] = set()

    with TemporaryDirectory(prefix="latex-job-", dir="/tmp") as tmp_root_str:
        tmp_root = Path(tmp_root_str)
        work_dir = tmp_root / "work"
        home_dir = tmp_root / "home"
        cache_dir = tmp_root / "cache"
        texmf_var = tmp_root / "texmf-var"
        for d in (work_dir, home_dir, cache_dir, texmf_var):
            d.mkdir(parents=True, exist_ok=True)

        try:
            known_files = _safe_copy_sources(job_dir / "src", work_dir)
            main_rel = Path(main_file)
            if main_rel.is_absolute() or ".." in main_rel.parts:
                raise ValueError("Invalid main_file path")
            main_target = (work_dir / main_rel).resolve()
            if work_dir.resolve() not in main_target.parents or not main_target.is_file():
                raise ValueError(f"主编译文件不存在：{main_file}")

            run_cwd = main_target.parent
            main_name = main_target.name
            main_stem = main_target.stem

            env = {
                "PATH": "/usr/local/bin:/usr/bin:/bin",
                "HOME": str(home_dir),
                "XDG_CACHE_HOME": str(cache_dir),
                "TEXMFVAR": str(texmf_var),
                "TEXMFCNF": "/etc/astroagent-latex:",
                "LANG": "C.UTF-8",
                "LC_ALL": "C.UTF-8",
                "max_print_line": "1000",
                "openin_any": "p",
                "openout_any": "p",
                "shell_escape": "f",
            }
            xelatex_cmd = [
                "xelatex",
                "-no-shell-escape",
                "-interaction=nonstopmode",
                "-file-line-error",
                "-halt-on-error",
                "-synctex=1",
                main_name,
            ]

            # Pass 1: XeLaTeX
            rc, out1, timed_out = _run_subprocess(
                xelatex_cmd, cwd=run_cwd, env=env, deadline=deadline, root=root, job_dir=job_dir
            )
            exit_code = rc
            last_xelatex_out = out1
            bibtex_out = ""
            passes.append({"step": "xelatex-1", "exit_code": rc, "timed_out": timed_out})
            log_sections.append(f"=== Pass 1: xelatex {main_name} ===\n{out1}")

            if timed_out:
                status = "timeout"
            elif rc == 0:
                ran_bibtex = False
                aux_path = run_cwd / f"{main_stem}.aux"
                if _needs_bibtex(aux_path):
                    b_rc, b_out, b_to = _run_subprocess(
                        ["bibtex", main_stem],
                        cwd=run_cwd,
                        env=env,
                        deadline=deadline,
                        root=root,
                        job_dir=job_dir,
                    )
                    bibtex_out = b_out
                    passes.append({"step": "bibtex", "exit_code": b_rc, "timed_out": b_to})
                    log_sections.append(f"=== BibTeX: bibtex {main_stem} ===\n{b_out}")
                    ran_bibtex = True
                    if b_to:
                        status = "timeout"

                if status != "timeout":
                    # Pass 2 if bibtex ran or cross-refs need rerun
                    need_pass2 = ran_bibtex or _needs_rerun(out1)
                    if need_pass2:
                        rc2, out2, to2 = _run_subprocess(
                            xelatex_cmd,
                            cwd=run_cwd,
                            env=env,
                            deadline=deadline,
                            root=root,
                            job_dir=job_dir,
                        )
                        exit_code = rc2
                        last_xelatex_out = out2
                        passes.append({"step": "xelatex-2", "exit_code": rc2, "timed_out": to2})
                        log_sections.append(f"=== Pass 2: xelatex {main_name} ===\n{out2}")
                        if to2:
                            status = "timeout"
                        elif rc2 == 0 and (ran_bibtex or _needs_rerun(out2)):
                            rc3, out3, to3 = _run_subprocess(
                                xelatex_cmd,
                                cwd=run_cwd,
                                env=env,
                                deadline=deadline,
                                root=root,
                                job_dir=job_dir,
                            )
                            exit_code = rc3
                            last_xelatex_out = out3
                            passes.append({"step": "xelatex-3", "exit_code": rc3, "timed_out": to3})
                            log_sections.append(f"=== Pass 3: xelatex {main_name} ===\n{out3}")
                            if to3:
                                status = "timeout"

            # Append full .log file if present for richest diagnostics
            tex_log_path = run_cwd / f"{main_stem}.log"
            tex_log_text = ""
            if tex_log_path.is_file():
                tex_log_text = tex_log_path.read_bytes()[:MAX_LOG_BYTES].decode(
                    "utf-8", errors="replace"
                )

            pdf_path = run_cwd / f"{main_stem}.pdf"
            if status != "timeout" and exit_code == 0 and pdf_path.is_file():
                pdf_size = pdf_path.stat().st_size
                if pdf_size > MAX_PDF_BYTES:
                    status = "failed"
                    fallback_error = "生成的 PDF 超过 50 MiB 上限。"
                else:
                    header = pdf_path.read_bytes()[:5]
                    if header != b"%PDF-":
                        status = "failed"
                        fallback_error = "编译产物不是有效的 PDF 文件。"
                    else:
                        shutil.copy2(pdf_path, out_dir / "output.pdf")
                        synctex_path = run_cwd / f"{main_stem}.synctex.gz"
                        if synctex_path.is_file() and _validate_synctex_gz(synctex_path):
                            shutil.copy2(synctex_path, out_dir / "output.synctex.gz")
                        status = "succeeded"
            elif status != "timeout":
                status = "failed"

            combined_log = "\n\n".join(log_sections)
            if tex_log_text:
                combined_log = f"{combined_log}\n\n=== {main_stem}.log ===\n{tex_log_text}"
            combined_bytes = combined_log.encode("utf-8", errors="replace")[:MAX_LOG_BYTES]
            (out_dir / "compile.log").write_bytes(combined_bytes)

            # Parse only the final XeLaTeX pass (+ final .log + BibTeX output) so
            # resolved Pass-1 undefined-reference/rerun notices never pollute diagnostics.
            final_diag_input = "\n".join(
                part for part in (last_xelatex_out, bibtex_out, tex_log_text) if part
            )
            diagnostics = parse_latex_log(
                final_diag_input,
                main_file=main_file,
                known_files=known_files,
            )
            error_summary = summarize_diagnostics(status, diagnostics, fallback_error)

        except Exception as exc:
            status = "failed"
            diagnostics = []
            error_summary = str(exc) or "编译执行失败。"
            (out_dir / "compile.log").write_text(error_summary, encoding="utf-8")

    duration_ms = int((time.monotonic() - started_mono) * 1000)
    result_payload = {
        "status": status,
        "exit_code": exit_code,
        "duration_ms": duration_ms,
        "diagnostics": diagnostics,
        "error_summary": error_summary,
        "passes": passes,
        "compiler_meta": compiler_meta,
    }
    write_json_atomic(out_dir / "result.json", result_payload)
    write_json_atomic(job_dir / "done", {"status": status, "duration_ms": duration_ms})


def main() -> None:
    root = spool_root()
    jobs_dir = root / "jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    compiler_meta = probe_compiler_meta()
    write_json_atomic(root / "compiler_meta.json", compiler_meta)

    with (root / "worker.lock").open("w") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        while True:
            (root / "heartbeat").touch()
            for entry in sorted(jobs_dir.iterdir()):
                if (
                    entry.is_dir()
                    and JOB_ID_RE.fullmatch(entry.name)
                    and (entry / "ready").is_file()
                    and not (entry / "done").exists()
                ):
                    execute_job(root, entry, compiler_meta)
            time.sleep(0.35)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
