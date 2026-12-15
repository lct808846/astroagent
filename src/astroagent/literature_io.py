"""Deterministic BibTeX & RIS parser, AASTeX journal macro map, and safe exporter.

All scanning uses bounded linear state machines (no backtracking regexes on untrusted input).
"""

from __future__ import annotations

import io
import re
import unicodedata
from dataclasses import dataclass, field
from typing import BinaryIO, Literal

from astroagent.errors import ServiceError
from astroagent.literature_schemas import (
    MAX_LITERATURE_BATCH_IMPORT,
    LiteratureImportCandidate,
    LiteratureItem,
    normalize_arxiv_id,
    normalize_bibcode,
    normalize_tags,
    normalize_title_key,
    validate_doi,
    verified_doi_urls,
)

MAX_IMPORT_BYTES = 2 * 1024 * 1024

# Standard AASTeX / NASA ADS journal macro -> canonical full title
ADS_JOURNAL_MACROS: dict[str, str] = {
    "\\aj": "The Astronomical Journal",
    "\\actaa": "Acta Astronomica",
    "\\araa": "Annual Review of Astronomy and Astrophysics",
    "\\apj": "The Astrophysical Journal",
    "\\apjl": "The Astrophysical Journal Letters",
    "\\apjs": "The Astrophysical Journal Supplement Series",
    "\\ao": "Applied Optics",
    "\\apss": "Astrophysics and Space Science",
    "\\aap": "Astronomy and Astrophysics",
    "\\aapr": "Astronomy and Astrophysics Reviews",
    "\\aaps": "Astronomy and Astrophysics Supplement Series",
    "\\azh": "Astronomicheskii Zhurnal",
    "\\baas": "Bulletin of the American Astronomical Society",
    "\\caa": "Chinese Astronomy and Astrophysics",
    "\\cjaa": "Chinese Journal of Astronomy and Astrophysics",
    "\\chjaa": "Chinese Journal of Astronomy and Astrophysics",
    "\\raa": "Research in Astronomy and Astrophysics",
    "\\icarus": "Icarus",
    "\\jcap": "Journal of Cosmology and Astroparticle Physics",
    "\\jrasc": "Journal of the Royal Astronomical Society of Canada",
    "\\memras": "Memoirs of the Royal Astronomical Society",
    "\\mnras": "Monthly Notices of the Royal Astronomical Society",
    "\\mnrasl": "Monthly Notices of the Royal Astronomical Society Letters",
    "\\na": "New Astronomy",
    "\\nar": "New Astronomy Reviews",
    "\\pra": "Physical Review A",
    "\\prb": "Physical Review B",
    "\\prc": "Physical Review C",
    "\\prd": "Physical Review D",
    "\\pre": "Physical Review E",
    "\\prl": "Physical Review Letters",
    "\\pasa": "Publications of the Astronomical Society of Australia",
    "\\pasp": "Publications of the Astronomical Society of the Pacific",
    "\\pasj": "Publications of the Astronomical Society of Japan",
    "\\rmxaa": "Revista Mexicana de Astronomia y Astrofisica",
    "\\qjras": "Quarterly Journal of the Royal Astronomical Society",
    "\\skytel": "Sky and Telescope",
    "\\solphys": "Solar Physics",
    "\\sovast": "Soviet Astronomy",
    "\\ssr": "Space Science Reviews",
    "\\zap": "Zeitschrift fuer Astrophysik",
    "\\nat": "Nature",
    "\\iaucirc": "IAU Circulars",
    "\\aplett": "Astrophysics Letters",
    "\\apspr": "Astrophysics Space Physics Research",
    "\\bain": "Bulletin Astronomical Institute of the Netherlands",
    "\\fcp": "Fundamental Cosmic Physics",
    "\\gca": "Geochimica Cosmochimica Acta",
    "\\grl": "Geophysics Research Letters",
    "\\jcp": "Journal of Chemical Physics",
    "\\jgr": "Journal of Geophysical Research",
    "\\jqsrt": "Journal of Quantitiative Spectroscopy and Radiative Transfer",
    "\\memsai": "Memorie della Societa Astronomica Italiana",
    "\\nphysa": "Nuclear Physics A",
    "\\physrep": "Physics Reports",
    "\\physscr": "Physica Scripta",
    "\\planss": "Planetary Space Science",
    "\\procspie": "Proceedings of the SPIE",
    "\\sci": "Science",
}

# Normalized journal name / common abbreviation -> ADS macro
_JOURNAL_TO_MACRO: dict[str, str] = {}
for _macro, _full in ADS_JOURNAL_MACROS.items():
    _JOURNAL_TO_MACRO[_full.casefold()] = _macro
    _JOURNAL_TO_MACRO[_macro.casefold()] = _macro
_JOURNAL_TO_MACRO.update(
    {
        "a&a": "\\aap",
        "astron. astrophys.": "\\aap",
        "astronomy & astrophysics": "\\aap",
        "a&as": "\\aaps",
        "apj": "\\apj",
        "astrophys. j.": "\\apj",
        "apjl": "\\apjl",
        "astrophys. j. lett.": "\\apjl",
        "apjs": "\\apjs",
        "astrophys. j. suppl.": "\\apjs",
        "astrophys. j. suppl. ser.": "\\apjs",
        "aj": "\\aj",
        "astron. j.": "\\aj",
        "mnras": "\\mnras",
        "mon. not. r. astron. soc.": "\\mnras",
        "pasp": "\\pasp",
        "pasj": "\\pasj",
        "ara&a": "\\araa",
        "annu. rev. astron. astrophys.": "\\araa",
        "raa": "\\raa",
        "res. astron. astrophys.": "\\raa",
        "research in astronomy and astrophysics": "\\raa",
        "nature": "\\nat",
        "science": "\\sci",
    }
)

_ADS_19CHAR_BIBCODE_RE = re.compile(r"^\d{4}[A-Za-z0-9.&]{15}$")
_YEAR_RE = re.compile(r"\b(1[5-9]\d{2}|20\d{2}|21\d{2})\b")
_ADS_ABS_EXTRACT_RE = re.compile(
    r"https?://(?:ui\.)?adsabs\.harvard\.edu/abs/([^/?#\s}]+)", re.IGNORECASE
)
_ARXIV_INLINE_RE = re.compile(
    r"(?:arxiv[:\s/]+)(\d{4}\.\d{4,5}(?:v\d+)?|[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)",
    re.IGNORECASE,
)

