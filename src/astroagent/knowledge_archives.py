"""格式3知识库归档：原文选择、严格关系检查和原子身份映射。"""

import base64
import hashlib
import json

from astroagent.errors import ServiceError


def empty_bundle():
    return {
        "mode": "metadata",
        "sources_complete": True,
        "documents": [],
        "versions": [],
        "sources": [],
        "units": [],
        "evidence": [],
        "operations": [],
    }


def read_knowledge(db, project_id, mode, confirmed):
    value = empty_bundle()
    value["mode"] = mode
    value["documents"] = [
        json.loads(r[0])
        for r in db.execute(
            "SELECT record FROM knowledge_documents WHERE project_id=? ORDER BY id", (project_id,)
        )
    ]
    value["evidence"] = [
        json.loads(r[0])
        for r in db.execute(
            "SELECT record FROM knowledge_evidence WHERE project_id=? ORDER BY id", (project_id,)
        )
    ]
    value["operations"] = [
        json.loads(r[0])
        for r in db.execute(
            "SELECT record FROM knowledge_operations WHERE project_id=? ORDER BY id", (project_id,)
        )
    ]
    if mode == "full" and not confirmed:
        raise ServiceError(
            422,
            "knowledge_archive_confirmation_required",
            "含文献原文的导出会复制所有文献原文件，请先明确确认。",
        )
    # Reject before building base64 envelopes that cannot fit the fixed 64 MiB member.
    size = db.execute(
        "SELECT coalesce(sum(length(record)+coalesce(length(content),0)*4/3),0) "
        "FROM knowledge_versions WHERE project_id=?",
        (project_id,),
    ).fetchone()[0]
    if mode == "full" and size > 64 * 1024**2:
        raise ServiceError(
            413, "project_archive_too_large", "含原文知识库超过归档单成员上限，未丢弃原文。"
        )
    for row in db.execute(
        "SELECT record,content FROM knowledge_versions WHERE project_id=? ORDER BY id",
        (project_id,),
    ):
        info = json.loads(row[0])
        if mode == "full" and (
            row[1] is None
            or len(row[1]) != info["bytes"]
            or hashlib.sha256(row[1]).hexdigest() != info["sha256"]
        ):
            raise ServiceError(
                409,
                "knowledge_archive_original_missing",
                "存在缺失或损坏原文，无法打包全部文献原文；可明确选择仅元数据。",
            )
        value["versions"].append(
            {
                "info": info,
                "content_base64": base64.b64encode(row[1]).decode("ascii")
                if mode == "full"
                else None,
            }
        )
    for row in db.execute(
        "SELECT s.record FROM knowledge_sources s JOIN knowledge_versions v "
        "ON v.id=s.version_id WHERE v.project_id=? ORDER BY s.version_id,s.position",
        (project_id,),
    ):
        source = json.loads(row[0])
        if mode != "full":
            source["text"] = None
        value["sources"].append(source)
    for row in db.execute(
        "SELECT record FROM knowledge_units WHERE project_id=? ORDER BY id", (project_id,)
    ):
        unit = json.loads(row[0])
        if mode != "full":
            unit["text"] = None
        value["units"].append(unit)
    value["sources_complete"] = mode == "full" or not value["versions"]
    return value
