"""Trusted ephemeral container entry point for V2.7 M3 multi-language scientific sandbox."""

from __future__ import annotations

import contextlib
import importlib.metadata
import io
import json
import os
import resource
import selectors
import shutil
import signal
import subprocess
import sys
import tarfile
import time
import traceback
from pathlib import Path

MAX_LOG_BYTES = 128 * 1024
MAX_OUTPUT_FILES = 32
MAX_TOTAL_OUTPUT_BYTES = 16 * 1024 * 1024
TIMEOUT_SECONDS = 45

os.environ.update(
    HOME="/tmp",
    TMPDIR="/tmp",
    MPLCONFIGDIR="/tmp/matplotlib",
    MPLBACKEND="Agg",
    OPENBLAS_NUM_THREADS="1",
    OMP_NUM_THREADS="1",
)


def _cmd_version(cmd: list[str]) -> str | None:
    if not shutil.which(cmd[0]):
        return None
    try:
        out = subprocess.check_output(cmd, stderr=subprocess.STDOUT, timeout=3).decode(
            "utf-8", errors="replace"
        )
        return out.strip().splitlines()[0][:120] if out.strip() else "installed"
    except Exception:
        return None


def collect_versions() -> dict[str, str]:
    versions: dict[str, str] = {"python": sys.version.split()[0]}
    for pkg in (
        "numpy",
        "scipy",
        "matplotlib",
        "astropy",
        "pandas",
        "nbformat",
        "python-pptx",
        "python-docx",
        "openpyxl",
        "reportlab",
        "pypdf",
        "sympy",
        "scikit-learn",
        "markdown",
    ):
        try:
            versions[pkg] = importlib.metadata.version(pkg)
        except Exception:
            pass
    for key, cmd in (
        ("r", ["Rscript", "--version"]),
        ("gcc", ["gcc", "--version"]),
        ("g++", ["g++", "--version"]),
        ("gfortran", ["gfortran", "--version"]),
    ):
        v = _cmd_version(cmd)
        if v:
            versions[key] = v
    return versions


def run_process(
    cmd: list[str], *, cwd: str = "/output", timeout: float = TIMEOUT_SECONDS
) -> tuple[int, bytes, bytes]:
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
        cwd=cwd,
    )
    sel = selectors.DefaultSelector()
    assert proc.stdout is not None and proc.stderr is not None
    sel.register(proc.stdout, selectors.EVENT_READ, "out")
    sel.register(proc.stderr, selectors.EVENT_READ, "err")
    out_buf, err_buf = bytearray(), bytearray()
    deadline = time.monotonic() + timeout
    timed_out = False
    try:
        while sel.get_map():
            if time.monotonic() > deadline:
                timed_out = True
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                break
            for key, _ in sel.select(timeout=0.1):
                chunk = os.read(key.fileobj.fileno(), 4096)
                if not chunk:
                    sel.unregister(key.fileobj)
                    continue
                buf = out_buf if key.data == "out" else err_buf
                if len(buf) < MAX_LOG_BYTES:
                    buf.extend(chunk[: MAX_LOG_BYTES - len(buf)])
        remaining = max(0.1, deadline - time.monotonic())
        code = proc.wait(timeout=remaining)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()
        code = 124
    finally:
        sel.close()
    if timed_out:
        code = 124
        err_buf.extend(b"\n[sandbox] execution timed out\n")
    return code, bytes(out_buf), bytes(err_buf)


def execute_jupyter(nb_path: Path) -> tuple[int, bytes, bytes]:
    import nbformat

    nb = nbformat.read(str(nb_path), as_version=4)
    ns: dict[str, object] = {"__name__": "__main__"}
    out_lines: list[str] = []
    err_lines: list[str] = []
    exit_code = 0
    exec_count = 0
    os.chdir("/output")

    for idx, cell in enumerate(nb.cells):
        if cell.get("cell_type") != "code":
            continue
        exec_count += 1
        cell["execution_count"] = exec_count
        cell["outputs"] = []
        src = cell.get("source") or ""
        if not src.strip():
            continue
        c_out, c_err = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(c_out), contextlib.redirect_stderr(c_err):
                exec(compile(src, f"<cell-{idx + 1}>", "exec"), ns)
            if c_out.getvalue():
                cell["outputs"].append(
                    nbformat.v4.new_output("stream", name="stdout", text=c_out.getvalue())
                )
                out_lines.append(f"[cell {idx + 1}] {c_out.getvalue()}")
            if c_err.getvalue():
                cell["outputs"].append(
                    nbformat.v4.new_output("stream", name="stderr", text=c_err.getvalue())
                )
                err_lines.append(f"[cell {idx + 1}] {c_err.getvalue()}")
        except Exception as exc:
            tb = traceback.format_exc()
            exit_code = 1
            cell["outputs"].append(
                nbformat.v4.new_output(
                    "error",
                    ename=type(exc).__name__,
                    evalue=str(exc),
                    traceback=tb.splitlines(),
                )
            )
            err_lines.append(f"[cell {idx + 1} error]\n{tb}")
            break

    nbformat.write(nb, "/output/executed.ipynb")
    return exit_code, "".join(out_lines).encode("utf-8"), "".join(err_lines).encode("utf-8")


