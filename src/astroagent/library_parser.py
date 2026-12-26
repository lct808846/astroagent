"""Resource-limited document worker. Only plain text leaves this process."""

import io
import json
import re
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


def _pdf(raw):
    from pypdf import PdfReader

    if not raw.rstrip().endswith(b"%%EOF"):
        raise ValueError
    reader = PdfReader(io.BytesIO(raw), strict=True)
    if reader.is_encrypted or not 1 <= len(reader.pages) <= 5000:
        raise ValueError
    meta = reader.metadata or {}
    samples = [str(meta.get(k) or "") for k in ("/Title", "/Keywords", "/Subject")]
    for index in range(min(4, len(reader.pages))):
        try:
            samples.append(reader.pages[index].extract_text()[:5000])
        except (ValueError, KeyError, UnicodeError, NotImplementedError):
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


def _document(data, fmt):
    if data.startswith(b"%PDF-"):
        return _pdf(data)
    if fmt == "docx":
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
    data = sys.stdin.buffer.read(100 * 1024**2 + 1)
    result = _document(data, sys.argv[1] if len(sys.argv) > 1 else "")
    output = json.dumps(result, ensure_ascii=False).encode()
    if len(output) > 12 * 1024**2 or b"\\u0000" in output:
        raise ValueError
    sys.stdout.buffer.write(output)
