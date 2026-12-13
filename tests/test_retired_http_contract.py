"""The shipped API excludes retired operations but retains live and archival entry points."""

import pytest

from astroagent.main import app

# These checks use unmodified production routes, never the legacy storage fixtures.
pytestmark = pytest.mark.identity

RETIRED = [
    ["POST", "/api/v1/projects/import"],
    ["GET", "/api/v1/projects/{project_id}/conversation-results"],
    ["GET", "/api/v1/projects/{project_id}/overview"],
    ["GET", "/api/v1/projects/{project_id}/links"],
    ["POST", "/api/v1/projects/{project_id}/links"],
    ["GET", "/api/v1/projects/{project_id}/links/{link_id}"],
    ["PATCH", "/api/v1/projects/{project_id}/links/{link_id}"],
    ["DELETE", "/api/v1/projects/{project_id}/links/{link_id}"],
    ["POST", "/api/v1/projects/{project_id}/documents/{document_id}/versions"],
    ["POST", "/api/v1/projects/{project_id}/documents/{document_id}/reindex"],
    ["POST", "/api/v1/projects/{project_id}/knowledge/search"],
    ["POST", "/api/v1/projects/{project_id}/knowledge/answers"],
    ["GET", "/api/v1/projects/{project_id}/knowledge/evidence"],
    ["GET", "/api/v1/projects/{project_id}/knowledge/evidence/{evidence_id}"],
    ["GET", "/api/v1/projects/{project_id}/documents/{document_id}/versions/{version_id}/text"],
    ["GET", "/api/v1/projects/{project_id}/rag/status"],
    ["POST", "/api/v1/projects/{project_id}/rag/indexes"],
    ["DELETE", "/api/v1/projects/{project_id}/rag/indexes/{index_id}"],
    ["POST", "/api/v1/projects/{project_id}/rag/previews"],
    ["DELETE", "/api/v1/projects/{project_id}/rag/previews/{preview_id}"],
    ["POST", "/api/v1/projects/{project_id}/rag/answers"],
    ["GET", "/api/v1/projects/{project_id}/rag/answers"],
    ["GET", "/api/v1/projects/{project_id}/rag/answers/{answer_id}"],
    ["DELETE", "/api/v1/projects/{project_id}/rag/answers/{answer_id}"],
    ["GET", "/api/v1/workflow-templates"],
    ["POST", "/api/v1/projects/{project_id}/workflows"],
    ["GET", "/api/v1/projects/{project_id}/workflows"],
    ["GET", "/api/v1/projects/{project_id}/workflows/{run_id}"],
    ["POST", "/api/v1/projects/{project_id}/workflows/{run_id}/execute"],
    ["DELETE", "/api/v1/projects/{project_id}/workflows/{run_id}"],
    ["PUT", "/api/v1/projects/{project_id}/plotting/datasets/{dataset_id}/snapshot"],
    ["GET", "/api/v1/projects/{project_id}/plotting/datasets/{dataset_id}/preview"],
    ["GET", "/api/v1/projects/{project_id}/plotting/datasets/{dataset_id}/data.csv"],
    ["PUT", "/api/v1/projects/{project_id}/plotting/plans/{plan_id}"],
    ["GET", "/api/v1/projects/{project_id}/compute-tasks/templates/binary"],
    ["POST", "/api/v1/projects/{project_id}/compute-tasks/describe"],
    ["PATCH", "/api/v1/projects/{project_id}/compute-tasks/{task_id}"],
    ["POST", "/api/v1/catalogs/{catalog_id}/statistics"],
    ["POST", "/api/v1/setup/initialize"],
]
RETAINED = [
    ["GET", "/api/v1/projects/{project_id}/workflows/{run_id}/outputs/{output_id}"],
    ["DELETE", "/api/v1/projects/{project_id}/documents/{document_id}"],
    ["GET", "/api/v1/projects/{project_id}/knowledge/operations/{request_id}"],
    ["POST", "/api/v1/conversations/{conversation_id}/turns"],
    ["POST", "/api/v1/conversations/{conversation_id}/turns/stream"],
    ["POST", "/api/v1/catalogs/{catalog_id}/plot-data"],
    ["PUT", "/api/v1/account/plotting/plans/{plan_id}/custom"],
    ["POST", "/api/v1/account/compute-tasks"],
    ["GET", "/api/v1/projects/{project_id}/documents/{document_id}/versions/{version_id}/content"],
    ["POST", "/api/v1/projects/{project_id}/archive"],
    ["GET", "/api/v1/setup/status"],
]


def test_retired_operations_are_not_registered():
    paths = app.openapi()["paths"]
    for method, path in RETIRED:
        variants = [path]
        if "/plotting/" in path or "/compute-tasks" in path:
            variants.append(path.replace("/projects/{project_id}/", "/account/", 1))
        for variant in set(variants):
            assert method.lower() not in paths.get(variant, {}), (method, variant)


def test_live_and_archival_operations_remain_registered():
    paths = app.openapi()["paths"]
    for method, path in RETAINED:
        assert method.lower() in paths.get(path, {}), (method, path)
