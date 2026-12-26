"""Safe LaTeX template archive validation, built-in template loading, and source export."""

from __future__ import annotations

import hashlib
import io
import mimetypes
import posixpath
import re
import tarfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from astroagent.errors import ServiceError
from astroagent.paper_schemas import (
    PaperImportInspectEntry,
    PaperImportInspectResponse,
    PaperTemplateInfo,
)

MAX_ZIP_UPLOAD_BYTES = 30 * 1024 * 1024
MAX_UNCOMPRESSED_TOTAL_BYTES = 80 * 1024 * 1024
MAX_SINGLE_BINARY_BYTES = 15 * 1024 * 1024
MAX_SINGLE_TEXT_BYTES = 2 * 1024 * 1024
MAX_PAPER_FILE_COUNT = 200
MAX_PATH_LENGTH = 240
MAX_PATH_DEPTH = 12

TEXT_EXTENSIONS = frozenset(
    {
        ".tex",
        ".bib",
        ".cls",
        ".sty",
        ".bst",
        ".def",
        ".cfg",
        ".clo",
        ".dtx",
        ".ins",
        ".txt",
        ".md",
        ".csv",
        ".dat",
        ".tsv",
        ".ltx",
        ".bbx",
        ".cbx",
        ".lbx",
        ".tikz",
        ".pgf",
        ".fd",
        ".enc",
        ".map",
    }
)
BINARY_EXTENSIONS = frozenset(
    {
        ".pdf",
        ".png",
        ".jpg",
        ".jpeg",
        ".eps",
        ".svg",
        ".tif",
        ".tiff",
        ".webp",
    }
)
ALLOWED_EXTENSIONS = TEXT_EXTENSIONS | BINARY_EXTENSIONS

SKIPPED_ARCHIVE_NAMES = frozenset({".ds_store", "thumbs.db", "desktop.ini"})
TEMPLATES_ROOT = Path(__file__).resolve().parent / "paper_templates"

_DOCUMENTCLASS_RE = re.compile(r"(?m)^\s*\\documentclass(?:\[[^\]]*\])?\{[^}]+\}")
_BEGIN_DOC_RE = re.compile(r"\\begin\{document\}")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")


@dataclass(slots=True)
class PreparedPaperFile:
    path: str
    kind: str  # "text" | "binary"
    mime_type: str
    size_bytes: int
    sha256: str
    text_content: str | None
    binary_content: bytes | None
    has_documentclass: bool = False
    has_begin_document: bool = False
    candidate_score: int = 0


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def detect_mime(path: str, kind: str) -> str:
    ext = Path(path).suffix.lower()
    if ext == ".tex" or ext == ".ltx":
        return "application/x-tex"
    if ext == ".bib":
        return "application/x-bibtex"
    if ext in {".cls", ".sty", ".bst", ".def", ".cfg", ".clo"}:
        return "text/plain; charset=utf-8"
    if ext == ".pdf":
        return "application/pdf"
    if ext == ".eps":
        return "application/postscript"
    if ext == ".svg":
        return "image/svg+xml"
    guessed, _ = mimetypes.guess_type(path)
    if guessed:
        return guessed
    return "text/plain; charset=utf-8" if kind == "text" else "application/octet-stream"


def normalize_paper_path(raw_path: str) -> str:
    """Validate and normalize a POSIX relative path inside a paper workspace."""
    if not isinstance(raw_path, str):
        raise ServiceError(422, "invalid_paper_path", "文件路径无效。")
    if "\x00" in raw_path or "\\" in raw_path or _CONTROL_CHARS_RE.search(raw_path):
        raise ServiceError(422, "invalid_paper_path", "文件路径包含非法字符或反斜杠。")
    cleaned = raw_path.strip()
    if not cleaned or cleaned.startswith("/") or cleaned.endswith("/"):
        raise ServiceError(422, "invalid_paper_path", "文件路径必须为非空相对文件路径。")
    if re.match(r"^[a-zA-Z]:", cleaned):
        raise ServiceError(422, "invalid_paper_path", "不允许包含盘符或绝对路径。")
    parts = cleaned.split("/")
    if len(parts) > MAX_PATH_DEPTH:
        raise ServiceError(422, "invalid_paper_path", f"目录层级不能超过 {MAX_PATH_DEPTH} 层。")
    for part in parts:
        if not part or part in {".", ".."} or part.startswith(".") or part != part.strip():
            raise ServiceError(
                422,
                "invalid_paper_path",
                f"路径段「{part}」不合法（禁止上级目录、隐藏路径或首尾空格）。",
            )
    normalized = posixpath.normpath(cleaned)
    if (
        normalized.startswith("..")
        or normalized.startswith("/")
        or len(normalized) > MAX_PATH_LENGTH
    ):
        raise ServiceError(422, "invalid_paper_path", "文件路径超出安全边界或长度上限。")
    return normalized


