"""Read result metadata for project chats without returning full catalogs or attachments."""

import json

from astroagent.project_schemas import ProjectChatResults, ProjectResultItem


def turn_items(turn):
    turn_id = turn["turn_id"]
    response = turn.get("response") or {}
    for kind, field, label in (
        ("simbad", "results", "object_name"),
        ("gaia", "gaia_results", "table"),
        ("vizier", "vizier_results", "catalog_id"),
        ("ads", "literature_results", "query"),
        ("compute", "nbody_proposals", "name"),
        ("plot", "plot_proposals", "title"),
        ("tables", "table_analysis_proposals", "title"),
    ):
        for index, value in enumerate(response.get(field) or []):
            yield ProjectResultItem(
                kind=kind,
                turn_id=turn_id,
                index=index,
                title=value.get(label) or turn["message"],
                count=value.get("returned_count"),
                status=value.get("status") or "",
                resource_id=value.get("dataset_id") or "",
                project_id=value.get("project_id") or "",
            )
    for file in turn.get("attachments") or []:
        yield ProjectResultItem(
            kind="files", turn_id=turn_id, title=file["filename"], resource_id=file["sha256"]
        )


def project_chat_results(service, project_id):
    repository = service.projects.repository
    with repository.repo.connection() as db:
        repository._project(db, project_id)
        default_id = repository._default_id(db)
        rows = db.execute(
            """SELECT c.id, c.title, t.record FROM conversations c
               LEFT JOIN project_conversations m ON m.conversation_id=c.id
               LEFT JOIN turns t ON t.conversation_id=c.id
               WHERE m.project_id=? OR (m.project_id IS NULL AND ?=?)
               ORDER BY c.updated_at DESC, c.id, t.ordinal DESC""",
            (project_id, project_id, default_id),
        )
        chats = {}
        for row in rows:
            cid, title, record = row[0], row[1], row[2]
            if cid not in chats:
                chats[cid] = ProjectChatResults(conversation_id=cid, title=title)
            if record:
                chats[cid].items.extend(turn_items(json.loads(record)))

    for dataset in service.tables.store.list_datasets(project_id):
        origin = dataset.lineage.origin
        chat = chats.get(origin.get("conversation_id"))
        if chat and origin.get("turn_id"):
            chat.items.append(
                ProjectResultItem(
                    kind="tables",
                    turn_id=origin["turn_id"],
                    title=dataset.name,
                    status="dataset",
                    resource_id=dataset.id,
                    count=dataset.row_count,
                )
            )
    for artifact in service.artifacts.conversation_exports(chats):
        chat = chats[artifact.conversation_id]
        chat.items.append(
            ProjectResultItem(
                kind="export",
                turn_id=artifact.turn_id,
                title="ZIP",
                resource_id=artifact.artifact_id,
            )
        )
        for figure in artifact.figures:
            chat.items.append(
                ProjectResultItem(
                    kind="export",
                    turn_id=artifact.turn_id,
                    title=figure["kind"],
                    resource_id=f"{artifact.artifact_id}/figures/{figure['figure_id']}",
                )
            )
    return list(chats.values())
