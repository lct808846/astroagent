"""V2.7 M5 incremental deduplication, versioned research reports, BibTeX, and provenance.json."""

from __future__ import annotations

import difflib
import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from astroagent import __version__


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _normalize_doi(doi: str | None) -> str:
    raw = (doi or "").strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if raw.startswith(prefix):
            raw = raw[len(prefix) :]
    return raw.strip()


def _normalize_arxiv(val: str | None) -> str:
    raw = (val or "").strip().lower()
    if raw.startswith("arxiv:"):
        raw = raw[6:]
    return raw.strip()


def dedupe_literature_entries(
    candidates: list[dict[str, Any]],
    seen_keys: set[str],
) -> tuple[list[dict[str, Any]], set[str]]:
    """Incrementally deduplicate literature by bibcode, DOI, or arXiv ID+version."""
    fresh: list[dict[str, Any]] = []
    updated_seen = set(seen_keys)
    for paper in candidates:
        keys: list[str] = []
        bib = str(paper.get("bibcode") or "").strip()
        if bib:
            keys.append(f"bib:{bib}")
        doi = _normalize_doi(paper.get("doi"))
        if doi:
            keys.append(f"doi:{doi}")
        arxiv = _normalize_arxiv(paper.get("arxiv_id") or paper.get("arxiv"))
        if arxiv:
            keys.append(f"arxiv:{arxiv}")
        if not keys:
            title_hash = hashlib.sha256(
                str(paper.get("title") or "").strip().lower().encode("utf-8")
            ).hexdigest()[:16]
            keys.append(f"title:{title_hash}")
        if any(k in updated_seen for k in keys):
            continue
        updated_seen.update(keys)
        fresh.append(paper)
    return fresh, updated_seen


def dedupe_catalog_entries(
    candidates: list[dict[str, Any]],
    seen_keys: set[str],
) -> tuple[list[dict[str, Any]], set[str]]:
    """Incrementally deduplicate catalog/table updates by catalog_id + release/version + sha256."""
    fresh: list[dict[str, Any]] = []
    updated_seen = set(seen_keys)
    for item in candidates:
        cid = str(item.get("id") or item.get("name") or "").strip()
        ver = str(item.get("version") or item.get("release") or "1").strip()
        sha = str(item.get("sha256") or "").strip()
        key = f"cat:{cid}:{ver}:{sha[:16]}"
        if key in updated_seen:
            continue
        updated_seen.add(key)
        fresh.append(item)
    return fresh, updated_seen