def classify_and_validate_file(path: str, raw: bytes) -> PreparedPaperFile:
    norm_path = normalize_paper_path(path)
    ext = Path(norm_path).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ServiceError(
            422,
            "unsupported_paper_file_type",
            f"不支持的文件类型「{norm_path}」。仅允许 LaTeX 源码、模板样式、"
            f"参考文献及常见插图文件。",
        )
    if ext in TEXT_EXTENSIONS:
        if len(raw) > MAX_SINGLE_TEXT_BYTES:
            raise ServiceError(
                413,
                "paper_file_too_large",
                f"文本文件「{norm_path}」超过 2 MiB 上限。",
            )
        if b"\x00" in raw:
            raise ServiceError(
                422,
                "invalid_text_file",
                f"文本文件「{norm_path}」包含空字节，无法作为源码导入。",
            )
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ServiceError(
                422,
                "invalid_text_encoding",
                f"文本文件「{norm_path}」不是有效的 UTF-8 编码，请转换后重新导入。",
            ) from exc
        norm_text = text.replace("\r\n", "\n").replace("\r", "\n")
        has_dc = ext in {".tex", ".ltx"} and bool(_DOCUMENTCLASS_RE.search(norm_text))
        has_bd = ext in {".tex", ".ltx"} and bool(_BEGIN_DOC_RE.search(norm_text))
        score = _score_main_tex_candidate(norm_path, has_dc, has_bd)
        encoded = norm_text.encode("utf-8")
        return PreparedPaperFile(
            path=norm_path,
            kind="text",
            mime_type=detect_mime(norm_path, "text"),
            size_bytes=len(encoded),
            sha256=sha256_bytes(encoded),
            text_content=norm_text,
            binary_content=None,
            has_documentclass=has_dc,
            has_begin_document=has_bd,
            candidate_score=score,
        )

    if len(raw) > MAX_SINGLE_BINARY_BYTES:
        raise ServiceError(
            413,
            "paper_file_too_large",
            f"插图或二进制文件「{norm_path}」超过 15 MiB 上限。",
        )
    _validate_binary_magic(norm_path, ext, raw)
    return PreparedPaperFile(
        path=norm_path,
        kind="binary",
        mime_type=detect_mime(norm_path, "binary"),
        size_bytes=len(raw),
        sha256=sha256_bytes(raw),
        text_content=None,
        binary_content=raw,
    )


def _validate_binary_magic(path: str, ext: str, raw: bytes) -> None:
    if not raw:
        raise ServiceError(422, "empty_binary_file", f"文件「{path}」内容为空。")
    if ext == ".pdf" and not raw.startswith(b"%PDF-"):
        raise ServiceError(422, "invalid_binary_file", f"「{path}」不是有效的 PDF 文件。")
    if ext == ".png" and not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ServiceError(422, "invalid_binary_file", f"「{path}」不是有效的 PNG 图片。")
    if ext in {".jpg", ".jpeg"} and not raw.startswith(b"\xff\xd8\xff"):
        raise ServiceError(422, "invalid_binary_file", f"「{path}」不是有效的 JPEG 图片。")
    if ext == ".svg":
        head = raw[:4096].decode("utf-8", errors="ignore").lower()
        if "<svg" not in head:
            raise ServiceError(422, "invalid_binary_file", f"「{path}」不是有效的 SVG 文件。")


def _score_main_tex_candidate(path: str, has_dc: bool, has_bd: bool) -> int:
    ext = Path(path).suffix.lower()
    if ext not in {".tex", ".ltx"}:
        return 0
    score = 1
    if has_dc:
        score += 100
    if has_bd:
        score += 50
    if "/" not in path:
        score += 20
    lower_name = Path(path).name.lower()
    if lower_name == "main.tex":
        score += 18
    elif lower_name in {"paper.tex", "manuscript.tex", "article.tex", "ms.tex"}:
        score += 12
    elif "template" in lower_name or "temple" in lower_name:
        score += 6
    return score


