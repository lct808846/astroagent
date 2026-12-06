"""Pure-Python bounded SyncTeX v1 parser for bidirectional LaTeX <-> PDF navigation.

No TeX binaries or subprocesses are invoked in the backend container.
Security guarantees:
- Rejects compressed synctex.gz > 15 MiB or missing gzip magic header.
- Streaming gunzip capped at 80 MiB uncompressed (anti-gzip-bomb).
- Maps Input:<tag>:<path> strictly against known version_files; strips all system TeX paths.
"""

from __future__ import annotations

import gzip
import io
import math
import posixpath
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Literal

from pypdf import PdfReader

from astroagent.errors import ServiceError
from astroagent.paper_schemas import (
    PaperSynctexBox,
    PaperSynctexForwardResponse,
    PaperSynctexInverseResponse,
)

MAX_SYNCTEX_COMPRESSED_BYTES = 15 * 1024 * 1024
MAX_SYNCTEX_UNCOMPRESSED_BYTES = 80 * 1024 * 1024
SYNCTEX_CACHE_MAX = 16
DEFAULT_PAGE_WIDTH_PT = 595.28
DEFAULT_PAGE_HEIGHT_PT = 841.89


@dataclass(slots=True)
class SynctexNode:
    page: int
    file_path: str
    line: int
    column: int
    x_pt: float
    y_pt: float
    width_pt: float
    height_pt: float
    kind: str  # 'h', '(', 'v', '[', 'x', 'k', 'g', '$'


class SynctexIndex:
    """In-memory indexed SyncTeX mapping for a single compiled PDF."""

    def __init__(
        self,
        *,
        nodes: list[SynctexNode],
        page_sizes: dict[int, tuple[float, float]],
    ):
        self.nodes = nodes
        self.page_sizes = page_sizes
        self.by_file_line: dict[tuple[str, int], list[SynctexNode]] = {}
        self.lines_by_file: dict[str, list[int]] = {}
        self.by_page: dict[int, list[SynctexNode]] = {}

        lines_sets: dict[str, set[int]] = {}
        for node in nodes:
            self.by_file_line.setdefault((node.file_path, node.line), []).append(node)
            lines_sets.setdefault(node.file_path, set()).add(node.line)
            self.by_page.setdefault(node.page, []).append(node)
        for fp, lset in lines_sets.items():
            self.lines_by_file[fp] = sorted(lset)

    def _page_dims(self, page: int) -> tuple[float, float]:
        return self.page_sizes.get(page, (DEFAULT_PAGE_WIDTH_PT, DEFAULT_PAGE_HEIGHT_PT))

    def forward(
        self,
        file_path: str,
        line: int,
        *,
        column: int = 0,
    ) -> PaperSynctexForwardResponse:
        norm_file = _normalize_requested_path(file_path)
        if not norm_file:
            return PaperSynctexForwardResponse(
                found=False,
                file_path=file_path,
                requested_line=line,
                matched_line=None,
                page=None,
                boxes=[],
            )
        exact = self.by_file_line.get((norm_file, line))
        matched_line = line if exact else None
        candidates = exact
        if not candidates:
            available = self.lines_by_file.get(norm_file)
            if not available:
                return PaperSynctexForwardResponse(
                    found=False,
                    file_path=norm_file,
                    requested_line=line,
                    matched_line=None,
                    page=None,
                    boxes=[],
                )
            nearest_line = min(available, key=lambda ln: (abs(ln - line), ln))
            if abs(nearest_line - line) > 25:
                return PaperSynctexForwardResponse(
                    found=False,
                    file_path=norm_file,
                    requested_line=line,
                    matched_line=None,
                    page=None,
                    boxes=[],
                )
            matched_line = nearest_line
            candidates = self.by_file_line.get((norm_file, nearest_line), [])

        if not candidates:
            return PaperSynctexForwardResponse(
                found=False,
                file_path=norm_file,
                requested_line=line,
                matched_line=matched_line,
                page=None,
                boxes=[],
            )

        # Prefer leaf horizontal boxes over giant outer vboxes when available
        leaf = [n for n in candidates if n.kind in {"h", "(", "x", "k", "$", "g"}]
        chosen = leaf or candidates
        # Pick the primary page (most matched nodes, tie-break smallest page)
        page_counts: dict[int, int] = {}
        for n in chosen:
            page_counts[n.page] = page_counts.get(n.page, 0) + 1
        primary_page = min(page_counts, key=lambda p: (-page_counts[p], p))
        page_nodes = [n for n in chosen if n.page == primary_page]
        pw, ph = self._page_dims(primary_page)
        boxes = _merge_nodes_to_boxes(page_nodes, page=primary_page, page_w=pw, page_h=ph)
        return PaperSynctexForwardResponse(
            found=bool(boxes),
            file_path=norm_file,
            requested_line=line,
            matched_line=matched_line,
            page=primary_page if boxes else None,
            boxes=boxes,
        )

    def inverse(self, page: int, x_pt: float, y_pt: float) -> PaperSynctexInverseResponse:
        page_nodes = self.by_page.get(page)
        if not page_nodes:
            return PaperSynctexInverseResponse(
                found=False,
                page=page,
                x_pt=x_pt,
                y_pt=y_pt,
                file_path=None,
                line=None,
                column=None,
                match_precision=None,
            )

        # Prefer fine-grained nodes (h, (, x, k, $, g) over coarse outer vboxes
        fine = [n for n in page_nodes if n.kind in {"h", "(", "x", "k", "$", "g"}]
        pool = fine or page_nodes

        # 1) Check containment (with 3pt click forgiveness), picking smallest area box
        containing: list[tuple[float, float, SynctexNode]] = []
        tol = 3.0
        for n in pool:
            bw = max(n.width_pt, 12.0)
            bh = max(n.height_pt, 9.0)
            if (n.x_pt - tol) <= x_pt <= (n.x_pt + bw + tol) and (n.y_pt - tol) <= y_pt <= (
                n.y_pt + bh + tol
            ):
                area = bw * bh
                cx = n.x_pt + bw / 2.0
                cy = n.y_pt + bh / 2.0
                dist = math.hypot(x_pt - cx, y_pt - cy)
                containing.append((area, dist, n))

        precision: Literal["exact", "nearest"]
        if containing:
            containing.sort(key=lambda item: (item[0], item[1]))
            winner = containing[0][2]
            precision = "exact"
        else:
            best_dist = float("inf")
            winner = pool[0]
            for n in pool:
                bw = max(n.width_pt, 12.0)
                bh = max(n.height_pt, 9.0)
                dx = max(n.x_pt - x_pt, 0.0, x_pt - (n.x_pt + bw))
                dy = max(n.y_pt - y_pt, 0.0, y_pt - (n.y_pt + bh))
                # Weight vertical line distance slightly heavier than horizontal
                dist = math.hypot(dx, dy * 1.4)
                if dist < best_dist:
                    best_dist = dist
                    winner = n
            precision = "nearest"

        return PaperSynctexInverseResponse(
            found=True,
            page=page,
            x_pt=x_pt,
            y_pt=y_pt,
            file_path=winner.file_path,
            line=winner.line,
            column=winner.column,
            match_precision=precision,
        )


