"""Stdlib-only LaTeX/XeLaTeX/BibTeX log diagnostic parser and spool helpers."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

LATEX_SPOOL_DIR = os.getenv("ASTROAGENT_LATEX_SPOOL_DIR", "/var/lib/astroagent-latex")
MAX_LOG_BYTES = 512 * 1024
MAX_PDF_BYTES = 50 * 1024 * 1024
MAX_DIAGNOSTICS = 120
DEFAULT_COMPILE_TIMEOUT_SECONDS = 60
MAX_COMPILE_TIMEOUT_SECONDS = 90

_FILE_LINE_RE = re.compile(r"^(?:\./)?([^:\r\n]+\.(?:tex|sty|cls|bib|bbl|aux|inc)):(\d+):\s*(.+)$")
_BANG_ERROR_RE = re.compile(r"^!\s+(.+)$")
_LINE_REF_RE = re.compile(r"^l\.(\d+)\s*(.*)$")
_MISSING_FILE_RE = re.compile(r"File [`']([^`']+\.(?:sty|cls|def|fd|cfg|clo|tex))[`'] not found")
_LATEX_WARNING_RE = re.compile(r"^(?:LaTeX|Package\s+[\w-]+|Class\s+[\w-]+)\s+Warning:\s*(.+)$")
_INPUT_LINE_RE = re.compile(r"on input line (\d+)")
_BIBTEX_LINE_RE = re.compile(r"---line (\d+) of file ([^\s]+)")
_BIBTEX_WARN_RE = re.compile(r"^Warning--(.+)$")
_TEMP_PREFIX_RE = re.compile(r"^/tmp/[^/]+/work/")


def spool_root() -> Path:
    return Path(os.getenv("ASTROAGENT_LATEX_SPOOL_DIR", LATEX_SPOOL_DIR))


def heartbeat_fresh(root: Path | None = None, seconds: int = 12) -> bool:
    path = (root or spool_root()) / "heartbeat"
    try:
        age = time.time() - path.stat().st_mtime
        return 0 <= age <= seconds
    except FileNotFoundError:
        return False


def write_json_atomic(path: Path, payload: Any) -> None:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_bytes(raw)
    os.replace(tmp, path)


def normalize_diag_file(raw_path: str, main_file: str = "") -> str:
    cleaned = raw_path.strip().replace("\\", "/")
    cleaned = _TEMP_PREFIX_RE.sub("", cleaned)
    if cleaned.startswith("./"):
        cleaned = cleaned[2:]
    cleaned = cleaned.lstrip("/")
    if not cleaned or cleaned.startswith("usr/") or cleaned.startswith("etc/"):
        return main_file or cleaned
    return cleaned


def _classify_error(message: str) -> str:
    lower = message.lower()
    if _MISSING_FILE_RE.search(message) or "not found" in lower and ".sty" in lower:
        return "missing_package"
    if "undefined control sequence" in lower:
        return "undefined_control_sequence"
    if "fontspec" in lower or "font" in lower and "cannot be found" in lower:
        return "missing_font"
    if "emergency stop" in lower:
        return "emergency_stop"
    return "latex_error"


def parse_latex_log(
    log_text: str,
    *,
    main_file: str = "main.tex",
    known_files: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Extract structured file/line/severity/message diagnostics from XeLaTeX & BibTeX output."""
    lines = log_text.splitlines()
    results: list[dict[str, Any]] = []
    seen: set[tuple[str, int | None, str, str]] = set()
    known = known_files or set()

    def push(
        file_path: str,
        line_no: int | None,
        severity: str,
        code: str,
        message: str,
        detail: str = "",
    ) -> None:
        if len(results) >= MAX_DIAGNOSTICS:
            return
        norm_file = normalize_diag_file(file_path, main_file=main_file)
        if known and norm_file not in known:
            # Try matching basename inside known workspace files
            base = Path(norm_file).name
            matches = [item for item in known if Path(item).name == base]
            if len(matches) == 1:
                norm_file = matches[0]
            elif main_file:
                norm_file = main_file
        clean_msg = message.strip()[:400]
        if not clean_msg:
            return
        key = (norm_file, line_no, severity, clean_msg)
        if key in seen:
            return
        seen.add(key)
        results.append(
            {
                "file": norm_file,
                "line": line_no,
                "severity": severity,
                "code": code,
                "message": clean_msg,
                "detail": detail.strip()[:300],
            }
        )

    idx = 0
    total = len(lines)
    while idx < total:
        line = lines[idx]
        stripped = line.strip()

        m_fl = _FILE_LINE_RE.match(stripped)
        if m_fl:
            raw_file, raw_line, msg = m_fl.groups()
            line_no = int(raw_line)
            detail_parts: list[str] = []
            look = idx + 1
            while look < min(total, idx + 5):
                nxt = lines[look].strip()
                if not nxt or _FILE_LINE_RE.match(nxt) or _BANG_ERROR_RE.match(nxt):
                    break
                if nxt.startswith("l.") or nxt.startswith("<") or nxt.startswith("Type "):
                    if not nxt.startswith("Type "):
                        detail_parts.append(nxt)
                elif len(detail_parts) < 2:
                    detail_parts.append(nxt)
                look += 1
            push(
                raw_file,
                line_no,
                "error",
                _classify_error(msg),
                msg,
                " | ".join(detail_parts),
            )
            idx += 1
            continue

        m_bang = _BANG_ERROR_RE.match(stripped)
        if m_bang:
            msg = m_bang.group(1).strip()
            # Ignore follow-up emergency stop noise if we already captured a root error
            if "Fatal error occurred, no output PDF file produced" in msg and any(
                item["severity"] == "error" for item in results
            ):
                idx += 1
                continue
            line_no: int | None = None
            detail = ""
            for look in range(idx + 1, min(total, idx + 8)):
                candidate = lines[look].strip()
                m_l = _LINE_REF_RE.match(candidate)
                if m_l:
                    line_no = int(m_l.group(1))
                    detail = m_l.group(2).strip()
                    break
            push(
                main_file,
                line_no,
                "error",
                _classify_error(msg),
                msg,
                detail,
            )
            idx += 1
            continue

        m_bib_line = _BIBTEX_LINE_RE.search(stripped)
        if m_bib_line and idx > 0:
            prev_msg = lines[idx - 1].strip() or stripped
            push(
                m_bib_line.group(2),
                int(m_bib_line.group(1)),
                "error",
                "bibtex_error",
                f"BibTeX: {prev_msg}",
                stripped,
            )
            idx += 1
            continue

        m_bib_warn = _BIBTEX_WARN_RE.match(stripped)
        if m_bib_warn:
            push(
                main_file,
                None,
                "warning",
                "bibtex_warning",
                f"BibTeX: {m_bib_warn.group(1).strip()}",
            )
            idx += 1
            continue

        m_warn = _LATEX_WARNING_RE.match(stripped)
        if m_warn:
            msg = m_warn.group(1).strip()
            # Ignore harmless XeLaTeX UTF-8 engine notice emitted by journal classes like aa.cls
            if "inputenc package ignored with utf8 based engines" in msg.lower():
                idx += 1
                continue
            m_in = _INPUT_LINE_RE.search(msg)
            line_no = int(m_in.group(1)) if m_in else None
            if not m_in and idx + 1 < total:
                m_next = _INPUT_LINE_RE.search(lines[idx + 1])
                if m_next:
                    line_no = int(m_next.group(1))
                    msg = f"{msg} {lines[idx + 1].strip()}"
            push(main_file, line_no, "warning", "latex_warning", msg)
            idx += 1
            continue

        idx += 1

    results.sort(key=lambda item: (0 if item["severity"] == "error" else 1, item["line"] or 0))
    return results


def summarize_diagnostics(
    status: str,
    diagnostics: list[dict[str, Any]],
    fallback_message: str = "",
) -> str:
    if status == "timeout":
        return fallback_message or "编译超时，已终止任务。请检查是否存在死循环宏或超大插图。"
    errors = [item for item in diagnostics if item["severity"] == "error"]
    if errors:
        first = errors[0]
        loc = f"{first['file']}:{first['line']}" if first.get("line") else first["file"]
        if first.get("code") == "missing_package":
            return f"缺少宏包或模板文件（{loc}）：{first['message']}"
        return f"{loc} — {first['message']}"
    if status != "succeeded":
        return fallback_message or "编译未生成有效 PDF，请展开完整编译日志排查。"
    return ""