def _should_skip_archive_entry(raw_name: str) -> bool:
    parts = [p for p in raw_name.replace("\\", "/").split("/") if p]
    if not parts:
        return True
    if any(p == "__MACOSX" for p in parts):
        return True
    if parts[-1].lower() in SKIPPED_ARCHIVE_NAMES or parts[-1].startswith("._"):
        return True
    return False


def _strip_single_root_folder(paths: list[str]) -> tuple[list[str], str]:
    if not paths:
        return paths, ""
    first_segments = {p.split("/", 1)[0] for p in paths if "/" in p}
    has_root_files = any("/" not in p for p in paths)
    if not has_root_files and len(first_segments) == 1:
        root_name = next(iter(first_segments))
        prefix = root_name + "/"
        return [p[len(prefix) :] for p in paths], root_name
    return paths, ""


def _detect_archive_format(raw: bytes, filename: str) -> str:
    """Detect archive container from magic bytes, falling back to filename extension."""
    lower = (filename or "").lower()
    if (
        raw.startswith(b"PK\x03\x04")
        or raw.startswith(b"PK\x05\x06")
        or raw.startswith(b"PK\x07\x08")
    ):
        return "zip"
    if raw.startswith(b"7z\xbc\xaf\x27\x1c"):
        return "7z"
    if len(raw) > 262 and raw[257:262] == b"ustar":
        return "tar"
    if raw.startswith(b"\x1f\x8b"):
        return "tar.gz"
    if raw.startswith(b"BZh"):
        return "tar.bz2"
    if raw.startswith(b"\xfd7zXZ\x00"):
        return "tar.xz"
    # Fall back to extension-based detection for tar variants that may be
    # produced without a clear magic prefix (e.g. empty or compressed streams).
    if lower.endswith((".tar.gz", ".tgz")):
        return "tar.gz"
    if lower.endswith(".tar.bz2"):
        return "tar.bz2"
    if lower.endswith(".tar.xz"):
        return "tar.xz"
    if lower.endswith(".tar"):
        return "tar"
    if lower.endswith(".7z"):
        return "7z"
    return "zip"


