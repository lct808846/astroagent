"""Resource-limited document worker. Only plain text leaves this process."""

import csv
import io
import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from defusedxml import ElementTree as xml


def _path(name):
    if not name or name.startswith("/") or "\\" in name or ":" in name:
        raise ValueError
    path = PurePosixPath(name)
    if ".." in path.parts:
        raise ValueError
    return str(path)


def _text(node):
    return " ".join(" ".join(node.itertext()).split())


def _epub(raw):
    with ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        if not entries or len(entries) > 2048 or entries[0].filename != "mimetype":
            raise ValueError
        names = set()
        size = 0
        for info in entries:
            name = _path(info.filename)
            size += info.file_size
            if (
                name in names
                or info.flag_bits & 1
                or size > 80 * 1024**2
                or info.file_size > 16 * 1024**2
                or info.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                or (info.external_attr >> 16) & 0o170000 == 0o120000
            ):
                raise ValueError
            names.add(name)
        if archive.read("mimetype") != b"application/epub+zip" or archive.testzip():
            raise ValueError

        def read(name):
            data = archive.read(_path(name))
            if len(data) > 4 * 1024**2:
                raise ValueError
            return xml.fromstring(data)

        root = read("META-INF/container.xml").find(".//{*}rootfile")
        package = _path(root.attrib["full-path"])
        opf = read(package)
        metadata = opf.find("{*}metadata")
        manifest = {}
        for item in opf.findall("{*}manifest/{*}item"):
            target = urlsplit(unquote(item.attrib["href"]))
            if target.scheme or target.netloc:
                raise ValueError
            href = _path(target.path)
            manifest[item.attrib["id"]] = str(PurePosixPath(package).parent / href)
        chapters = []
        for ref in opf.findall("{*}spine/{*}itemref"):
            if len(chapters) >= 512:
                raise ValueError
            page = read(manifest[ref.attrib["idref"]])
            body = page.find("{*}body")
            if body is None:
                raise ValueError
            for element in body.iter():
                if element.tag.split("}")[-1].lower() in {
                    "script",
                    "style",
                    "iframe",
                    "svg",
                    "object",
                    "embed",
                    "audio",
                    "video",
                }:
                    element.clear()
            heading = page.find(".//{*}h1")
            if heading is None:
                heading = page.find(".//{*}title")
            paragraphs = [
                _text(p)
                for p in body.iter()
                if p.tag.split("}")[-1] in {"p", "li", "h1", "h2", "h3", "pre", "td"}
            ]
            text = "\n\n".join(paragraphs) or _text(body)
            chapters.append(
                {
                    "title": _text(heading)[:160]
                    if heading is not None
                    else str(len(chapters) + 1),
                    "text": text,
                }
            )
        if not chapters or not any(c["text"].strip() for c in chapters):
            raise ValueError
        return {
            "format": "epub",
            "title": metadata.findtext("{*}title", ""),
            "authors": ", ".join(_text(n) for n in metadata.findall("{*}creator")),
            "identifier": metadata.findtext("{*}identifier", ""),
            "sample": _text(metadata)[:8192]
            + " "
            + " ".join(c["title"] + " " + c["text"][:1200] for c in chapters[:12]),
            "chapters": chapters,
        }


def _translation_page(page):
    """Collect baselines inside the parser sandbox. Never lose text to a bad transform."""
    lines = []
    hard_break = False

    def collect(text, cm, tm, font, font_size):
        nonlocal hard_break
        x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
        y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
        # The font's vertical em axis is transformed by both matrices. Some
        # publisher PDFs use a 1pt font and put the actual scale in the text
        # matrix (e.g. 10pt), so considering only cm fragments every line.
        size = abs(font_size) * math.hypot(
            tm[2] * cm[0] + tm[3] * cm[2], tm[2] * cm[1] + tm[3] * cm[3]
        )
        if not math.isfinite(size):
            size = 0
        for part in text.splitlines(keepends=True):
            if part.strip():
                if hard_break or not lines or abs(y - lines[-1][1]) > 0.6 * max(size, lines[-1][2]):
                    lines.append([x, y, size, part.strip()])
                else:
                    lines[-1][3] += part.rstrip("\r\n")
            elif lines and part.isspace():
                lines[-1][3] += " "
            hard_break = part.endswith(("\n", "\r"))

    text = page.extract_text(visitor_text=collect)
    joined = "".join(line[3] for line in lines)
    if "".join(joined.split()) != "".join(text.split()) or len({line[1] for line in lines}) < 2:
        lines = []
    return text, lines


class _EncryptedPDF(ValueError):
    pass


def _pdf_reader(raw, strict):
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(raw), strict=strict)
    if reader.is_encrypted:
        raise _EncryptedPDF
    count = len(reader.pages)
    if not 1 <= count <= 5000:
        raise ValueError
    # A recovery-mode reader must still expose a genuine page tree.
    if reader.root_object.get("/Type") != "/Catalog" or any(
        page.get("/Type") != "/Page" for page in reader.pages
    ):
        raise ValueError
    return reader


