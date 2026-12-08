"""项目格式4的links.json；严格本地验证及逐层软引用重映射。"""

import json

from astroagent.link_schemas import ProjectLink
from astroagent.project_links import ProjectLinks


def empty_links():
    return {"links": [], "requests": []}


def read_links(db, project_id, mode, repository):
    # This adapter reuses the evidence verifier, not the search engine or parser.
    from types import SimpleNamespace

    from astroagent.knowledge_service import KnowledgeService

    adapter = SimpleNamespace(repository=repository)
    adapter.knowledge = KnowledgeService(adapter)
    resolver = ProjectLinks(adapter)
    values, cache = empty_links(), {}
    for row in db.execute(
        "SELECT record FROM project_links WHERE project_id=? ORDER BY id", (project_id,)
    ):
        link = ProjectLink.model_validate_json(row[0])
        resolved = resolver.resolve(db, link, cache, include_evidence=False)
        link = resolved["link"]
        if (
            not link.target_invalidated
            and not resolved["target"].available
            and resolved["target"].provenance == "unknown"
        ):
            link = link.model_copy(
                update={
                    "state": "target_unavailable",
                    "target_invalidated": True,
                    "invalidation_reason": "target_missing_or_changed_at_export",
                }
            )
        evidence = db.execute(
            "SELECT record FROM knowledge_evidence WHERE project_id=? AND id=?",
            (project_id, link.evidence_id),
        ).fetchone()
        if not link.evidence_invalidated and (
            evidence is None or json.loads(evidence[0])["validity"] == "deleted"
        ):
            link = link.model_copy(
                update={
                    "evidence_invalidated": True,
                    "state": "target_unavailable"
                    if link.target_invalidated
                    else "evidence_unavailable",
                    "invalidation_reason": "evidence_deleted_or_missing",
                }
            )
        elif mode == "metadata" and not link.target_invalidated:
            link = link.model_copy(
                update={
                    "state": "target_unavailable"
                    if not resolved["target"].available
                    else "evidence_unavailable"
                }
            )
        values["links"].append(link.model_dump(mode="json"))
    values["requests"] = [
        json.loads(row[0])
        for row in db.execute(
            "SELECT record FROM project_link_requests WHERE project_id=? ORDER BY id", (project_id,)
        )
    ]
    return values