def _iter_archive_entries(raw: bytes, fmt: str) -> list[tuple[str, bytes]]:
    """Extract (name, content) pairs from a supported archive, enforcing bounds."""
    total_uncompressed = 0
    entries: list[tuple[str, bytes]] = []

    def guard(raw_name: str, chunk: bytes, buf: bytearray) -> None:
        nonlocal total_uncompressed
        total_uncompressed += len(chunk)
        if total_uncompressed > MAX_UNCOMPRESSED_TOTAL_BYTES:
            raise ServiceError(
                413,
                "archive_uncompressed_too_large",
                "压缩包解压总大小超过 80 MiB 上限，已中止导入。",
            )
        if len(buf) + len(chunk) > MAX_SINGLE_BINARY_BYTES:
            raise ServiceError(
                413, "paper_file_too_large", f"压缩包内文件「{raw_name}」超过单文件 15 MiB 上限。"
            )

    if fmt == "zip":
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                unix_mode = (info.external_attr >> 16) & 0o170000
                if unix_mode == 0o120000:
                    raise ServiceError(
                        422,
                        "zip_symlink_forbidden",
                        f"压缩包包含符号链接「{info.filename}」，已拒绝导入。",
                    )
                if info.flag_bits & 0x1:
                    raise ServiceError(
                        422, "zip_encrypted_unsupported", "不支持导入加密 ZIP 压缩包。"
                    )
                raw_name = info.filename
                if "\\" in raw_name:
                    raise ServiceError(
                        422,
                        "invalid_paper_path",
                        f"压缩包路径「{raw_name}」包含反斜杠，已拒绝导入。",
                    )
                if _should_skip_archive_entry(raw_name):
                    continue
                if len(entries) >= MAX_PAPER_FILE_COUNT:
                    raise ServiceError(
                        422,
                        "archive_too_many_files",
                        f"压缩包内文件数量超过上限（最多 {MAX_PAPER_FILE_COUNT} 个文件）。",
                    )
                buf = bytearray()
                with zf.open(info, "r") as stream:
                    while True:
                        chunk = stream.read(65536)
                        if not chunk:
                            break
                        guard(raw_name, chunk, buf)
                        buf.extend(chunk)
                entries.append((raw_name, bytes(buf)))
    elif fmt == "7z":
        try:
            import py7zr
            from py7zr.io import Py7zIO, WriterFactory
        except ImportError as exc:
            raise ServiceError(
                503, "7z_unsupported", "当前服务未安装 7z 解压组件，请改用 ZIP 或 TAR 压缩包。"
            ) from exc
        try:
            with py7zr.SevenZipFile(
                io.BytesIO(raw), mode="r", max_extract_size=MAX_UNCOMPRESSED_TOTAL_BYTES
            ) as zf:
                selected: list[str] = []
                declared_total = 0
                # Inspect every entry (including ignored files) before decompression:
                # solid archives may unpack earlier members to reach selected files.
                for member in zf.files:
                    raw_name = member.filename
                    if member.is_symlink or member.is_junction:
                        raise ServiceError(422, "archive_link_forbidden", "压缩包包含链接。")
                    if member.is_directory:
                        continue
                    if "\\" in raw_name or raw_name.startswith("/") or ".." in raw_name.split("/"):
                        raise ServiceError(422, "invalid_paper_path", "压缩包包含无效路径。")
                    size = member.uncompressed
                    if size is None or size < 0 or size > MAX_SINGLE_BINARY_BYTES:
                        raise ServiceError(413, "paper_file_too_large", "压缩包包含超大文件。")
                    declared_total += size
                    if declared_total > MAX_UNCOMPRESSED_TOTAL_BYTES:
                        raise ServiceError(
                            413, "archive_uncompressed_too_large", "压缩包解压总大小超过上限。"
                        )
                    if not _should_skip_archive_entry(raw_name):
                        if raw_name in selected:
                            raise ServiceError(422, "duplicate_paper_path", "压缩包包含重复路径。")
                        selected.append(raw_name)
                        if len(selected) > MAX_PAPER_FILE_COUNT:
                            raise ServiceError(
                                422, "archive_too_many_files", "压缩包内文件数量超过上限。"
                            )
                if selected:
                    # py7zr 1.x uses an explicit writer factory rather than read().
                    # Do not write user-controlled paths to disk, and enforce the
                    # actual byte limits before each memory write, not afterwards.
                    class BoundedWriter(Py7zIO):
                        def __init__(self):
                            self.buffer = io.BytesIO()

                        def write(self, chunk):
                            nonlocal total_uncompressed
                            total_uncompressed += len(chunk)
                            if total_uncompressed > MAX_UNCOMPRESSED_TOTAL_BYTES:
                                raise ServiceError(
                                    413,
                                    "archive_uncompressed_too_large",
                                    "压缩包解压总大小超过上限。",
                                )
                            if self.buffer.tell() + len(chunk) > MAX_SINGLE_BINARY_BYTES:
                                raise ServiceError(
                                    413, "paper_file_too_large", "压缩包包含超大文件。"
                                )
                            return self.buffer.write(chunk)

                        def read(self, size=None):
                            return self.buffer.read(-1 if size is None else size)

                        def seek(self, offset, whence=0):
                            return self.buffer.seek(offset, whence)

                        def flush(self):
                            self.buffer.flush()

                        def size(self):
                            return self.buffer.getbuffer().nbytes

                    class BoundedFactory(WriterFactory):
                        def __init__(self):
                            self.products = {}

                        def create(self, filename):
                            if filename not in selected or filename in self.products:
                                raise ServiceError(
                                    422, "invalid_archive", "压缩包输出路径与预检查不一致。"
                                )
                            writer = BoundedWriter()
                            self.products[filename] = writer
                            return writer

                    factory = BoundedFactory()
                    zf.extract(targets=selected, factory=factory)
                    for raw_name in selected:
                        content = factory.products[raw_name].buffer.getvalue()
                        entries.append((raw_name, content))
        except ServiceError:
            raise
        except Exception as exc:
            raise ServiceError(422, "invalid_archive", "7z 压缩包已损坏或格式不受支持。") from exc
    else:
        mode = (
            "r:gz"
            if fmt == "tar.gz"
            else "r:bz2"
            if fmt == "tar.bz2"
            else "r:xz"
            if fmt == "tar.xz"
            else "r:"
        )
        try:
            with tarfile.open(fileobj=io.BytesIO(raw), mode=mode) as tf:
                for member in tf:
                    if member.issym() or member.islnk():
                        raise ServiceError(
                            422,
                            "tar_link_forbidden",
                            f"压缩包包含链接「{member.name}」，已拒绝导入。",
                        )
                    if not member.isfile():
                        continue
                    raw_name = member.name
                    if "\\" in raw_name:
                        raise ServiceError(422, "invalid_paper_path", "压缩包包含无效路径。")
                    if _should_skip_archive_entry(raw_name):
                        continue
                    if len(entries) >= MAX_PAPER_FILE_COUNT:
                        raise ServiceError(
                            422,
                            "archive_too_many_files",
                            f"压缩包内文件数量超过上限（最多 {MAX_PAPER_FILE_COUNT} 个文件）。",
                        )
                    buf = bytearray()
                    fobj = tf.extractfile(member)
                    if fobj is None:
                        continue
                    while True:
                        chunk = fobj.read(65536)
                        if not chunk:
                            break
                        guard(raw_name, chunk, buf)
                        buf.extend(chunk)
                    entries.append((raw_name, bytes(buf)))
        except ServiceError:
            raise
        except (tarfile.TarError, EOFError) as exc:
            raise ServiceError(422, "invalid_archive", "TAR 压缩包已损坏或格式不受支持。") from exc

    return entries