# Common LaTeX accent commands -> Unicode combining mark or direct char
_ACCENT_COMBINING: dict[str, str] = {
    "'": "\u0301",  # acute
    "`": "\u0300",  # grave
    "^": "\u0302",  # circumflex
    '"': "\u0308",  # diaeresis/umlaut
    "~": "\u0303",  # tilde
    "=": "\u0304",  # macron
    ".": "\u0307",  # dot above
    "u": "\u0306",  # breve
    "v": "\u030c",  # caron
    "H": "\u030b",  # double acute
    "c": "\u0327",  # cedilla
    "k": "\u0328",  # ogonek
    "r": "\u030a",  # ring above
    "d": "\u0323",  # dot below
}
_SPECIAL_LATEX_CHARS: dict[str, str] = {
    "\\o": "ø",
    "\\O": "Ø",
    "\\l": "ł",
    "\\L": "Ł",
    "\\aa": "å",
    "\\AA": "Å",
    "\\ae": "æ",
    "\\AE": "Æ",
    "\\oe": "œ",
    "\\OE": "Œ",
    "\\ss": "ß",
    "\\i": "ı",
    "\\j": "ȷ",
    "\\&": "&",
    "\\%": "%",
    "\\_": "_",
    "\\#": "#",
    "\\$": "$",
    "--": "–",
    "---": "—",
}