def main() -> None:
    language = (sys.argv[1] if len(sys.argv) > 1 else "python").lower()
    started = time.monotonic()
    versions = collect_versions()

    if language == "capabilities":
        payload = json.dumps({"exit_code": 0, "versions": versions}).encode("utf-8")
        sys.stdout.buffer.write(payload)
        return

    exit_code = 0
    stdout_bytes = b""
    stderr_bytes = b""
    command_str = ""

    if language == "python":
        command_str = "python3 -I /input/entrypoint.py"
        exit_code, stdout_bytes, stderr_bytes = run_process(
            [sys.executable, "-I", "/input/entrypoint.py"]
        )
    elif language == "jupyter":
        command_str = "jupyter-exec /input/notebook.ipynb"
        exit_code, stdout_bytes, stderr_bytes = execute_jupyter(Path("/input/notebook.ipynb"))
    elif language == "r":
        command_str = "Rscript --vanilla /input/entrypoint.R"
        exit_code, stdout_bytes, stderr_bytes = run_process(
            ["Rscript", "--vanilla", "/input/entrypoint.R"]
        )
    elif language in ("c", "cpp", "fortran"):
        ext_map = {"c": "c", "cpp": "cpp", "fortran": "f90"}
        compiler_map = {"c": "gcc", "cpp": "g++", "fortran": "gfortran"}
        src_file = f"/input/entrypoint.{ext_map[language]}"
        compiler = compiler_map[language]
        bin_path = "/tmp/sandbox_bin"
        compile_cmd = [compiler, "-O2", src_file, "-o", bin_path, "-lm"]
        command_str = f"{' '.join(compile_cmd)} && {bin_path}"
        c_code, c_out, c_err = run_process(compile_cmd, cwd="/tmp", timeout=20)
        if c_code != 0:
            exit_code = c_code
            stdout_bytes = c_out
            stderr_bytes = c_err
        else:
            r_code, r_out, r_err = run_process([bin_path], cwd="/output", timeout=30)
            exit_code = r_code
            stdout_bytes = c_out + r_out
            stderr_bytes = c_err + r_err
    else:
        exit_code = 2
        stderr_bytes = f"Unsupported language: {language}\n".encode()

    wall_ms = int((time.monotonic() - started) * 1000)
    peak_rss_kb = int(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
    status_obj = {
        "exit_code": exit_code,
        "language": language,
        "command": command_str,
        "wall_ms": wall_ms,
        "peak_rss_kb": peak_rss_kb,
        "versions": versions,
    }

    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as archive:
        for meta_name, meta_bytes in (
            ("status.json", json.dumps(status_obj).encode("utf-8")),
            ("stdout.log", stdout_bytes),
            ("stderr.log", stderr_bytes),
        ):
            info = tarfile.TarInfo(meta_name)
            info.size = len(meta_bytes)
            archive.addfile(info, io.BytesIO(meta_bytes))

        out_root = Path("/output")
        total_out = 0
        count = 0
        for p in sorted(out_root.rglob("*")):
            if count >= MAX_OUTPUT_FILES:
                break
            if p.is_symlink() or not p.is_file():
                continue
            size = p.stat().st_size
            if total_out + size > MAX_TOTAL_OUTPUT_BYTES:
                continue
            rel = p.relative_to(out_root).as_posix()
            if rel in ("status.json", "stdout.log", "stderr.log"):
                continue
            archive.add(str(p), arcname="files/" + rel, recursive=False)
            total_out += size
            count += 1


if __name__ == "__main__":
    main()