def _prepare_from_entries(
    raw_entries: list[tuple[str, bytes]], filename: str
) -> tuple[list[PreparedPaperFile], list[str], str]:
    warnings: list[str] = []
    if not raw_entries:
        raise ServiceError(422, "empty_archive", "压缩包未包含可导入的论文文件。")

    pre_paths: list[str] = []
    for raw_name, _ in raw_entries:
        if raw_name.startswith("/") or ".." in raw_name.split("/"):
            raise ServiceError(
                422, "invalid_paper_path", f"压缩包包含越界路径「{raw_name}」，已拒绝导入。"
            )
        pre_paths.append(raw_name)

    stripped_paths, wrapper_folder = _strip_single_root_folder(pre_paths)
    if wrapper_folder:
        warnings.append(f"已自动展开顶层目录「{wrapper_folder}/」。")

    prepared: list[PreparedPaperFile] = []
    seen_lower: set[str] = set()
    for path, (_, content) in zip(stripped_paths, raw_entries, strict=True):
        item = classify_and_validate_file(path, content)
        low = item.path.lower()
        if low in seen_lower:
            raise ServiceError(
                422,
                "duplicate_paper_path",
                f"压缩包存在重名或仅大小写不同的文件冲突：「{item.path}」。",
            )
        seen_lower.add(low)
        prepared.append(item)

    prepared.sort(key=lambda f: f.path.lower())
    tex_candidates = [f for f in prepared if f.candidate_score > 0]
    if not tex_candidates:
        raise ServiceError(
            422, "no_tex_file_found", "压缩包中未检测到 .tex 文件，请上传包含 LaTeX 源码的模板包。"
        )

    suggested_stem = wrapper_folder or Path(filename).stem
    suggested_title = re.sub(r"[_-]+", " ", suggested_stem).strip()[:120] or "未命名论文"
    return prepared, warnings, suggested_title


def extract_latex_archive(
    raw: bytes, filename: str = "template.zip"
) -> tuple[list[PreparedPaperFile], list[str], str]:
    """Safely validate and unpack a LaTeX template archive (ZIP / TAR / 7z) in memory."""
    if not raw:
        raise ServiceError(422, "empty_archive", "上传的压缩包为空。")
    if len(raw) > MAX_ZIP_UPLOAD_BYTES:
        raise ServiceError(413, "archive_too_large", "压缩包超过 30 MiB 上限。")
    fmt = _detect_archive_format(raw, filename)
    try:
        entries = _iter_archive_entries(raw, fmt)
    except (zipfile.BadZipFile, RuntimeError, OSError, EOFError) as exc:
        raise ServiceError(422, "invalid_archive", "压缩包已损坏或格式不受支持。") from exc
    return _prepare_from_entries(entries, filename)


