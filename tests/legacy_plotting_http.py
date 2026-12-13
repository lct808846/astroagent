"""Test-only adapters for historical plotting storage coverage."""

from uuid import UUID

from fastapi import Response

from astroagent.api.plotting import ROOT, Plotting
from astroagent.api.resource_routes import ResourceRouter, project_key
from astroagent.plot_schemas import (
    PlotDataPreview,
    PlotDataset,
    PlotOperation,
    PlotPlanRequest,
    SnapshotDatasetRequest,
)

router = ResourceRouter()


@router.put(ROOT + "/datasets/{dataset_id}/snapshot", response_model=PlotDataset)
def snapshot(
    project_id: UUID, dataset_id: UUID, request: SnapshotDatasetRequest, service: Plotting
):
    return service.snapshot(project_key(project_id), str(dataset_id), request)


@router.get(ROOT + "/datasets/{dataset_id}/preview", response_model=PlotDataPreview)
def preview(project_id: UUID, dataset_id: UUID, service: Plotting):
    return service.preview(project_key(project_id), str(dataset_id))


@router.get(ROOT + "/datasets/{dataset_id}/data.csv")
def data_file(project_id: UUID, dataset_id: UUID, service: Plotting):
    with service.store.repo.connection() as db:
        _, data, _ = service.store.dataset(db, project_key(project_id), str(dataset_id))
    return Response(
        data,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="data.csv"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.put(ROOT + "/plans/{plan_id}", response_model=PlotOperation)
def plan(project_id: UUID, plan_id: UUID, request: PlotPlanRequest, service: Plotting):
    return service.plan(project_key(project_id), str(plan_id), request)