def _pdf(raw, page=None, layout=False, *, structure_only=False, fallback_text=False):
    from pypdf.errors import PdfReadError

    # Permit PDF whitespace after EOF, but not appended archives or a missing
    # trailer. Compatibility mode may repair cross-reference offsets, not
    # invent a complete document from arbitrary magic bytes or a partial file.
    trailer = re.search(
        rb"startxref[\x00\t\n\x0c\r ]+(\d{1,20})[\x00\t\n\x0c\r ]+"
        rb"%%EOF[\x00\t\n\x0c\r ]*\Z",
        raw[-65536:],
    )
    if (
        not re.match(rb"%PDF-[12]\.[0-9](?:\r|\n)", raw)
        or not trailer
        or not 0 < int(trailer[1]) < len(raw)
    ):
        raise ValueError
    try:
        reader = _pdf_reader(raw, strict=True)
    except _EncryptedPDF:
        raise
    except (PdfReadError, ValueError, KeyError, IndexError):
        reader = _pdf_reader(raw, strict=False)
    if page is not None:
        count = len(reader.pages)
        if fallback_text and 1 <= page <= count:
            # Poppler's font-map implementation is independent of pypdf. Only
            # run after the same strict structural validation, inside this
            # resource-limited worker; it inherits the CPU/address-space caps.
            # No geometry is fabricated when the alternate parser yields text.
            binary = shutil.which("pdftotext")
            if binary is None:
                raise ValueError
            parsed = subprocess.run(
                [binary, "-f", str(page), "-l", str(page), "-enc", "UTF-8", "-", "-"],
                input=raw,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=12,
                check=True,
            )
            text = parsed.stdout.decode("utf-8").rstrip("\f")
            if len(text) > 100000:
                raise ValueError
            return {"pages": count, "text": text, "lines": []}
        if layout and 1 <= page <= count:
            text, lines = _translation_page(reader.pages[page - 1])
            return {"pages": count, "text": text, "lines": lines}
        return {
            "pages": count,
            "text": reader.pages[page - 1].extract_text() if 1 <= page <= count else None,
        }
    # Broken optional metadata need not prevent reading an otherwise genuine PDF.
    try:
        meta = reader.metadata or {}
    except (PdfReadError, ValueError, KeyError, UnicodeError):
        meta = {}
    samples = [str(meta.get(k) or "") for k in ("/Title", "/Keywords", "/Subject")]
    if not structure_only:
        for index in range(min(4, len(reader.pages))):
            try:
                samples.append(reader.pages[index].extract_text()[:5000])
            except (PdfReadError, ValueError, KeyError, UnicodeError, NotImplementedError):
                continue
    sample = " ".join(samples)
    identifier = re.search(r"10\.\d{4,9}/[^\s<>]+|ISBN[ :\-]*[\d X\-]{10,20}", sample, re.I)
    return {
        "format": "pdf",
        "title": str(meta.get("/Title") or ""),
        "authors": str(meta.get("/Author") or ""),
        "sample": sample[:24000],
        "identifier": identifier[0].strip() if identifier else "",
        "chapters": [],
    }


def _table_preview(data, fmt):
    """Read raw values only, never evaluate formulas or resolve external links."""
    sheets = []
    truncated = False

    def append_sheet(name, rows):
        nonlocal truncated
        sample = []
        for row in rows:
            if len(sample) >= 401:
                truncated = True
                break
            if len(row) > 64:
                truncated = True
            sample.append(row[:64])
        sheets.append({"name": name, "rows": sample})

    if fmt in {"csv", "tsv"}:
        stream = io.TextIOWrapper(io.BytesIO(data), encoding="utf-8-sig", newline="")
        append_sheet(fmt.upper(), csv.reader(stream, delimiter="," if fmt == "csv" else "\t"))
    else:
        with ZipFile(io.BytesIO(data)) as archive:
            if len(archive.infolist()) > 4096:
                raise ValueError

            def read(name):
                info = archive.getinfo(_path(name))
                if info.file_size > 16 * 1024**2:
                    raise ValueError
                return xml.fromstring(archive.read(info))

            def strings(node):
                return "".join(t.text or "" for t in node.iterfind(".//{*}t"))

            shared = []
            if "xl/sharedStrings.xml" in archive.namelist():
                shared = [strings(si) for si in read("xl/sharedStrings.xml").findall("{*}si")]

            def rows(root):
                for row in root.iterfind("{*}sheetData/{*}row"):
                    values = []
                    for cell in row.findall("{*}c"):
                        match = re.fullmatch(r"([A-Z]{1,3})[0-9]+", cell.attrib.get("r", ""))
                        col = len(values) + 1
                        if match:
                            col = 0
                            for letter in match[1]:
                                col = 26 * col + ord(letter) - 64
                        if col <= len(values):
                            raise ValueError
                        if col > 64:
                            yield values + [""] * (65 - len(values))
                            break
                        values.extend([""] * (col - 1 - len(values)))
                        value = cell.findtext("{*}v", "")
                        formula = cell.findtext("{*}f")
                        if formula:
                            value = "=" + formula
                        elif cell.get("t") == "s":
                            if not value.isdecimal():
                                raise ValueError
                            value = shared[int(value)]
                        elif cell.get("t") == "inlineStr":
                            value = strings(cell)
                        values.append(value)
                    else:
                        yield values

            targets = {
                rel.attrib["Id"]: rel.attrib["Target"]
                for rel in read("xl/_rels/workbook.xml.rels")
                if rel.get("TargetMode") != "External"
            }
            for sheet in read("xl/workbook.xml").iterfind("{*}sheets/{*}sheet"):
                if sheet.get("state", "visible") != "visible":
                    continue
                if len(sheets) == 12:
                    truncated = True
                    break
                rid = next(v for k, v in sheet.attrib.items() if k.endswith("}id"))
                target = targets[rid].removeprefix("/xl/")
                if not re.fullmatch(r"worksheets/[^/]+\.xml", target):
                    raise ValueError
                append_sheet(sheet.attrib["name"], rows(read("xl/" + target)))
    if not sheets:
        raise ValueError
    sample = json.dumps({"sheets": sheets, "truncated": truncated}, ensure_ascii=False)
    return {"format": fmt, "chapters": [{"title": "", "text": sample}]}