def extract_latex_zip(
    raw_zip: bytes, filename: str = "template.zip"
) -> tuple[list[PreparedPaperFile], list[str], str]:
    """Backward-compatible alias for ZIP-only callers."""
    return extract_latex_archive(raw_zip, filename=filename)


def inspect_latex_zip(raw_zip: bytes, filename: str = "template.zip") -> PaperImportInspectResponse:
    prepared, warnings, suggested_title = extract_latex_archive(raw_zip, filename=filename)
    ranked = sorted(
        (f for f in prepared if f.candidate_score > 0),
        key=lambda f: (-f.candidate_score, f.path.lower()),
    )
    candidates = [f.path for f in ranked]
    recommended = candidates[0]
    if not any(f.has_documentclass for f in ranked):
        warnings.append("未检测到显式 \\documentclass 声明，请手动确认主编译入口文件。")

    return PaperImportInspectResponse(
        suggested_title=suggested_title,
        total_files=len(prepared),
        total_bytes=sum(f.size_bytes for f in prepared),
        entries=[
            PaperImportInspectEntry(
                path=f.path,
                kind=f.kind,  # type: ignore[arg-type]
                size_bytes=f.size_bytes,
                mime_type=f.mime_type,
                has_documentclass=f.has_documentclass,
                has_begin_document=f.has_begin_document,
                candidate_score=f.candidate_score,
            )
            for f in prepared
        ],
        candidate_main_files=candidates,
        recommended_main_file=recommended,
        warnings=warnings,
    )