def _render_bibtex(papers: list[dict[str, Any]]) -> str:
    blocks: list[str] = []
    for p in papers:
        bib = str(p.get("bibcode") or "").strip()
        if not bib:
            continue
        authors = " and ".join(str(a) for a in (p.get("authors") or [])[:12])
        title = str(p.get("title") or "").replace("{", "").replace("}", "")
        year = str(p.get("year") or "")
        doi = str(p.get("doi") or "")
        url = str(p.get("url") or f"https://ui.adsabs.harvard.edu/abs/{bib}/abstract")
        lines = [
            f"@article{{{bib},",
            f"  title = {{{{{title}}}}},",
            f"  author = {{{authors}}},",
            f"  year = {{{year}}},",
        ]
        if doi:
            lines.append(f"  doi = {{{doi}}},")
        lines.append(f"  adsurl = {{{url}}},")
        lines.append("}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + ("\n" if blocks else "")


@dataclass
class DeliveryReportResult:
    report_version: int
    report_path: str
    provenance_path: str
    bibtex_path: str
    diff_from_version: int
    diff_text: str
    summary: str
    output_sha256: str
    verified_sources: list[str] = field(default_factory=list)
    unavailable_sources: list[str] = field(default_factory=list)


def build_and_save_delivery_report(
    workspace_service,
    *,
    project_id: str,
    schedule_id: str,
    schedule_name: str,
    output_template: str,
    report_version: int,
    coverage_start: str,
    coverage_end: str,
    constraints: list[str],
    new_papers: list[dict[str, Any]],
    new_catalogs: list[dict[str, Any]],
    verified_sources: list[str],
    unavailable_sources: list[str],
    previous_report_text: str = "",
    run_id: str | None = None,
    query_spec: dict[str, Any] | None = None,
) -> DeliveryReportResult:
    "Render versioned Markdown report + provenance.json + references.bib into project workspace."
    now = _now_iso()
    title_map = {
        "literature_digest": "文献追踪报告",
        "catalog_monitor": "星表与数据监测报告",
        "research_report": "周期科研进展报告",
    }
    heading = (
        f"# {schedule_name} — {title_map.get(output_template, '科研报告')}（v{report_version}）"
    )

    lines: list[str] = [
        heading,
        "",
        f"- **生成时间（UTC）**：`{now}`",
        f"- **覆盖窗口**：`{coverage_start or '首次运行'}` → `{coverage_end}`",
        f"- **已核验数据源**：{', '.join(verified_sources) if verified_sources else '无'}",
    ]
    if unavailable_sources:
        lines.append(f"- **不可用/未完成数据源（未推进游标）**：{', '.join(unavailable_sources)}")
    if constraints:
        lines.append(f"- **继承约束**：{'；'.join(constraints)}")

    lines.extend(["", "## 1. 本期增量摘要", ""])
    if new_papers:
        lines.append(f"本期新增去重文献 **{len(new_papers)}** 篇：")
        lines.append("")
        for idx, p in enumerate(new_papers, 1):
            bib = p.get("bibcode") or "—"
            year = p.get("year") or "—"
            authors = ", ".join((p.get("authors") or [])[:3])
            if len(p.get("authors") or []) > 3:
                authors += " et al."
            url = p.get("url") or (
                f"https://ui.adsabs.harvard.edu/abs/{bib}/abstract" if bib != "—" else ""
            )
            link = f"[{bib}]({url})" if url else bib
            lines.append(f"{idx}. **{p.get('title') or 'Untitled'}** ({year}) — {authors} · {link}")
            if p.get("abstract"):
                lines.append(f"   - 摘要摘录：{str(p['abstract'])[:260]}")
    elif "ads" in unavailable_sources:
        lines.append(
            "> 注意：NASA ADS 数据源本次不可用或未配置令牌，"
            "**不得视为无新文献**，游标保持原位待下次重查。"
        )
    else:
        lines.append("本期已核验文献源中无新增去重条目。")

    if new_catalogs:
        lines.extend(["", "## 2. 数据表与星表更新", ""])
        for item in new_catalogs:
            lines.append(
                f"- `{item.get('name') or item.get('id')}`（版本 `{item.get('version', '1')}`，"
                f"行数 `{item.get('row_count', '—')}`，列数 `{item.get('column_count', '—')}`）"
            )

    lines.extend(
        [
            "",
            "## 3. 溯源与复现声明",
            "",
            (
                "- 完整溯源元数据已写入 `results/provenance.json`"
                f"（与 `results/report_v{report_version}.md` 同步归档）。"
            ),
            "- 所有引文与数据表计数均来自当次真实工具或站内数据库返回，未凭模型记忆补写数值。",
            "",
        ]
    )

    report_md = "\n".join(lines)
    report_sha = hashlib.sha256(report_md.encode("utf-8")).hexdigest()
    versioned_path = f"results/report_v{report_version}.md"
    latest_path = "results/report.md"

    diff_from = max(0, report_version - 1)
    diff_text = "".join(
        difflib.unified_diff(
            previous_report_text.splitlines(keepends=True),
            report_md.splitlines(keepends=True),
            fromfile=f"results/report_v{diff_from}.md",
            tofile=versioned_path,
            n=2,
        )
    )

    bibtex_path = ""
    bibtex_sha = ""
    if new_papers:
        bib_content = _render_bibtex(new_papers)
        if bib_content.strip():
            bibtex_path = "literature/references.bib"
            bibtex_sha = hashlib.sha256(bib_content.encode("utf-8")).hexdigest()
            if workspace_service is not None:
                workspace_service.write_file(
                    "project",
                    project_id,
                    path=bibtex_path,
                    content=bib_content,
                    summary=f"定时任务「{schedule_name}」v{report_version} 新增引文 BibTeX",
                    author_kind="agent",
                    run_id=run_id,
                )

    provenance_obj: dict[str, Any] = {
        "schema_version": "2.7.0",
        "generated_at_utc": now,
        "schedule_id": schedule_id,
        "schedule_name": schedule_name,
        "run_id": run_id,
        "report_version": report_version,
        "coverage_window": {"start_utc": coverage_start, "end_utc": coverage_end},
        "tool_versions": {
            "siderfolio": __version__,
            "report_engine": "agent_reports-v2.7",
        },
        "model_info": {"mode": "deterministic_schedule_report"},
        "query_spec": query_spec or {},
        "source_tables_and_columns": [
            {
                "name": item.get("name"),
                "version": item.get("version"),
                "row_count": item.get("row_count"),
                "column_count": item.get("column_count"),
            }
            for item in new_catalogs
        ],
        "coordinate_frame_epoch": "ICRS / J2000 (unchanged from source)",
        "unit_conversions": [],
        "missing_value_rules": "preserve_null_and_explicitly_report",
        "row_counts": {
            "literature_new": len(new_papers),
            "catalogs_new": len(new_catalogs),
        },
        "script_hashes": {},
        "random_seeds": {},
        "dependencies": {"siderfolio": __version__},
        "container_image_digests": {},
        "physical_assumptions": constraints,
        "verified_sources": verified_sources,
        "unavailable_sources": unavailable_sources,
        "outputs": {
            versioned_path: {"sha256": report_sha, "size_bytes": len(report_md.encode("utf-8"))},
            **({bibtex_path: {"sha256": bibtex_sha}} if bibtex_path else {}),
        },
    }
    provenance_json = (
        json.dumps(provenance_obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    )
    provenance_path = "results/provenance.json"

    if workspace_service is not None:
        workspace_service.write_file(
            "project",
            project_id,
            path=versioned_path,
            content=report_md,
            summary=f"定时报告「{schedule_name}」v{report_version}",
            author_kind="agent",
            run_id=run_id,
        )
        workspace_service.write_file(
            "project",
            project_id,
            path=latest_path,
            content=report_md,
            summary=f"更新最新报告至 v{report_version}",
            author_kind="agent",
            run_id=run_id,
        )
        workspace_service.write_file(
            "project",
            project_id,
            path=provenance_path,
            content=provenance_json,
            summary=f"报告 v{report_version} 溯源清单 provenance.json",
            author_kind="agent",
            run_id=run_id,
        )

    parts = [f"v{report_version}"]
    if new_papers:
        parts.append(f"新增文献 {len(new_papers)} 篇")
    if new_catalogs:
        parts.append(f"新增数据表 {len(new_catalogs)} 项")
    if unavailable_sources:
        parts.append(f"{len(unavailable_sources)} 个来源不可用")
    if len(parts) == 1:
        parts.append("无新增增量")

    return DeliveryReportResult(
        report_version=report_version,
        report_path=versioned_path,
        provenance_path=provenance_path,
        bibtex_path=bibtex_path,
        diff_from_version=diff_from,
        diff_text=diff_text,
        summary=" · ".join(parts),
        output_sha256=report_sha,
        verified_sources=verified_sources,
        unavailable_sources=unavailable_sources,
    )