def _normalize_requested_path(raw: str) -> str | None:
    cleaned = (raw or "").replace("\\", "/").strip().lstrip("/")
    if not cleaned or "\x00" in cleaned:
        return None
    norm = posixpath.normpath(cleaned)
    if norm.startswith("..") or norm.startswith("/") or norm == ".":
        return None
    return norm


def _resolve_input_to_project_file(raw_path: str, known_files: set[str]) -> str | None:
    """Strictly map SyncTeX Input path to a frozen project file; reject system TeX paths."""
    if not raw_path or "\x00" in raw_path:
        return None
    p = raw_path.replace("\\", "/").strip()
    # Explicitly drop TeX Live / system directories
    if p.startswith(("/usr/", "/etc/", "/var/", "/lib/", "/opt/", "/System/")):
        return None
    # Strip compile scratch prefix like /tmp/latex-job-xxxx/work/
    if "/work/" in p:
        p = p.split("/work/", 1)[1]
    p = p.lstrip("/")
    # Collapse any /./ segments
    norm = posixpath.normpath(p)
    if norm.startswith("..") or norm == ".":
        return None
    if norm in known_files:
        return norm
    # Also match case-exact suffix if main_file lives inside a subdirectory
    for known in known_files:
        if norm == known or norm.endswith("/" + known):
            return known
    return None


def safe_decompress_synctex(raw_gz: bytes) -> bytes:
    """Validate gzip header and decompress with strict 80 MiB streaming ceiling."""
    if not raw_gz or len(raw_gz) > MAX_SYNCTEX_COMPRESSED_BYTES:
        raise ServiceError(413, "synctex_too_large", "SyncTeX 索引文件超过安全体积上限。")
    if len(raw_gz) < 2 or raw_gz[:2] != b"\x1f\x8b":
        raise ServiceError(422, "synctex_invalid_gzip", "SyncTeX 索引不是有效的 gzip 格式。")
    out = bytearray()
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(raw_gz), mode="rb") as gz:
            while True:
                chunk = gz.read(65536)
                if not chunk:
                    break
                if len(out) + len(chunk) > MAX_SYNCTEX_UNCOMPRESSED_BYTES:
                    raise ServiceError(
                        413,
                        "synctex_uncompressed_too_large",
                        "SyncTeX 索引解压体积超过 80 MiB 上限，已拒绝解析。",
                    )
                out.extend(chunk)
    except ServiceError:
        raise
    except Exception as exc:
        raise ServiceError(422, "synctex_corrupt", "SyncTeX 索引解压失败或已损坏。") from exc
    return bytes(out)