@dataclass(slots=True)
class ParsedBibRecord:
    index: int
    entry_type: str
    citekey: str | None
    candidate: LiteratureImportCandidate
    tags: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def expand_journal_macro(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    mapped = ADS_JOURNAL_MACROS.get(cleaned.lower())
    if mapped:
        return mapped
    return cleaned


def journal_to_ads_macro(publication: str | None) -> str | None:
    if not publication:
        return None
    cleaned = " ".join(publication.strip().split())
    if not cleaned:
        return None
    return _JOURNAL_TO_MACRO.get(cleaned.casefold())


def decode_latex_text(raw: str) -> str:
    """Decode common LaTeX accents & protective braces linearly without stripping math."""
    if not raw:
        return ""
    s = raw
    # Replace accent macros like {\'e}, \'{e}, \'e, {\"o}, \v{s}, \c{c}
    out: list[str] = []
    i = 0
    n = len(s)
    in_math = False
    while i < n:
        ch = s[i]
        if ch == "$" and (i == 0 or s[i - 1] != "\\"):
            in_math = not in_math
            out.append(ch)
            i += 1
            continue
        if in_math:
            out.append(ch)
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            nxt = s[i + 1]
            # Symbolic accent: \', \`, \^, \", \~, \=, \.
            if nxt in _ACCENT_COMBINING and not nxt.isalpha():
                comb = _ACCENT_COMBINING[nxt]
                j = i + 2
                while j < n and s[j] == " ":
                    j += 1
                base = ""
                if j < n and s[j] == "{":
                    end = s.find("}", j + 1)
                    if end != -1 and end - j <= 6:
                        inner = s[j + 1 : end]
                        if inner == "\\i":
                            inner = "i"
                        elif inner == "\\j":
                            inner = "j"
                        base = inner
                        j = end + 1
                elif j < n:
                    base = s[j]
                    j += 1
                if base:
                    out.append(unicodedata.normalize("NFC", base + comb))
                    i = j
                    continue
            # Letter accent command followed by {x} or space + x: \v{s}, \c{c}, \u{g}, \H{o}
            if nxt in _ACCENT_COMBINING and nxt.isalpha() and i + 2 < n and s[i + 2] in ("{", " "):
                comb = _ACCENT_COMBINING[nxt]
                j = i + 2
                while j < n and s[j] == " ":
                    j += 1
                if j < n and s[j] == "{":
                    end = s.find("}", j + 1)
                    if end != -1 and end - j <= 6:
                        base = s[j + 1 : end]
                        if base == "\\i":
                            base = "i"
                        out.append(unicodedata.normalize("NFC", base + comb))
                        i = end + 1
                        continue
                elif j < n and s[j].isalpha():
                    out.append(unicodedata.normalize("NFC", s[j] + comb))
                    i = j + 1
                    continue
            # Special single-word macros: \aa, \o, \l, \ss, \&, etc.
            matched_macro = None
            if nxt.isalpha():
                k = i + 1
                while k < n and s[k].isalpha():
                    k += 1
                word = s[i:k]
                if word in _SPECIAL_LATEX_CHARS:
                    matched_macro = (word, k)
                elif word in ADS_JOURNAL_MACROS:
                    out.append(ADS_JOURNAL_MACROS[word])
                    i = k
                    continue
            else:
                two = s[i : i + 2]
                if two in _SPECIAL_LATEX_CHARS:
                    matched_macro = (two, i + 2)
            if matched_macro is not None:
                word, k = matched_macro
                out.append(_SPECIAL_LATEX_CHARS[word])
                # Swallow trailing {} or single space after alphabetic macro
                if word[1:].isalpha():
                    if k + 1 < n and s[k : k + 2] == "{}":
                        k += 2
                    elif k < n and s[k] == " ":
                        k += 1
                i = k
                continue
        if ch in ("{", "}"):
            i += 1
            continue
        if ch == "~":
            out.append(" ")
            i += 1
            continue
        out.append(ch)
        i += 1
    collapsed = " ".join("".join(out).split())
    return collapsed.replace("---", "—").replace("--", "–")


def _split_bibtex_authors(raw: str) -> list[str]:
    """Split BibTeX author list on top-level `and` (respecting brace depth)."""
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch == "{":
            depth += 1
            buf.append(ch)
            i += 1
            continue
        if ch == "}":
            depth = max(0, depth - 1)
            buf.append(ch)
            i += 1
            continue
        if depth == 0 and raw[i : i + 3].lower() == "and":
            prev_ok = i == 0 or raw[i - 1].isspace()
            next_ok = i + 3 == n or raw[i + 3].isspace()
            if prev_ok and next_ok:
                token = decode_latex_text("".join(buf)).strip()
                if token and token.lower() != "others":
                    parts.append(token[:120])
                buf = []
                i += 3
                continue
        buf.append(ch)
        i += 1
    tail = decode_latex_text("".join(buf)).strip()
    if tail and tail.lower() != "others":
        parts.append(tail[:120])
    return parts[:100]


def _extract_year(raw: str | None) -> int | None:
    if not raw:
        return None
    m = _YEAR_RE.search(raw)
    if not m:
        return None
    val = int(m.group(1))
    return val if 1 <= val <= 9999 else None


def _extract_bibcode_and_arxiv(
    *,
    citekey: str | None,
    adsurl: str | None,
    url: str | None,
    eprint: str | None,
    archive_prefix: str | None,
    extra_text: str | None = None,
) -> tuple[str | None, str | None]:
    bibcode: str | None = None
    arxiv_id: str | None = None

    for candidate_url in (adsurl, url, extra_text):
        if not candidate_url:
            continue
        m = _ADS_ABS_EXTRACT_RE.search(candidate_url)
        if m:
            norm = normalize_bibcode(m.group(1))
            if norm:
                bibcode = norm
                break

    if bibcode is None and citekey and _ADS_19CHAR_BIBCODE_RE.fullmatch(citekey.strip()):
        bibcode = normalize_bibcode(citekey.strip())

    if eprint:
        if not archive_prefix or "arxiv" in archive_prefix.lower():
            arxiv_id = normalize_arxiv_id(eprint)
    if arxiv_id is None:
        for candidate_text in (url, adsurl, extra_text):
            if not candidate_text:
                continue
            norm = normalize_arxiv_id(candidate_text)
            if norm:
                arxiv_id = norm
                break
            m = _ARXIV_INLINE_RE.search(candidate_text)
            if m:
                norm = normalize_arxiv_id(m.group(1))
                if norm:
                    arxiv_id = norm
                    break
    return bibcode, arxiv_id


def _validate_raw_text(raw: str | bytes) -> str:
    if isinstance(raw, bytes):
        if len(raw) > MAX_IMPORT_BYTES:
            raise ServiceError(
                413, "literature_import_too_large", "导入文件超过 2 MiB 上限，请拆分后分批导入。"
            )
        if b"\x00" in raw:
            raise ServiceError(
                422,
                "literature_import_binary",
                ("导入文件包含非法二进制空字节，仅支持 UTF-8 文本。"),
            )
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ServiceError(
                422, "literature_import_encoding", "文件不是有效的 UTF-8 文本，请转码后重试。"
            ) from exc
    else:
        if "\x00" in raw:
            raise ServiceError(422, "literature_import_binary", "导入文本包含非法空字节。")
        encoded = raw.encode("utf-8")
        if len(encoded) > MAX_IMPORT_BYTES:
            raise ServiceError(
                413, "literature_import_too_large", "导入文本超过 2 MiB 上限，请分批粘贴。"
            )
        text = raw.lstrip("\ufeff")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def detect_import_format(text: str) -> Literal["bibtex", "ris"]:
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("%"):
            continue
        if re.match(r"^TY\s{1,2}-\s*", stripped):
            return "ris"
        if stripped.startswith("@"):
            return "bibtex"
    if re.search(r"(?m)^TY\s{1,2}-\s*", text):
        return "ris"
    if "@" in text and ("{" in text or "(" in text):
        return "bibtex"
    raise ServiceError(
        422,
        "literature_format_unrecognized",
        "无法识别为有效的 BibTeX 或 RIS 书目格式，请核对内容。",
    )


def _skip_ws_and_comments(text: str, pos: int) -> int:
    n = len(text)
    while pos < n:
        ch = text[pos]
        if ch.isspace():
            pos += 1
        elif ch == "%":
            nl = text.find("\n", pos)
            pos = n if nl == -1 else nl + 1
        else:
            break
    return pos


def _read_bibtex_atom(text: str, pos: int, strings: dict[str, str]) -> tuple[str, int]:
    n = len(text)
    pos = _skip_ws_and_comments(text, pos)
    if pos >= n:
        return "", pos
    ch = text[pos]
    if ch == "{":
        depth = 1
        pos += 1
        start = pos
        while pos < n and depth > 0:
            c = text[pos]
            if c == "\\" and pos + 1 < n:
                pos += 2
                continue
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return text[start:pos], pos + 1
            pos += 1
        return text[start:pos], pos
    if ch == '"':
        depth = 0
        pos += 1
        start = pos
        while pos < n:
            c = text[pos]
            if c == "\\" and pos + 1 < n:
                pos += 2
                continue
            if c == "{":
                depth += 1
            elif c == "}":
                depth = max(0, depth - 1)
            elif c == '"' and depth == 0:
                return text[start:pos], pos + 1
            pos += 1
        return text[start:pos], pos
    # Bare word / number / @string macro reference
    start = pos
    while pos < n and text[pos] not in ",})#\n\r\t ":
        pos += 1
    token = text[start:pos].strip()
    if token.lower() in strings:
        return strings[token.lower()], pos
    return token, pos


def _read_bibtex_value(text: str, pos: int, strings: dict[str, str]) -> tuple[str, int]:
    parts: list[str] = []
    n = len(text)
    while pos < n:
        atom, pos = _read_bibtex_atom(text, pos, strings)
        parts.append(atom)
        pos = _skip_ws_and_comments(text, pos)
        if pos < n and text[pos] == "#":
            pos += 1
            continue
        break
    return "".join(parts), pos


def parse_bibtex(raw: str | bytes) -> tuple[list[ParsedBibRecord], list[str]]:
    """Deterministically parse BibTeX/BibLaTeX into structured candidates."""
    text = _validate_raw_text(raw)
    n = len(text)
    pos = 0
    strings: dict[str, str] = {
        "jan": "January",
        "feb": "February",
        "mar": "March",
        "apr": "April",
        "may": "May",
        "jun": "June",
        "jul": "July",
        "aug": "August",
        "sep": "September",
        "oct": "October",
        "nov": "November",
        "dec": "December",
    }
    records: list[ParsedBibRecord] = []
    global_warnings: list[str] = []

    while pos < n:
        at = text.find("@", pos)
        if at == -1:
            break
        # Ignore @ inside a % comment line
        line_start = text.rfind("\n", 0, at) + 1
        if "%" in text[line_start:at]:
            nl = text.find("\n", at)
            pos = n if nl == -1 else nl + 1
            continue
        pos = at + 1
        type_start = pos
        while pos < n and (text[pos].isalnum() or text[pos] in "_-"):
            pos += 1
        entry_type = text[type_start:pos].strip().lower()
        pos = _skip_ws_and_comments(text, pos)
        if not entry_type or pos >= n or text[pos] not in "{(":
            continue
        open_ch = text[pos]
        close_ch = "}" if open_ch == "{" else ")"
        pos += 1

        # Find matching entry body bounds linearly
        if entry_type in {"comment", "preamble"}:
            depth = 1
            while pos < n and depth > 0:
                c = text[pos]
                if c == "\\" and pos + 1 < n:
                    pos += 2
                    continue
                if c == open_ch:
                    depth += 1
                elif c == close_ch:
                    depth -= 1
                pos += 1
            continue

        if entry_type == "string":
            pos = _skip_ws_and_comments(text, pos)
            k_start = pos
            while pos < n and text[pos] not in "=\n\r\t " + close_ch:
                pos += 1
            macro_name = text[k_start:pos].strip().lower()
            pos = _skip_ws_and_comments(text, pos)
            if pos < n and text[pos] == "=":
                pos += 1
                val, pos = _read_bibtex_value(text, pos, strings)
                if macro_name:
                    strings[macro_name] = val
            # Advance to closing delimiter
            while pos < n and text[pos] != close_ch:
                pos += 1
            if pos < n:
                pos += 1
            continue

        # Normal BibTeX entry: citekey, then key=value pairs
        pos = _skip_ws_and_comments(text, pos)
        key_start = pos
        while pos < n and text[pos] not in ",\n\r" + close_ch:
            pos += 1
        citekey = text[key_start:pos].strip() or None
        if pos < n and text[pos] == ",":
            pos += 1

        fields: dict[str, str] = {}
        while pos < n:
            pos = _skip_ws_and_comments(text, pos)
            if pos >= n:
                break
            if text[pos] == close_ch:
                pos += 1
                break
            if text[pos] == ",":
                pos += 1
                continue
            fname_start = pos
            while pos < n and (text[pos].isalnum() or text[pos] in "_-"):
                pos += 1
            fname = text[fname_start:pos].strip().lower()
            pos = _skip_ws_and_comments(text, pos)
            if not fname or pos >= n or text[pos] != "=":
                # Skip malformed token until comma or close_ch
                while pos < n and text[pos] not in "," + close_ch:
                    pos += 1
                continue
            pos += 1
            val, pos = _read_bibtex_value(text, pos, strings)
            fields[fname] = val.strip()
            pos = _skip_ws_and_comments(text, pos)
            if pos < n and text[pos] == ",":
                pos += 1

        if not fields and not citekey:
            continue

        if len(records) >= MAX_LITERATURE_BATCH_IMPORT:
            raise ServiceError(
                422,
                "literature_batch_too_many",
                f"单次批量导入最多支持 {MAX_LITERATURE_BATCH_IMPORT} 条记录，"
                "请拆分文件后分批导入。",
            )

        warnings: list[str] = []
        title = decode_latex_text(fields.get("title", "")) or None
        if title and len(title) > 500:
            title = title[:500]
            warnings.append("标题超过 500 字符已截断。")
        authors = _split_bibtex_authors(fields.get("author") or fields.get("editor") or "")
        year = _extract_year(fields.get("year") or fields.get("date"))
        raw_journal = (
            fields.get("journal")
            or fields.get("journaltitle")
            or fields.get("booktitle")
            or fields.get("series")
            or ""
        ).strip()
        expanded_journal = expand_journal_macro(raw_journal)
        publication = (
            decode_latex_text(expanded_journal)
            if expanded_journal and expanded_journal == raw_journal
            else expanded_journal
        )
        if publication and len(publication) > 300:
            publication = publication[:300]

        raw_doi = fields.get("doi", "").strip()
        dois: list[str] = []
        if raw_doi:
            for part in re.split(r"[\s,;]+", raw_doi):
                norm_doi = validate_doi(part)
                if norm_doi and norm_doi not in dois:
                    dois.append(norm_doi)

        bibcode, arxiv_id = _extract_bibcode_and_arxiv(
            citekey=citekey,
            adsurl=fields.get("adsurl"),
            url=fields.get("url"),
            eprint=fields.get("eprint"),
            archive_prefix=fields.get("archiveprefix"),
        )
        abstract = decode_latex_text(fields.get("abstract", "")) or None
        if abstract and len(abstract) > 20000:
            abstract = abstract[:20000]

        raw_kw = fields.get("keywords", "")
        parsed_tags: list[str] = []
        if raw_kw:
            raw_list = [
                k.strip() for k in re.split(r"[;,]", decode_latex_text(raw_kw)) if k.strip()
            ]
            try:
                parsed_tags = normalize_tags(raw_list[:10])
            except ValueError:
                parsed_tags = []

        if not title and not bibcode and not dois:
            warnings.append("该条目缺少标题、Bibcode 与 DOI，已跳过。")
            global_warnings.append(
                f"跳过第 {len(records) + 1} 条不完整 BibTeX 条目（缺少标题与标识）。"
            )
            continue
        if not title:
            warnings.append("条目缺少标题，建议启用 ADS 核验补全。")

        candidate = LiteratureImportCandidate(
            provider="manual",
            bibcode=bibcode,
            title=title,
            authors=authors,
            year=year,
            publication=publication,
            doi=dois,
            doi_urls=verified_doi_urls(dois),
            arxiv_id=arxiv_id,
            abstract=abstract,
            citation_count=None,
            source=None,
            external_refs={"bibtex_citekey": citekey} if citekey else {},
            import_source="bibtex_import",
            import_identifier=bibcode or (dois[0] if dois else citekey),
        )
        records.append(
            ParsedBibRecord(
                index=len(records),
                entry_type=entry_type,
                citekey=citekey,
                candidate=candidate,
                tags=parsed_tags,
                warnings=warnings,
            )
        )

    return records, global_warnings


def parse_ris(raw: str | bytes) -> tuple[list[ParsedBibRecord], list[str]]:
    """Deterministically parse standard UTF-8 RIS records."""
    text = _validate_raw_text(raw)
    tag_re = re.compile(r"^([A-Z0-9]{2})\s{1,2}-\s?(.*)$")

    raw_blocks: list[dict[str, list[str]]] = []
    current: dict[str, list[str]] | None = None
    last_tag: str | None = None

    for line in text.splitlines():
        m = tag_re.match(line)
        if m:
            tag, value = m.group(1), m.group(2).strip()
            if tag == "TY":
                if current is not None:
                    raw_blocks.append(current)
                current = {"TY": [value]}
                last_tag = "TY"
            elif tag == "ER":
                if current is not None:
                    raw_blocks.append(current)
                    current = None
                last_tag = None
            elif current is not None:
                current.setdefault(tag, []).append(value)
                last_tag = tag
        elif current is not None and last_tag is not None and line.strip():
            # Continuation line for multiline abstracts/titles
            current[last_tag][-1] = (current[last_tag][-1] + " " + line.strip()).strip()
    if current is not None:
        raw_blocks.append(current)

    if len(raw_blocks) > MAX_LITERATURE_BATCH_IMPORT:
        raise ServiceError(
            422,
            "literature_batch_too_many",
            f"单次批量导入最多支持 {MAX_LITERATURE_BATCH_IMPORT} 条 RIS 记录，请分批导入。",
        )

    records: list[ParsedBibRecord] = []
    global_warnings: list[str] = []
    for block in raw_blocks:
        warnings: list[str] = []
        entry_type = (block.get("TY") or ["JOUR"])[0]
        title = next(
            (v for tag in ("T1", "TI", "ST") for v in block.get(tag, []) if v.strip()),
            None,
        )
        if title and len(title) > 500:
            title = title[:500]
        authors: list[str] = []
        for tag in ("AU", "A1", "A2"):
            for author in block.get(tag, []):
                cleaned = " ".join(author.split())
                if cleaned and cleaned not in authors:
                    authors.append(cleaned[:120])
        year = next(
            (
                _extract_year(v)
                for tag in ("PY", "Y1", "DA")
                for v in block.get(tag, [])
                if _extract_year(v)
            ),
            None,
        )
        publication = next(
            (v for tag in ("JF", "JO", "T2", "JA") for v in block.get(tag, []) if v.strip()),
            None,
        )
        if publication:
            publication = expand_journal_macro(publication)
            if publication and len(publication) > 300:
                publication = publication[:300]
        dois: list[str] = []
        for raw_doi in block.get("DO", []):
            norm_doi = validate_doi(raw_doi)
            if norm_doi and norm_doi not in dois:
                dois.append(norm_doi)
        urls = [*block.get("UR", []), *block.get("L1", []), *block.get("L2", [])]
        notes = " ".join([*block.get("N1", []), *block.get("M1", []), *block.get("AN", [])])
        bibcode, arxiv_id = _extract_bibcode_and_arxiv(
            citekey=None,
            adsurl=next((u for u in urls if "adsabs.harvard.edu" in u.lower()), None),
            url=urls[0] if urls else None,
            eprint=None,
            archive_prefix=None,
            extra_text=notes,
        )
        abstract = " ".join([*block.get("AB", []), *block.get("N2", [])]).strip() or None
        if abstract and len(abstract) > 20000:
            abstract = abstract[:20000]
        raw_kw = [k.strip() for k in block.get("KW", []) if k.strip()]
        try:
            tags = normalize_tags(raw_kw[:10])
        except ValueError:
            tags = []

        if not title and not bibcode and not dois:
            global_warnings.append("跳过 1 条缺少标题与标识的 RIS 记录。")
            continue
        candidate = LiteratureImportCandidate(
            provider="manual",
            bibcode=bibcode,
            title=title,
            authors=authors[:100],
            year=year,
            publication=publication,
            doi=dois,
            doi_urls=verified_doi_urls(dois),
            arxiv_id=arxiv_id,
            abstract=abstract,
            citation_count=None,
            source=None,
            external_refs={},
            import_source="ris_import",
            import_identifier=bibcode or (dois[0] if dois else None),
        )
        records.append(
            ParsedBibRecord(
                index=len(records),
                entry_type=entry_type,
                citekey=bibcode,
                candidate=candidate,
                tags=tags,
                warnings=warnings,
            )
        )
    return records, global_warnings


def parse_batch_literature(
    raw: str | bytes, fmt: Literal["auto", "bibtex", "ris"] = "auto"
) -> tuple[Literal["bibtex", "ris"], list[ParsedBibRecord], list[str]]:
    text = _validate_raw_text(raw)
    detected: Literal["bibtex", "ris"] = detect_import_format(text) if fmt == "auto" else fmt
    if detected == "ris":
        records, warnings = parse_ris(text)
    else:
        records, warnings = parse_bibtex(text)
    if not records:
        raise ServiceError(
            422,
            "literature_batch_empty",
            "未解析到任何有效书目条目，请检查文件内容与格式。",
        )
    return detected, records, warnings


# ----------------------------------------------------------------------
# Deterministic Citation Keys, BibTeX Export & RIS Export
# ----------------------------------------------------------------------


def _sanitize_bibtex_value(value: str) -> str:
    """Ensure braces are balanced and control chars removed so .bib cannot break."""
    cleaned = value.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    cleaned = " ".join(cleaned.split())
    # Balance braces by escaping unmatched braces
    out: list[str] = []
    depth = 0
    for ch in cleaned:
        if ch == "{":
            depth += 1
            out.append(ch)
        elif ch == "}":
            if depth > 0:
                depth -= 1
                out.append(ch)
            else:
                out.append("\\}")
        else:
            out.append(ch)
    if depth > 0:
        # Escape excess opens by replacing all braces conservatively
        return cleaned.replace("{", "\\{").replace("}", "\\}")
    return "".join(out)


def _base_manual_citekey(item: LiteratureItem) -> str:
    surname = "Ref"
    if item.authors:
        first = item.authors[0].strip()
        raw_surname = first.split(",", 1)[0] if "," in first else first.split()[-1]
        ascii_surname = (
            unicodedata.normalize("NFKD", raw_surname).encode("ascii", "ignore").decode("ascii")
        )
        ascii_surname = re.sub(r"[^A-Za-z0-9]", "", ascii_surname)
        if ascii_surname:
            surname = ascii_surname[:20].capitalize()
    year_str = str(item.year) if item.year else "nd"
    word = ""
    stop = {"the", "and", "for", "with", "from", "into", "study", "analysis", "based", "using"}
    for tok in normalize_title_key(item.title).split():
        ascii_tok = unicodedata.normalize("NFKD", tok).encode("ascii", "ignore").decode("ascii")
        ascii_tok = re.sub(r"[^A-Za-z0-9]", "", ascii_tok)
        if len(ascii_tok) >= 3 and ascii_tok.lower() not in stop:
            word = ascii_tok[:16].capitalize()
            break
    return f"{surname}{year_str}{word or item.id[:6]}"


def assign_citekeys(items: list[LiteratureItem], key_style: str = "bibcode") -> dict[str, str]:
    """Deterministically assign collision-safe citekeys keyed by item.id."""
    used: set[str] = set()
    mapping: dict[str, str] = {}
    for item in items:
        if key_style == "bibcode" and item.bibcode and not item.bibcode.startswith("MANUAL-"):
            base = re.sub(r"[\s,{}\"%#\\]", "", item.bibcode)
        else:
            base = _base_manual_citekey(item)
        key = base
        suffix_idx = 0
        while key.casefold() in used:
            suffix = chr(ord("a") + (suffix_idx % 26))
            extra = "" if suffix_idx < 26 else str(suffix_idx // 26)
            key = f"{base}{suffix}{extra}"
            suffix_idx += 1
        used.add(key.casefold())
        mapping[item.id] = key
    return mapping


def export_bibtex(
    items: list[LiteratureItem],
    *,
    key_style: str = "bibcode",
    journal_style: Literal["ads_macro", "full_name"] = "ads_macro",
    include_abstract: bool = False,
) -> tuple[str, dict[str, str]]:
    """Export LiteratureItems to clean, compilable UTF-8 BibTeX."""
    citekeys = assign_citekeys(items, key_style)
    blocks: list[str] = []
    for item in items:
        key = citekeys[item.id]
        lines = [f"@ARTICLE{{{key},"]
        if item.authors:
            safe_authors = " and ".join(f"{{{_sanitize_bibtex_value(a)}}}" for a in item.authors)
            lines.append(f"  author = {{{safe_authors}}},")
        if item.title:
            lines.append(f"  title = {{{{{_sanitize_bibtex_value(item.title)}}}}},")
        if item.publication:
            pub = item.publication.strip()
            if journal_style == "ads_macro":
                macro = journal_to_ads_macro(pub)
                if macro:
                    lines.append(f"  journal = {{{macro}}},")
                else:
                    lines.append(f"  journal = {{{_sanitize_bibtex_value(pub)}}},")
            else:
                full = expand_journal_macro(pub) or pub
                lines.append(f"  journal = {{{_sanitize_bibtex_value(full)}}},")
        if item.year is not None:
            lines.append(f"  year = {{{item.year}}},")
        if item.doi:
            lines.append(f"  doi = {{{_sanitize_bibtex_value(item.doi[0])}}},")
        if item.arxiv_id:
            lines.append("  archivePrefix = {arXiv},")
            lines.append(f"  eprint = {{{_sanitize_bibtex_value(item.arxiv_id)}}},")
        if item.source and item.source.url:
            lines.append(f"  adsurl = {{{_sanitize_bibtex_value(item.source.url)}}},")
        elif item.bibcode and not item.bibcode.startswith("MANUAL-"):
            lines.append(
                f"  adsurl = {{https://ui.adsabs.harvard.edu/abs/{_sanitize_bibtex_value(item.bibcode)}}},"
            )
        if item.tags:
            lines.append(f"  keywords = {{{_sanitize_bibtex_value(', '.join(item.tags))}}},")
        if include_abstract and item.abstract:
            lines.append(f"  abstract = {{{_sanitize_bibtex_value(item.abstract)}}},")
        # Remove trailing comma on final field line
        if len(lines) > 1 and lines[-1].endswith(","):
            lines[-1] = lines[-1][:-1]
        lines.append("}")
        blocks.append("\n".join(lines))
    return ("\n\n".join(blocks) + "\n") if blocks else "", citekeys


def export_ris(items: list[LiteratureItem], *, include_abstract: bool = True) -> str:
    """Export LiteratureItems to UTF-8 standard RIS (compatible with Zotero / EndNote)."""
    blocks: list[str] = []
    for item in items:
        lines = ["TY  - JOUR"]
        if item.title:
            lines.append(f"T1  - {' '.join(item.title.split())}")
        for author in item.authors:
            lines.append(f"AU  - {' '.join(author.split())}")
        if item.year is not None:
            lines.append(f"PY  - {item.year}")
        if item.publication:
            full = expand_journal_macro(item.publication) or item.publication
            lines.append(f"JO  - {' '.join(full.split())}")
        if item.doi:
            lines.append(f"DO  - {item.doi[0]}")
        if item.source and item.source.url:
            lines.append(f"UR  - {item.source.url}")
        elif item.bibcode and not item.bibcode.startswith("MANUAL-"):
            lines.append(f"UR  - https://ui.adsabs.harvard.edu/abs/{item.bibcode}")
        if item.arxiv_id:
            lines.append(f"N1  - arXiv:{item.arxiv_id}")
        if item.bibcode and not item.bibcode.startswith("MANUAL-"):
            lines.append(f"AN  - {item.bibcode}")
        for tag in item.tags:
            lines.append(f"KW  - {tag}")
        if include_abstract and item.abstract:
            lines.append(f"AB  - {' '.join(item.abstract.split())}")
        lines.append("ER  - ")
        blocks.append("\n".join(lines))
    return ("\n\n".join(blocks) + "\n") if blocks else ""


# ----------------------------------------------------------------------
# V2.6: Deterministic PDF Paper Metadata & Identifier Auto-Extraction
# ----------------------------------------------------------------------

_PDF_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\]\)\},;\"'<>]+)", re.IGNORECASE)
_PDF_ARXIV_RE = re.compile(
    r"arXiv\s*:\s*(\d{4}\.\d{4,5}(?:v\d+)?|[a-z\-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)",
    re.IGNORECASE,
)
_PDF_FILENAME_ARXIV_RE = re.compile(
    r"(?:^|[_\-\s/])(\d{4}\.\d{4,5}(?:v\d+)?)(?:\.pdf)?$", re.IGNORECASE
)
_PDF_ADS_BIB_RE = re.compile(
    (
        "(?:ui\\.adsabs\\.harvard\\.edu/abs/|bibcode\\s*[:=]\\s*)((?:18|19|20)\\d{2"
        "}[A-Za-z&.\\+]{5}[0-9A-Za-z.]{9}[A-Za-z])"
    ),
    re.IGNORECASE,
)
_PDF_YEAR_RE = re.compile(r"\b((?:19|20)\d{2})\b")
_PDF_GENERIC_TITLES = {
    "untitled",
    "document",
    "microsoft word",
    "main",
    "manuscript",
    "article",
    "paper",
    "draft",
    "latex",
    "tex",
}
_PDF_JOURNAL_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"Astronomy\s*(?:&|and)\s*Astrophysics", re.IGNORECASE),
        "Astronomy & Astrophysics",
    ),
    (
        re.compile(r"The\s+Astrophysical\s+Journal\s+Letters|ApJL", re.IGNORECASE),
        "The Astrophysical Journal Letters",
    ),
    (
        re.compile(r"The\s+Astrophysical\s+Journal\s+Supplement|ApJS", re.IGNORECASE),
        "The Astrophysical Journal Supplement Series",
    ),
    (
        re.compile(r"The\s+Astrophysical\s+Journal|\bApJ\b", re.IGNORECASE),
        "The Astrophysical Journal",
    ),
    (re.compile(r"The\s+Astronomical\s+Journal", re.IGNORECASE), "The Astronomical Journal"),
    (
        re.compile(
            r"Monthly\s+Notices\s+of\s+the\s+Royal\s+Astronomical\s+Society|\bMNRAS\b",
            re.IGNORECASE,
        ),
        "Monthly Notices of the Royal Astronomical Society",
    ),
    (
        re.compile(r"Research\s+in\s+Astronomy\s+and\s+Astrophysics|\bRAA\b", re.IGNORECASE),
        "Research in Astronomy and Astrophysics",
    ),
    (
        re.compile(
            r"Publications\s+of\s+the\s+Astronomical\s+Society\s+of\s+the\s+Pacific|\bPASP\b",
            re.IGNORECASE,
        ),
        "Publications of the Astronomical Society of the Pacific",
    ),
    (
        re.compile(
            ("Publications\\s+of\\s+the\\s+Astronomical\\s+Society\\s+of\\s+Japan|\\bPASJ\\b"),
            re.IGNORECASE,
        ),
        "Publications of the Astronomical Society of Japan",
    ),
    (re.compile(r"\bNature\s+Astronomy\b", re.IGNORECASE), "Nature Astronomy"),
    (re.compile(r"\bScience\b", re.IGNORECASE), "Science"),
    (re.compile(r"\bNature\b", re.IGNORECASE), "Nature"),
)
_PDF_ABSTRACT_START_RE = re.compile(
    r"(?:^|\n)\s*(?:ABSTRACT|Abstract|摘\s*要)\s*[:.\-—]?\s*\n?",
    re.MULTILINE,
)
_PDF_ABSTRACT_STOP_RE = re.compile(
    (
        "(?:\\n\\s*(?:Key\\s*words|Keywords|Subject\\s+headings|Unified\\s+Astrono"
        "my|1[\\.\\s]+Introduction|I[\\.\\s]+INTRODUCTION|引言|关键词)\\b)"
    ),
    re.IGNORECASE,
)


