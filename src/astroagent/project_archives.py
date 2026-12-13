"""固定四至九成员项目 ZIP（格式1至6）；仅导出，不提供项目 ZIP 恢复。"""

import hashlib
import json
import math
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from astroagent import __version__
from astroagent.conversations import encode, utc_now
from astroagent.errors import ServiceError
from astroagent.project_schemas import ArchiveManifest

MAX_COMPRESSED = 32 * 1024**2
MAX_TOTAL = 128 * 1024**2
MAX_MEMBER = 64 * 1024**2


def strict_json(raw):
    def pairs(items):
        value = {}
        for key, item in items:
            if key in value:
                raise ValueError("Duplicate JSON key")
            value[key] = item
        return value

    def constant(value):
        raise ValueError("Non-finite JSON")

    def walk(value, depth=0):
        if depth > 32 or isinstance(value, float) and not math.isfinite(value):
            raise ValueError("Unsupported JSON")
        if isinstance(value, dict):
            for item in value.values():
                walk(item, depth + 1)
        elif isinstance(value, list):
            for item in value:
                walk(item, depth + 1)

    value = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=constant)
    walk(value)
    return value


def export_archive(
    repository,
    identifier,
    revision,
    format_version=6,
    knowledge_mode="metadata",
    confirmed_include_originals=False,
):
    with repository.repo.connection() as db:
        db.execute("BEGIN")
        from astroagent.projects import normalize_project_record

        project = normalize_project_record(repository._project(db, identifier, revision))
        ids = [
            r[0]
            for r in db.execute(
                "SELECT conversation_id FROM project_conversations "
                "WHERE project_id=? ORDER BY conversation_id",
                (identifier,),
            )
        ]
        conversations = []
        turn_ids = set()
        for cid in ids:
            turns = [
                json.loads(r[0])
                for r in db.execute(
                    "SELECT record FROM turns WHERE conversation_id=? ORDER BY ordinal", (cid,)
                )
            ]
            turn_ids.update(t["turn_id"] for t in turns)
            conversations.append(
                {"conversation": repository.repo._conversation(db, cid), "turns": turns}
            )
        snapshots = [
            json.loads(r[0])
            for r in db.execute(
                "SELECT record FROM snapshots WHERE project_id=? ORDER BY id", (identifier,)
            )
        ]
        reruns = [
            json.loads(r[0])
            for r in db.execute(
                "SELECT record FROM reruns WHERE project_id=? ORDER BY id", (identifier,)
            )
        ]
        from astroagent.workflow_archives import read_workflows

        workflows = read_workflows(db, identifier)
        from astroagent.knowledge_archives import read_knowledge

        knowledge = read_knowledge(
            db,
            identifier,
            knowledge_mode if format_version >= 3 else "metadata",
            confirmed_include_originals,
        )
        from astroagent.link_archives import read_links

        links = read_links(db, identifier, knowledge["mode"], repository.repo)
        from astroagent.rag_archives import read_rag

        rag = read_rag(db, identifier)
        from astroagent.plot_archives import read as read_plotting

        plotting = read_plotting(db, identifier)
        if format_version < 6 and any(plotting.values()):
            raise ServiceError(
                409,
                "plot_archive_requires_v6",
                "项目含绘图数据或历史，请使用格式6归档，避免丢失记录。",
            )
        if format_version < 5 and (rag["answers"] or rag["requests"]):
            raise ServiceError(
                409,
                "project_rag_archive_requires_v5",
                "项目含RAG问答或请求历史，不能丢弃后导出旧格式。",
            )
        if format_version < 4 and (links["links"] or links["requests"]):
            raise ServiceError(
                409,
                "project_links_archive_requires_v4",
                "项目含关联或其操作历史，不能丢弃后导出旧格式。",
            )
        if format_version < 3 and any(
            knowledge[key] for key in ("documents", "versions", "evidence", "operations")
        ):
            raise ServiceError(
                409,
                "knowledge_archive_requires_v3",
                "项目含知识库或历史引用，不能丢弃后导出旧格式。",
            )
        if format_version == 1 and workflows["runs"]:
            raise ServiceError(
                409, "workflow_archive_requires_v2", "项目含科研流程，不能丢弃流程后导出旧格式。"
            )
    # Origin IDs are immutable provenance. Active references outside this bundle are detached.
    for value in [*snapshots, *reruns]:
        if value["conversation_id"] not in ids or value["turn_id"] not in turn_ids:
            value["conversation_id"] = value["turn_id"] = None
    payloads = {
        "project.json": encode({"project": project, "reruns": reruns}).encode(),
        "conversations.json": encode(conversations).encode(),
        "snapshots.json": encode(snapshots).encode(),
    }
    if format_version >= 2:
        payloads["workflows.json"] = encode(workflows).encode()
    if format_version >= 3:
        payloads["knowledge.json"] = encode(knowledge).encode()
    if format_version >= 4:
        payloads["links.json"] = encode(links).encode()
    if format_version >= 5:
        payloads["rag.json"] = encode(rag).encode()
    if format_version >= 6:
        payloads["plotting.json"] = encode(plotting).encode()
    manifest = ArchiveManifest(
        format="astroagent-project",
        version=format_version,
        exported_at=utc_now(),
        application_version=__version__,
        knowledge_mode=knowledge["mode"] if format_version >= 3 else None,
        sources_complete=knowledge["sources_complete"] if format_version >= 3 else None,
        files={
            name: {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
            for name, raw in payloads.items()
        },
    )
    payloads["manifest.json"] = encode(manifest.model_dump(exclude_none=True)).encode()
    if sum(map(len, payloads.values())) > MAX_TOTAL or any(
        len(b) > MAX_MEMBER for b in payloads.values()
    ):
        raise ServiceError(413, "project_archive_too_large", "完整归档超出限制，未截断或交付半包。")
    stream = BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
        for name in sorted(payloads):
            archive.writestr(name, payloads[name])
    result = stream.getvalue()
    if len(result) > MAX_COMPRESSED:
        raise ServiceError(413, "project_archive_too_large", "压缩归档超过32 MiB，未交付半包。")
    return result


def export_manifest_preview(
    repository,
    identifier: str,
    format_version: int = 6,
    knowledge_mode: str = "metadata",
) -> dict:
    """Return exact ZIP member manifest, included counts, and omitted items
    before download (P19)."""
    with repository.repo.connection() as db:
        db.execute("BEGIN")
        repository._project(db, identifier)
        conv_count = int(
            db.execute(
                "SELECT count(*) FROM project_conversations WHERE project_id=?", (identifier,)
            ).fetchone()[0]
        )
        snap_count = int(
            db.execute(
                "SELECT count(*) FROM snapshots WHERE project_id=?", (identifier,)
            ).fetchone()[0]
        )
        rerun_count = int(
            db.execute("SELECT count(*) FROM reruns WHERE project_id=?", (identifier,)).fetchone()[
                0
            ]
        )
        wf_count = int(
            db.execute(
                "SELECT count(*) FROM workflows WHERE project_id=?", (identifier,)
            ).fetchone()[0]
        )
        doc_count = int(
            db.execute(
                "SELECT count(*) FROM knowledge_documents WHERE project_id=?", (identifier,)
            ).fetchone()[0]
        )
        doc_bytes = int(
            db.execute(
                (
                    "SELECT coalesce(sum(length(content)),0) FROM knowledge_versions "
                    "WHERE project_id=?"
                ),
                (identifier,),
            ).fetchone()[0]
        )
        link_count = int(
            db.execute(
                "SELECT count(*) FROM project_links WHERE project_id=?", (identifier,)
            ).fetchone()[0]
        )
        rag_count = 0
        table_count = 0
        plot_count = 0
        compute_count = 0
        memory_count = 0
        if getattr(db, "dialect", None) == "postgresql":
            rag_count = int(
                db.execute(
                    "SELECT count(*) FROM rag_answers WHERE project_id=?", (identifier,)
                ).fetchone()[0]
            )
            from astroagent.plot_store import ready as plot_ready
            from astroagent.table_store import ready as table_ready

            if table_ready(db):
                table_count = int(
                    db.execute(
                        "SELECT count(*) FROM analysis_datasets WHERE project_id=?", (identifier,)
                    ).fetchone()[0]
                )
            if plot_ready(db):
                plot_count = int(
                    db.execute(
                        "SELECT count(*) FROM plot_datasets WHERE project_id=?", (identifier,)
                    ).fetchone()[0]
                ) + int(
                    db.execute(
                        "SELECT count(*) FROM plot_operations WHERE project_id=?", (identifier,)
                    ).fetchone()[0]
                )
            if db.execute("SELECT to_regclass('public.compute_tasks')").fetchone()[0]:
                ns = getattr(repository.repo, "namespace", None)
                if ns:
                    compute_count = int(
                        db.execute(
                            (
                                "SELECT count(*) FROM public.compute_tasks WHERE namespace=? "
                                "AND project_id=?"
                            ),
                            (ns, identifier),
                        ).fetchone()[0]
                    )
            if db.execute("SELECT to_regclass('memories')").fetchone()[0]:
                memory_count = int(
                    db.execute(
                        "SELECT count(*) FROM memories WHERE scope='project' AND project_id=?",
                        (identifier,),
                    ).fetchone()[0]
                )
    eff_mode = knowledge_mode if format_version >= 3 else "metadata"
    included = [
        {"filename": "manifest.json", "label": "导出清单与 SHA-256 校验", "item_count": 1},
        {
            "filename": "project.json",
            "label": "项目元数据与重跑记录",
            "item_count": 1 + rerun_count,
        },
        {
            "filename": "conversations.json",
            "label": "项目内会话与轮次记录",
            "item_count": conv_count,
        },
        {"filename": "snapshots.json", "label": "命名快照完整响应", "item_count": snap_count},
    ]
    if format_version >= 2:
        included.append(
            {"filename": "workflows.json", "label": "历史流程记录", "item_count": wf_count}
        )
    if format_version >= 3:
        included.append(
            {
                "filename": "knowledge.json",
                "label": "项目文献原文与索引元数据"
                if eff_mode == "full"
                else "项目文献元数据（不含 PDF/MD 原文）",
                "item_count": doc_count,
            }
        )
    if format_version >= 4:
        included.append(
            {"filename": "links.json", "label": "历史显式关联记录", "item_count": link_count}
        )
    if format_version >= 5:
        included.append(
            {"filename": "rag.json", "label": "历史文献问答记录", "item_count": rag_count}
        )
    if format_version >= 6:
        included.append(
            {"filename": "plotting.json", "label": "绘图数据集与运行记录", "item_count": plot_count}
        )
    omitted = [
        {
            "kind": "analysis_datasets",
            "label": "分析数据表（CSV / ECSV / FITS）",
            "count": table_count,
            "export_hint": "请在分析表工作区单独导出",
        },
        {
            "kind": "compute_tasks",
            "label": "N 体模拟任务与轨道完整结果",
            "count": compute_count,
            "export_hint": "请在模拟结果面板单独下载实验 ZIP",
        },
        {
            "kind": "memories",
            "label": "项目长期记忆与待确认建议",
            "count": memory_count,
            "export_hint": "可在「设置 → 长期记忆」中查看与管理",
        },
    ]
    if eff_mode != "full" and doc_count > 0:
        omitted.insert(
            0,
            {
                "kind": "knowledge_originals",
                "label": "文献 PDF / Markdown 原始文件",
                "count": doc_count,
                "export_hint": "如需一并打包，请切换文献原文选项并单独确认",
            },
        )
    return {
        "project_id": identifier,
        "format_version": format_version,
        "knowledge_mode": eff_mode,
        "can_restore": False,
        "included_files": included,
        "omitted_items": omitted,
        "requires_originals_confirmation": format_version >= 3 and eff_mode == "full",
        "document_bytes": doc_bytes,
    }