def _extract_pdf_page_sizes(pdf_bytes: bytes | None) -> dict[int, tuple[float, float]]:
    if not pdf_bytes:
        return {}
    sizes: dict[int, tuple[float, float]] = {}
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        for idx, page in enumerate(reader.pages, start=1):
            box = page.mediabox
            w = float(box.width)
            h = float(box.height)
            if w > 0 and h > 0:
                sizes[idx] = (w, h)
    except Exception:
        return {}
    return sizes


def _parse_int_or_prev(token: str, prev: int) -> int:
    if token == "=":
        return prev
    return int(token)


def parse_synctex(
    raw_gz: bytes,
    *,
    known_files: set[str],
    pdf_bytes: bytes | None = None,
) -> SynctexIndex:
    """Parse SyncTeX v1 compressed bytes into a queryable SynctexIndex."""
    raw_text = safe_decompress_synctex(raw_gz).decode("utf-8", errors="replace")
    page_sizes = _extract_pdf_page_sizes(pdf_bytes)

    unit = 1
    magnification = 1000
    x_offset = 0
    y_offset = 0
    input_map: dict[int, str] = {}
    nodes: list[SynctexNode] = []

    in_content = False
    current_page = 0
    prev_h = 0
    prev_v = 0
    factor = (1 * 1000) / (1000.0 * 65536.0) * (72.0 / 72.27)

    for line in raw_text.splitlines():
        if not line:
            continue
        if not in_content:
            if line.startswith("Input:"):
                rest = line[6:]
                colon = rest.find(":")
                if colon != -1:
                    tag_str = rest[:colon].strip()
                    path_str = rest[colon + 1 :].strip()
                    if tag_str.isdigit():
                        mapped = _resolve_input_to_project_file(path_str, known_files)
                        if mapped is not None:
                            input_map[int(tag_str)] = mapped
            elif line.startswith("Unit:"):
                try:
                    unit = max(1, int(line[5:].strip()))
                except ValueError:
                    pass
            elif line.startswith("Magnification:"):
                try:
                    magnification = max(1, int(line[14:].strip()))
                except ValueError:
                    pass
            elif line.startswith("X Offset:"):
                try:
                    x_offset = int(line[9:].strip())
                except ValueError:
                    pass
            elif line.startswith("Y Offset:"):
                try:
                    y_offset = int(line[9:].strip())
                except ValueError:
                    pass
            elif line == "Content:":
                factor = (unit * magnification) / (1000.0 * 65536.0) * (72.0 / 72.27)
                in_content = True
            continue

        if line.startswith("Postamble:"):
            break
        first = line[0]
        if first == "{":
            try:
                current_page = int(line[1:].strip())
                prev_h = 0
                prev_v = 0
            except ValueError:
                pass
            continue
        if first == "}":
            current_page = 0
            continue
        if current_page <= 0 or first not in {"(", "[", "h", "v", "x", "k", "g", "$"}:
            continue

        # Syntax: <kind><tag>,<line>[,<col>]:<h>,<v>[:<W>[,<H>,<D>]]
        parts = line[1:].split(":")
        if len(parts) < 2:
            continue
        loc_parts = parts[0].split(",")
        if len(loc_parts) < 2:
            continue
        try:
            tag = int(loc_parts[0])
            src_line = int(loc_parts[1])
            src_col = int(loc_parts[2]) if len(loc_parts) >= 3 and loc_parts[2] else 0
        except ValueError:
            continue
        mapped_file = input_map.get(tag)
        if mapped_file is None or src_line <= 0:
            continue

        coord_parts = parts[1].split(",")
        if len(coord_parts) < 2:
            continue
        try:
            h_sp = _parse_int_or_prev(coord_parts[0], prev_h)
            v_sp = _parse_int_or_prev(coord_parts[1], prev_v)
            prev_h, prev_v = h_sp, v_sp
        except ValueError:
            continue

        w_sp = 0
        h_above_sp = 0
        depth_sp = 0
        if len(parts) >= 3 and parts[2]:
            dim_parts = parts[2].split(",")
            try:
                w_sp = abs(int(dim_parts[0])) if len(dim_parts) >= 1 and dim_parts[0] else 0
                h_above_sp = abs(int(dim_parts[1])) if len(dim_parts) >= 2 and dim_parts[1] else 0
                depth_sp = abs(int(dim_parts[2])) if len(dim_parts) >= 3 and dim_parts[2] else 0
            except ValueError:
                pass

        x_pt = (h_sp + x_offset) * factor
        v_pt = (v_sp + y_offset) * factor
        w_pt = w_sp * factor
        h_above_pt = h_above_sp * factor
        d_pt = depth_sp * factor

        if first in {"(", "[", "h", "v"} and (h_above_pt > 0 or d_pt > 0):
            y_top_pt = max(0.0, v_pt - h_above_pt)
            box_h_pt = max(4.0, h_above_pt + d_pt)
        else:
            # Point node (x, k, g, $): v_pt is text baseline -> highlight ~10pt above, 2pt below
            y_top_pt = max(0.0, v_pt - 9.0)
            box_h_pt = 11.0
        box_w_pt = max(0.0, w_pt)

        # Skip pathological full-page wrapper boxes (> 85% page height) so jumps stay crisp
        pw, ph = page_sizes.get(current_page, (DEFAULT_PAGE_WIDTH_PT, DEFAULT_PAGE_HEIGHT_PT))
        if first in {"[", "v"} and box_h_pt > ph * 0.75:
            continue

        nodes.append(
            SynctexNode(
                page=current_page,
                file_path=mapped_file,
                line=src_line,
                column=max(0, src_col),
                x_pt=max(0.0, x_pt),
                y_pt=y_top_pt,
                width_pt=min(box_w_pt, pw),
                height_pt=min(box_h_pt, ph),
                kind=first,
            )
        )

    return SynctexIndex(nodes=nodes, page_sizes=page_sizes)