@dataclass
class ExtractedPdfPaper:
    title: str | None = None
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    publication: str | None = None
    doi: str | None = None
    bibcode: str | None = None
    arxiv_id: str | None = None
    abstract: str | None = None
    page_count: int = 0
    extracted_chars: int = 0


def _clean_pdf_line(value: str) -> str:
    return " ".join(value.replace("\x00", " ").split()).strip()


def _clean_pdf_doi(raw: str) -> str | None:
    cleaned = raw.strip().rstrip(".,;:)]}>")
    return validate_doi(cleaned)


def _clean_pdf_title_candidate(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = _clean_pdf_line(value)
    if len(cleaned) < 4 or len(cleaned) > 480:
        return None
    low = cleaned.lower()
    if low in _PDF_GENERIC_TITLES or low.endswith((".tex", ".pdf", ".doc", ".docx")):
        return None
    if low.startswith(("arxiv:", "doi:", "http://", "https://", "microsoft word")):
        return None
    return cleaned


def _split_pdf_authors(raw: str | None) -> list[str]:
    if not raw:
        return []
    cleaned = _clean_pdf_line(raw)
    if not cleaned:
        return []
    parts = re.split(r"\s*;\s*|\s+and\s+|\s*&\s*", cleaned)
    if len(parts) == 1 and "," in cleaned:
        # Handle comma-separated author lists like "A. Zhang, B. Liu, C. Li"
        comma_parts = [p.strip() for p in cleaned.split(",") if p.strip()]
        if len(comma_parts) >= 2 and all(len(p.split()) >= 2 for p in comma_parts[:3]):
            parts = comma_parts
    out: list[str] = []
    for p in parts:
        item = _clean_pdf_line(re.sub(r"[\*\d†‡§]+$", "", p).strip(" ,;"))
        if 2 <= len(item) <= 100 and not re.search(
            r"@|university|institute|observatory|department", item, re.I
        ):
            if item not in out:
                out.append(item)
    return out[:40]


def _extract_pdf_abstract(text: str) -> str | None:
    match = _PDF_ABSTRACT_START_RE.search(text)
    if not match:
        return None
    tail = text[match.end() : match.end() + 4500]
    stop = _PDF_ABSTRACT_STOP_RE.search(tail)
    snippet = tail[: stop.start()] if stop else tail[:2400]
    cleaned = _clean_pdf_line(re.sub(r"-\s+\n\s*", "", snippet))
    if len(cleaned) < 30:
        return None
    return cleaned[:4000]


def _extract_first_page_title_and_authors(page1_text: str) -> tuple[str | None, list[str]]:
    raw_lines = [_clean_pdf_line(ln) for ln in page1_text.splitlines()]
    lines = [ln for ln in raw_lines if ln]
    skip_prefix = (
        "arxiv:",
        "draft version",
        "typeset using",
        "astronomy & astrophysics",
        "the astrophysical journal",
        "monthly notices",
        "research in astronomy",
        "preprint typeset",
        "©",
        "copyright",
        "received",
        "accepted",
        "doi:",
        "https://",
        "http://",
        "mnras ",
        "a&a ",
        "apj ",
        "raa ",
    )
    title_lines: list[str] = []
    idx = 0
    while idx < min(len(lines), 18):
        ln = lines[idx]
        low = ln.lower()
        if any(low.startswith(pref) for pref in skip_prefix) or len(ln) <= 3:
            if title_lines:
                break
            idx += 1
            continue
        if re.match(r"^(?:abstract|key\s*words|1[\.\s]+introduction)\b", low):
            break
        # Stop at an affiliation or likely author list after at least one title line.
        if title_lines and (
            re.search(r"@|university|institute|observatory|department", low)
            or ("," in ln and len(ln) < 120 and sum(1 for c in ln if c == ",") >= 2)
        ):
            break
        title_lines.append(ln)
        idx += 1
        if len(" ".join(title_lines)) >= 140 or len(title_lines) >= 3:
            break

    title = _clean_pdf_title_candidate(" ".join(title_lines))
    authors: list[str] = []
    if idx < len(lines):
        author_chunk: list[str] = []
        for j in range(idx, min(idx + 3, len(lines))):
            cand = lines[j]
            low = cand.lower()
            if re.match(
                ("^(?:abstract|key\\s*words|received|accepted|1[\\.\\s]+introduction)\\b"), low
            ):
                break
            if re.search(r"@|university|institute|observatory|department", low):
                break
            if len(cand) <= 140:
                author_chunk.append(cand)
        if author_chunk:
            authors = _split_pdf_authors(" ".join(author_chunk))
    return title, authors


def extract_pdf_paper_hints(pdf: bytes | BinaryIO, filename: str = "") -> ExtractedPdfPaper:
    """Extract identifiers and bibliographic metadata deterministically from a PDF paper."""
    stream = io.BytesIO(pdf) if isinstance(pdf, bytes) else pdf
    stream.seek(0)
    header = stream.read(1024)
    if not header:
        raise ServiceError(422, "pdf_empty", "上传的 PDF 文件为空。")
    if not header.lstrip().startswith(b"%PDF-"):
        raise ServiceError(422, "pdf_invalid_format", "仅支持标准 PDF 文献文件。")
    from pypdf import PdfReader

    try:
        stream.seek(0)
        reader = PdfReader(stream)
    except Exception as exc:
        raise ServiceError(422, "pdf_parse_failed", f"无法解析该 PDF 文件：{exc}") from exc

    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception as exc:
            raise ServiceError(422, "pdf_encrypted", "该 PDF 已加密，无法读取书目信息。") from exc

    page_count = len(reader.pages)
    meta = reader.metadata or {}
    meta_title = str(meta.get("/Title") or "").strip() if hasattr(meta, "get") else ""
    meta_author = str(meta.get("/Author") or "").strip() if hasattr(meta, "get") else ""
    meta_subject = str(meta.get("/Subject") or "").strip() if hasattr(meta, "get") else ""
    meta_keywords = str(meta.get("/Keywords") or "").strip() if hasattr(meta, "get") else ""
    meta_creation = str(meta.get("/CreationDate") or "").strip() if hasattr(meta, "get") else ""

    page_texts: list[str] = []
    total_chars = 0
    for page in reader.pages[:3]:
        try:
            txt = page.extract_text() or ""
        except Exception:
            txt = ""
        if txt:
            chunk = txt[: max(0, 24000 - total_chars)]
            page_texts.append(chunk)
            total_chars += len(chunk)
        if total_chars >= 24000:
            break

    combined = "\n".join([meta_title, meta_subject, meta_keywords, *page_texts])

    # 1. Identifiers (Bibcode, DOI, arXiv)
    bibcode: str | None = None
    bib_match = _PDF_ADS_BIB_RE.search(combined)
    if bib_match:
        bibcode = normalize_bibcode(bib_match.group(1))

    doi: str | None = None
    for m in _PDF_DOI_RE.finditer(combined):
        candidate_doi = _clean_pdf_doi(m.group(1))
        if candidate_doi:
            doi = candidate_doi
            break

    arxiv_id: str | None = None
    arxiv_match = _PDF_ARXIV_RE.search(combined)
    if arxiv_match:
        arxiv_id = normalize_arxiv_id(arxiv_match.group(1))
    if not arxiv_id and filename:
        fn_match = _PDF_FILENAME_ARXIV_RE.search(filename)
        if fn_match:
            arxiv_id = normalize_arxiv_id(fn_match.group(1))

    # 2. Local fallback bibliographic fields
    page1 = page_texts[0] if page_texts else ""
    page_title, page_authors = _extract_first_page_title_and_authors(page1)
    title = _clean_pdf_title_candidate(meta_title) or page_title
    if not title and filename:
        stem = re.sub(r"\.pdf$", "", filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1], flags=re.I)
        stem = _clean_pdf_line(stem.replace("_", " ").replace("-", " "))
        if stem:
            title = stem[:300]

    authors = _split_pdf_authors(meta_author) or page_authors

    publication: str | None = None
    head_scope = "\n".join([meta_subject, page1[:2500]])
    for pat, venue in _PDF_JOURNAL_PATTERNS:
        if pat.search(head_scope):
            publication = venue
            break
    if not publication and arxiv_id:
        publication = "arXiv e-prints"

    year: int | None = None
    if arxiv_id and re.match(r"^\d{4}\.", arxiv_id):
        yy = int(arxiv_id[:2])
        year = 2000 + yy if yy <= 89 else 1900 + yy
    if year is None:
        for yr_match in _PDF_YEAR_RE.finditer(head_scope[:1200]):
            yr_val = int(yr_match.group(1))
            if 1900 <= yr_val <= 2099:
                year = yr_val
                break
    if year is None and meta_creation:
        m_cr = re.search(r"(19\d{2}|20\d{2})", meta_creation)
        if m_cr:
            year = int(m_cr.group(1))

    abstract = _extract_pdf_abstract("\n".join(page_texts[:2]))

    return ExtractedPdfPaper(
        title=title,
        authors=authors,
        year=year,
        publication=publication,
        doi=doi,
        bibcode=bibcode,
        arxiv_id=arxiv_id,
        abstract=abstract,
        page_count=page_count,
        extracted_chars=total_chars,
    )
