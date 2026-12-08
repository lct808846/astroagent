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
        project = repository._project(db, identifier, revision)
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