def _merge_nodes_to_boxes(
    nodes: list[SynctexNode],
    *,
    page: int,
    page_w: float,
    page_h: float,
) -> list[PaperSynctexBox]:
    """Merge horizontal/nearby SyncTeX nodes on the same line into clean PDF highlight boxes."""
    if not nodes:
        return []
    rects: list[list[float]] = []
    for n in nodes:
        x0 = max(0.0, n.x_pt)
        y0 = max(0.0, n.y_pt)
        w = max(n.width_pt, 18.0)
        h = max(n.height_pt, 11.0)
        x1 = min(page_w, x0 + w)
        y1 = min(page_h, y0 + h)
        rects.append([x0, y0, x1, y1])

    # Sort top-to-bottom, left-to-right and merge same-line boxes in the same column
    rects.sort(key=lambda r: (round(r[1] / 6.0), r[0]))
    merged: list[list[float]] = []
    for r in rects:
        if not merged:
            merged.append(r)
            continue
        prev = merged[-1]
        same_line = abs(prev[1] - r[1]) <= 8.0 and abs(prev[3] - r[3]) <= 10.0
        # Do not bridge across a two-column gutter (> 24pt horizontal gap)
        horiz_close = r[0] <= prev[2] + 24.0 and prev[0] <= r[2] + 24.0
        if same_line and horiz_close:
            prev[0] = min(prev[0], r[0])
            prev[1] = min(prev[1], r[1])
            prev[2] = max(prev[2], r[2])
            prev[3] = max(prev[3], r[3])
        else:
            merged.append(r)

    boxes: list[PaperSynctexBox] = []
    for x0, y0, x1, y1 in merged[:12]:
        bw = max(10.0, x1 - x0)
        bh = max(10.0, y1 - y0)
        boxes.append(
            PaperSynctexBox(
                page=page,
                x_pt=round(x0, 2),
                y_pt=round(y0, 2),
                width_pt=round(bw, 2),
                height_pt=round(bh, 2),
                x_ratio=round(max(0.0, min(1.0, x0 / page_w)), 5),
                y_ratio=round(max(0.0, min(1.0, y0 / page_h)), 5),
                w_ratio=round(max(0.005, min(1.0, bw / page_w)), 5),
                h_ratio=round(max(0.005, min(1.0, bh / page_h)), 5),
            )
        )
    return boxes


# Process-wide bounded LRU cache (max 16 jobs)
_CACHE_LOCK = threading.Lock()
_INDEX_CACHE: OrderedDict[tuple[str, str], SynctexIndex] = OrderedDict()


def get_or_parse_synctex_index(
    compile_job_id: str,
    synctex_sha256: str,
    raw_gz: bytes,
    *,
    known_files: set[str],
    pdf_bytes: bytes | None = None,
) -> SynctexIndex:
    key = (compile_job_id, synctex_sha256)
    with _CACHE_LOCK:
        cached = _INDEX_CACHE.get(key)
        if cached is not None:
            _INDEX_CACHE.move_to_end(key)
            return cached
    index = parse_synctex(raw_gz, known_files=known_files, pdf_bytes=pdf_bytes)
    with _CACHE_LOCK:
        _INDEX_CACHE[key] = index
        _INDEX_CACHE.move_to_end(key)
        while len(_INDEX_CACHE) > SYNCTEX_CACHE_MAX:
            _INDEX_CACHE.popitem(last=False)
    return index