def build_paper_source_zip(files: list[tuple[str, bytes]]) -> bytes:
    """Create a deterministic ZIP archive containing all paper source files."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path, data in sorted(files, key=lambda item: item[0]):
            norm = normalize_paper_path(path)
            info = zipfile.ZipInfo(filename=norm, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, data)
    return buffer.getvalue()


BUILTIN_TEMPLATES: tuple[dict[str, str], ...] = (
    {
        "key": "aa",
        "name": "Astronomy & Astrophysics (A&A) 期刊模板",
        "name_en": "Astronomy & Astrophysics (A&A) Journal Template",
        "description": (
            "内置官方 aa.cls 双栏排版样式、aa.bst 参考文献样式、示例矢量图与 Gaia 文献库，"
            "开箱即可 XeLaTeX + BibTeX 编译。"
        ),
        "description_en": (
            "Includes official aa.cls two-column class, aa.bst bibliography style, vector "
            "figure, and Gaia BibTeX references ready for XeLaTeX compilation."
        ),
        "main_file": "main.tex",
        "badge": "A&A · BibTeX",
    },
    {
        "key": "apj",
        "name": "ApJ / AJ / ApJS (AASTeX 6.3.1) 期刊模板",
        "name_en": "ApJ / AJ / ApJS (AASTeX 6.3.1) Journal Template",
        "description": (
            "采用官方 aastex631 双栏投稿版式与 aasjournal.bst，内置 deluxetable、"
            "\\facilities 与 \\software 署名规范，支持离线 XeLaTeX + BibTeX 编译。"
        ),
        "description_en": (
            "Official aastex631 two-column layout with aasjournal.bst, deluxetable, "
            "\\facilities, and \\software macros ready for offline XeLaTeX compilation."
        ),
        "main_file": "main.tex",
        "badge": "ApJ · AASTeX",
    },
    {
        "key": "mnras",
        "name": "Monthly Notices of the RAS (MNRAS) 期刊模板",
        "name_en": "Monthly Notices of the RAS (MNRAS) Journal Template",
        "description": (
            "采用官方 mnras.cls 与 newtx 字体、mnras.bst 引文样式及标准 Data Availability "
            "章节，离线双栏零错编译。"
        ),
        "description_en": (
            "Official mnras.cls with newtx fonts, mnras.bst bibliography style, and Data "
            "Availability section configured for offline compilation."
        ),
        "main_file": "main.tex",
        "badge": "MNRAS · BibTeX",
    },
    {
        "key": "raa",
        "name": "Research in Astronomy and Astrophysics (RAA) 模板",
        "name_en": "Research in Astronomy and Astrophysics (RAA) Template",
        "description": (
            "面向国内主流英文天文期刊的离线自包含双栏模板，"
            "预置 natbib、三线表与常用 ADS 期刊缩写宏。"
        ),
        "description_en": (
            "Self-contained two-column RAA-compatible template with natbib, booktabs tables, "
            "and standard ADS journal macros for offline XeLaTeX compilation."
        ),
        "main_file": "main.tex",
        "badge": "RAA · 双栏",
    },
    {
        "key": "zh_astro",
        "name": "中文天文论文模板（XeLaTeX + xeCJK）",
        "name_en": "Chinese Astronomy Paper Template (XeLaTeX + xeCJK)",
        "description": (
            "预置中文思源宋体/黑体、三线表、矢量插图与 NASA ADS 期刊缩写宏，适合中文论文撰写、"
            "课程报告与导师批阅。"
        ),
        "description_en": (
            "Preconfigured with Noto CJK fonts, booktabs tables, vector figure, and NASA ADS "
            "journal macros for Chinese manuscripts and advisor review."
        ),
        "main_file": "main.tex",
        "badge": "中文 · XeLaTeX",
    },
    {
        "key": "letter",
        "name": "Nature Astronomy 通讯快报模板（Letter）",
        "name_en": "Nature Astronomy Letter Template",
        "description": (
            "面向短篇发现性快报的单栏/双栏 Letter 版式，预置精简摘要、关键词与致谢章节，"
            "适合快速呈现阶段性科学发现。"
        ),
        "description_en": (
            "A compact Letter layout for concise discovery reporting, with abstract, keywords, "
            "and acknowledgements sections ready for offline XeLaTeX compilation."
        ),
        "main_file": "main.tex",
        "badge": "Letter · 快报",
    },
    {
        "key": "review",
        "name": "综述论文模板（Review）",
        "name_en": "Review Article Template",
        "description": (
            "面向年度综述与领域进展的整页单栏版式，预置章节层级、摘要与致谢结构，"
            "适合系统性总结研究现状。"
        ),
        "description_en": (
            "A full-width single-column review layout with section hierarchy, abstract, and "
            "acknowledgements for comprehensive literature surveys."
        ),
        "main_file": "main.tex",
        "badge": "Review · 综述",
    },
    {
        "key": "demo",
        "name": "演示样例论文（协作编辑演示）",
        "name_en": "Demo Sample Paper (Collaborative Editing Demo)",
        "description": (
            "预填完整示例内容的演示手稿：标题、摘要、公式、表格、插图与参考文献齐备，"
            "开箱即可演示论文编辑器的实时协作、共享、审阅与 XeLaTeX 编译等全部功能。"
        ),
        "description_en": (
            "A fully populated sample manuscript with title, abstract, equations, table, figure "
            "and references, ready to demo real-time collaboration, sharing, review and XeLaTeX "
            "compilation in the paper editor."
        ),
        "main_file": "main.tex",
        "badge": "演示样例 · Demo",
    },
)


def list_builtin_templates() -> list[PaperTemplateInfo]:
    items: list[PaperTemplateInfo] = []
    for meta in BUILTIN_TEMPLATES:
        folder = TEMPLATES_ROOT / meta["key"]
        if not folder.is_dir():
            continue
        files = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
        items.append(
            PaperTemplateInfo(
                key=meta["key"],
                name=meta["name"],
                name_en=meta["name_en"],
                description=meta["description"],
                description_en=meta["description_en"],
                main_file=meta["main_file"],
                engine="xelatex",
                badge=meta["badge"],
                files=files,
            )
        )
    return items


def load_builtin_template(template_key: str) -> tuple[PaperTemplateInfo, list[PreparedPaperFile]]:
    templates = {item.key: item for item in list_builtin_templates()}
    info = templates.get(template_key)
    if info is None:
        raise ServiceError(404, "paper_template_not_found", f"未找到内置模板「{template_key}」。")
    folder = TEMPLATES_ROOT / info.key
    prepared: list[PreparedPaperFile] = []
    for file_path in sorted(folder.rglob("*")):
        if not file_path.is_file():
            continue
        rel = file_path.relative_to(folder).as_posix()
        prepared.append(classify_and_validate_file(rel, file_path.read_bytes()))
    return info, prepared
