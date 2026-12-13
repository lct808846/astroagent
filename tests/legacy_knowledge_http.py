"""Test-only API adapters for legacy document and search storage tests."""

from uuid import UUID

from fastapi import APIRouter, Query, Request, Response

from astroagent.api.knowledge import DOCUMENT_RESPONSES, UPLOAD_SCHEMA, Knowledge, read_upload
from astroagent.errors import ServiceError
from astroagent.knowledge_schemas import (
    DocumentAction,
    DocumentResult,
    EvidenceRecord,
    EvidenceView,
    KnowledgeQuery,
    KnowledgeResult,
    TextPreview,
    TextSource,
)
from astroagent.knowledge_text import checksum

router = APIRouter(prefix="/api/v1/projects/{project_id}")


@router.post(
    "/documents/{document_id}/versions",
    response_model=DocumentResult,
    openapi_extra=UPLOAD_SCHEMA,
    responses=DOCUMENT_RESPONSES,
)
async def upload_version(
    project_id: UUID, document_id: UUID, request: Request, response: Response, service: Knowledge
):
    filename, content, options = await read_upload(request)
    from starlette.concurrency import run_in_threadpool

    value, response.status_code = await run_in_threadpool(
        service.submit,
        str(project_id),
        options,
        filename=filename,
        content=content,
        document_id=str(document_id),
    )
    return value


@router.post(
    "/documents/{document_id}/reindex",
    response_model=DocumentResult,
    responses=DOCUMENT_RESPONSES,
)
def reindex(
    project_id: UUID,
    document_id: UUID,
    request: DocumentAction,
    response: Response,
    service: Knowledge,
):
    value, response.status_code = service.submit(
        str(project_id), request, document_id=str(document_id), action=True
    )
    return value


@router.post("/knowledge/search", response_model=KnowledgeResult)
def search(project_id: UUID, request: KnowledgeQuery, service: Knowledge):
    return service.search(str(project_id), request)


@router.post("/knowledge/answers", response_model=KnowledgeResult)
def answer(project_id: UUID, request: KnowledgeQuery, service: Knowledge):
    return service.search(str(project_id), request)


@router.get("/knowledge/evidence", response_model=list[EvidenceRecord])
def references(project_id: UUID, service: Knowledge):
    return service.evidence_list(str(project_id))


@router.get("/knowledge/evidence/{evidence_id}", response_model=EvidenceView)
def evidence(project_id: UUID, evidence_id: UUID, service: Knowledge):
    return service.evidence(str(project_id), str(evidence_id))


@router.get("/documents/{document_id}/versions/{version_id}/text", response_model=TextPreview)
def extraction_text(
    project_id: UUID,
    document_id: UUID,
    version_id: UUID,
    service: Knowledge,
    source_position: int = Query(default=1, ge=1, le=500),
):
    service.repository.content(str(project_id), str(document_id), str(version_id))
    with service.repository.repo.connection() as db:
        service.repository._version(db, str(project_id), str(document_id), str(version_id))
        row = db.execute(
            "SELECT record FROM knowledge_sources WHERE version_id=? AND position=?",
            (str(version_id), source_position),
        ).fetchone()
        if not row:
            raise ServiceError(404, "knowledge_text_not_found", "此位置没有已保存的提取记录。")
        source = TextSource.model_validate_json(row[0])
        if source.text is None:
            raise ServiceError(404, "knowledge_text_unavailable", "此归档没有可核对的提取原文。")
        if checksum(source.text) != source.sha256:
            raise ServiceError(422, "knowledge_text_corrupt", "提取文本摘要不符。")
        return {
            "version_id": source.version_id,
            "source_position": source.position,
            "page": source.page,
            "state": source.state,
            "text": source.text[:24000],
            "sha256": source.sha256,
            "original_characters": len(source.text),
            "truncated": len(source.text) > 24000,
            "error": source.error,
        }