def _document(data, fmt):
    if fmt in {"csv", "tsv", "xlsx"}:
        return _table_preview(data, fmt)
    if data.startswith(b"%PDF-"):
        return _pdf(data)
    if fmt == "pptx":
        with ZipFile(io.BytesIO(data)) as z:
            slides = [
                item
                for item in z.infolist()
                if re.fullmatch(r"ppt/slides/slide[0-9]+\.xml", item.filename)
            ]
            if not slides or len(slides) > 200 or sum(i.file_size for i in slides) > 16 * 1024**2:
                raise ValueError
            slides.sort(key=lambda i: int(PurePosixPath(i.filename).stem[5:]))
            text = "\n\n".join(_text(xml.fromstring(z.read(item))) for item in slides)
    elif fmt == "docx":
        with ZipFile(io.BytesIO(data)) as z:
            info = z.getinfo("word/document.xml")
            if len(z.infolist()) > 4096 or info.file_size > 16 * 1024**2:
                raise ValueError
            doc = xml.fromstring(z.read(info))
            text = "\n\n".join(_text(p) for p in doc.iterfind(".//{*}p"))
    elif fmt in {"md", "txt", "tex", "html"}:
        if len(data) > 10 * 1024**2:
            raise ValueError
        text = data.decode("utf-8-sig").strip()
        if fmt == "html":
            from html.parser import HTMLParser

            class PlainText(HTMLParser):
                hidden = 0

                def handle_starttag(self, tag, attrs):
                    if tag in ("script", "style", "head"):
                        self.hidden += 1

                def handle_endtag(self, tag):
                    if tag in ("script", "style", "head"):
                        self.hidden = max(0, self.hidden - 1)

                def handle_data(self, data):
                    if not self.hidden:
                        parts.append(data)

            parts = []
            parser = PlainText()
            parser.feed(text)
            parser.close()
            text = "\n".join(parts)
    else:
        return _epub(data)
    if not text.strip() or "\0" in text:
        raise ValueError
    return {
        "format": fmt,
        "title": "",
        "authors": "",
        "identifier": "",
        "sample": text[:24000],
        "chapters": [
            {"title": str(i // 32000 + 1), "text": text[i : i + 32000]}
            for i in range(0, len(text), 32000)
        ],
    }


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (8, 9))
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2, 512 * 1024**2))
    try:
        data = sys.stdin.buffer.read(100 * 1024**2 + 1)
        if not data or len(data) > 100 * 1024**2:
            raise ValueError
        mode = sys.argv[1] if len(sys.argv) > 1 else ""
        if len(sys.argv) == 3:
            result = _pdf(
                data,
                int(sys.argv[2]),
                mode == "pdf-layout",
                fallback_text=mode == "pdf-text-fallback",
            )
        elif mode == "pdf-inspect":
            result = _pdf(data, structure_only=True)
        else:
            result = _document(data, mode)
        output = json.dumps(result, ensure_ascii=False).encode()
        if len(output) > 12 * 1024**2 or b"\\u0000" in output:
            raise ValueError
        sys.stdout.buffer.write(output)
    except _EncryptedPDF:
        sys.exit(21)
    except (MemoryError, RecursionError):
        sys.exit(22)
    except Exception:
        # Do not emit tracebacks, parser metadata or document content. The
        # parent reports only these bounded status codes.
        sys.exit(20)
