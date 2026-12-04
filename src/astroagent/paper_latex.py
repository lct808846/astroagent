"""Bounded parsing helpers for manuscript checks and handoff edits."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

_COMMAND = re.compile(r"\\([A-Za-z]+)\*?|\\[^\n]")
_COMMENT = re.compile(r"(?<!\\)(?:\\\\)*(%)[^\n]*")
_BIB_HEAD = re.compile(r"@\s*([A-Za-z]+)\s*([({])")
_BIB_KEY = re.compile(r"\s*([^,\s{}()]+)\s*,")
_OPAQUE_ENV = re.compile(
    r"\\begin\s*\{(verbatim\*?|Verbatim|lstlisting|minted)\}.*?\\end\s*\{\1\}",
    re.DOTALL,
)


@dataclass(frozen=True)
class LatexCommand:
    name: str
    argument: str
    start: int
    end: int


def _mask(value: str) -> str:
    return re.sub(r"[^\n]", " ", value)


def mask_latex_comments(text: str) -> str:
    """Keep offsets and line breaks while hiding comments and verbatim examples."""
    text = _OPAQUE_ENV.sub(lambda match: _mask(match[0]), text)
    text = re.sub(r"\\verb\*?([^a-zA-Z\s]).*?\1", lambda match: _mask(match[0]), text)
    return _COMMENT.sub(
        lambda match: (
            match[0][: match.start(1) - match.start()]
            + _mask(match[0][match.start(1) - match.start() :])
        ),
        text,
    )


def _group_ends(text: str) -> dict[int, int]:
    ends: dict[int, int] = {}
    braces: list[int] = []
    brackets: list[list[int]] = [[]]
    pos = 0
    while pos < len(text):
        char = text[pos]
        if char == "\\":
            pos += 2
            continue
        if char == "{":
            braces.append(pos)
            brackets.append([])
        elif char == "}" and braces:
            ends[braces.pop()] = pos + 1
            brackets.pop()
        elif char == "[":
            brackets[-1].append(pos)
        elif char == "]" and brackets[-1]:
            ends[brackets[-1].pop()] = pos + 1
        pos += 1
    return ends


def latex_commands(text: str) -> Iterator[LatexCommand]:
    """Find commands with one balanced required argument, preserving source offsets."""
    ends = _group_ends(text)
    for match in _COMMAND.finditer(text):
        name = match[1]
        if name is None:
            continue
        pos = match.end()
        while pos < len(text) and text[pos].isspace():
            pos += 1
        while pos < len(text) and text[pos] == "[":
            end = ends.get(pos)
            if end is None:
                break
            pos = end
            while pos < len(text) and text[pos].isspace():
                pos += 1
        if pos < len(text) and text[pos] == "{":
            end = ends.get(pos)
            if end is not None:
                yield LatexCommand(name, text[pos + 1 : end - 1], match.start(), end)


def bibtex_entries(raw: str, *, strict: bool = False) -> list[tuple[str, str]]:
    """Parse both forms of BibTeX entry while respecting nested braces and quoted values."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    entries = []
    pos = 0
    while match := _BIB_HEAD.search(text, pos):
        # A commented-out example is outside the BibTeX entry stream.
        line_start = text.rfind("\n", 0, match.start()) + 1
        if text[line_start : match.start()].lstrip().startswith("%"):
            pos = match.end()
            continue
        closing = "}" if match[2] == "{" else ")"
        brace_depth = 0
        quoted = False
        end = match.end()
        while end < len(text):
            char = text[end]
            if char == "\\":
                end += 2
                continue
            if char == '"' and brace_depth == 0:
                quoted = not quoted
            elif char == "{":
                brace_depth += 1
            elif char == "}" and brace_depth:
                brace_depth -= 1
            elif char == closing and brace_depth == 0 and not quoted:
                break
            end += 1
        if end >= len(text):
            if strict:
                raise ValueError("Unclosed BibTeX entry")
            break
        if match[1].lower() not in {"comment", "preamble", "string"}:
            key = _BIB_KEY.match(text, match.end(), end)
            if key:
                entries.append((key[1], text[match.start() : end + 1]))
            elif strict:
                raise ValueError("Missing BibTeX citation key")
        pos = end + 1
    return entries


def manuscript_prose(
    text: str,
    commands: list[LatexCommand],
    *,
    structural_names: set[str],
) -> str:
    begin = next(
        (cmd.end for cmd in commands if cmd.name == "begin" and cmd.argument == "document"), 0
    )
    end = next(
        (cmd.start for cmd in commands if cmd.name == "end" and cmd.argument == "document"),
        len(text),
    )
    chunks = []
    pos = begin
    for cmd in commands:
        if cmd.start < pos or cmd.start >= end:
            continue
        if cmd.name in structural_names or cmd.name.startswith("cite"):
            chunks.append(text[pos : cmd.start])
            chunks.append(" ")
            pos = cmd.end
    chunks.append(text[pos:end])
    return _COMMAND.sub(" ", "".join(chunks))
