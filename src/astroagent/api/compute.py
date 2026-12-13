"""Project-scoped N-body drafts, execution control and immutable results."""

from contextlib import contextmanager
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from psycopg.errors import UndefinedTable

from astroagent import compute_tasks as queue
from astroagent.api.conversations import Service
from astroagent.api.resource_routes import ResourceRouter
from astroagent.compute_exports import experiment_zip, plot_svg, snapshot_csv
from astroagent.compute_schemas import (
    ComputeCompareRequest,
    ComputeCompareResponse,
    ComputeConfirm,
    ComputeDraft,
    ComputeList,
    ComputeSaveToProjectRequest,
    ComputeStatus,
    ComputeTask,
    PlotKind,
    SimulationResult,
)
from astroagent.errors import ServiceError
from astroagent.schemas import ErrorResponse

status_router = APIRouter(prefix="/api/v1/compute", tags=["compute"])


@status_router.get("/status", response_model=ComputeStatus)
def compute_status(service: Service):
    is_enabled = queue.enabled()
    engines = queue.worker_engines() if is_enabled else []
    return {
        "enabled": is_enabled,
        "worker_ready": bool(engines),
        "engines": engines,
    }


ROOT = "/api/v1/projects/{project_id}/compute-tasks"

router = ResourceRouter(
    tags=["compute"],
    responses={code: {"model": ErrorResponse} for code in (404, 409, 413, 415, 422, 503)},
)


@contextmanager
def access(request, project_id, *, mutation=False):
    queue.availability()
    owner = queue.owner_fields(request, project_id)
    try:
        with request.app.state.identity.store.connect() as db:
            if mutation:
                queue.lock(db)
            if not queue.available_project(db, owner[0], owner[2], project_id):
                raise ServiceError(404, "project_not_found", "找不到该项目。")
            yield db, owner
    except UndefinedTable as exc:
        raise ServiceError(503, "compute_schema_missing", "计算任务数据表等待初始化。") from exc


@router.get(ROOT, response_model=ComputeList)
def list_tasks(project_id: UUID, request: Request, service: Service):
    with access(request, project_id) as (db, owner):
        engines = queue.worker_engines()
        return {
            "worker_ready": bool(engines),
            "engines": engines,
            "tasks": queue.summary(db, owner),
        }


@router.post(ROOT, response_model=ComputeTask, status_code=201)
def create(project_id: UUID, body: ComputeDraft, request: Request, service: Service):
    with access(request, project_id, mutation=True) as (db, owner):
        return queue.with_timing(queue.create(db, owner, body))


@router.post(ROOT + "/compare", response_model=ComputeCompareResponse)
def compare_tasks(
    project_id: UUID, body: ComputeCompareRequest, request: Request, service: Service
):
    with access(request, project_id) as (db, owner):
        left = queue.task(db, owner, body.left_task_id, result=True)
        right = queue.task(db, owner, body.right_task_id, result=True)
    lp = left["parameters"]
    rp = right["parameters"]
    param_diffs = []
    for key in ("engine", "duration", "samples", "random_seed"):
        lv = lp.get(key)
        rv = rp.get(key)
        if lv != rv:
            param_diffs.append({"field": key, "left": lv, "right": rv})
    l_particles = {p["id"]: p for p in lp.get("particles") or []}
    r_particles = {p["id"]: p for p in rp.get("particles") or []}
    particle_diffs = []
    for pid in sorted(set(l_particles) | set(r_particles)):
        l_item = l_particles.get(pid)
        r_item = r_particles.get(pid)
        if l_item is None or r_item is None:
            particle_diffs.append(
                {
                    "particle_id": pid,
                    "kind": "added" if l_item is None else "removed",
                    "left": l_item,
                    "right": r_item,
                }
            )
        elif l_item != r_item:
            changed = {
                k: {"left": l_item.get(k), "right": r_item.get(k)}
                for k in ("mass", "position", "velocity")
                if l_item.get(k) != r_item.get(k)
            }
            if changed:
                particle_diffs.append({"particle_id": pid, "kind": "changed", "fields": changed})
    limitations = []
    telemetry = {}
    if left["state"] != "succeeded" or right["state"] != "succeeded":
        limitations.append(
            "至少一项模拟尚未成功发布结果，仅对比初始条件与配置参数；未成功任务不计作成果。"
        )
    else:
        lr = left.get("result") or {}
        rr = right.get("result") or {}

        def _metrics(res: dict) -> dict:
            samples = res.get("samples") or []
            max_e = max(
                (
                    abs(s["energy_relative"])
                    for s in samples
                    if s.get("energy_relative") is not None
                ),
                default=None,
            )
            max_l = max(
                (
                    abs(s["angular_relative"])
                    for s in samples
                    if s.get("angular_relative") is not None
                ),
                default=None,
            )
            return {
                "engine": res.get("engine"),
                "integrator": res.get("integrator"),
                "software_version": res.get("rebound_version") or res.get("petar_version"),
                "wall_seconds": res.get("wall_seconds"),
                "max_energy_relative": max_e,
                "max_angular_relative": max_l,
                "sample_count": len(samples),
            }

        telemetry = {"left": _metrics(lr), "right": _metrics(rr)}
        if len(lr.get("samples") or []) != len(rr.get("samples") or []):
            limitations.append("两次模拟采样点数不同，守恒误差曲线无法逐点对齐。")
    return {
        "left_id": left["id"],
        "right_id": right["id"],
        "left_name": left["name"],
        "right_name": right["name"],
        "left_state": left["state"],
        "right_state": right["state"],
        "left_parameter_sha256": left["parameter_sha256"],
        "right_parameter_sha256": right["parameter_sha256"],
        "parameter_differences": param_diffs,
        "particle_differences": particle_diffs,
        "telemetry_differences": telemetry,
        "limitations": limitations,
    }


@router.post(ROOT + "/{task_id}/save-to-project", response_model=ComputeTask, status_code=201)
def save_task_to_project(
    project_id: UUID,
    task_id: UUID,
    body: ComputeSaveToProjectRequest,
    request: Request,
    service: Service,
):
    with access(request, project_id, mutation=True) as (db, owner):
        row = queue.task(db, owner, task_id, update=True)
        target_owner = queue.owner_fields(request, body.target_project_id)
        if not queue.available_project(
            db, target_owner[0], target_owner[2], body.target_project_id
        ):
            raise ServiceError(404, "project_not_found", "目标项目不存在。")
        return queue.with_timing(
            queue.create(
                db,
                target_owner,
                ComputeDraft(
                    name=(body.name or row["name"]).strip()[:120],
                    source=row["source"],
                    parameters=row["parameters"],
                ),
                origin=task_id,
            )
        )


@router.get(ROOT + "/{task_id}", response_model=ComputeTask)
def detail(project_id: UUID, task_id: UUID, request: Request, service: Service):
    with access(request, project_id) as (db, owner):
        return queue.with_timing(queue.task(db, owner, task_id))


@router.post(ROOT + "/{task_id}/confirm", response_model=ComputeTask)
def confirm(
    project_id: UUID, task_id: UUID, body: ComputeConfirm, request: Request, service: Service
):
    with access(request, project_id, mutation=True) as (db, owner):
        return queue.with_timing(
            queue.confirm(db, queue.task(db, owner, task_id, update=True), body)
        )


@router.post(ROOT + "/{task_id}/cancel", response_model=ComputeTask)
def cancel(project_id: UUID, task_id: UUID, request: Request, service: Service):
    with access(request, project_id, mutation=True) as (db, owner):
        return queue.with_timing(queue.cancel(db, queue.task(db, owner, task_id, update=True)))


@router.post(ROOT + "/{task_id}/copy", response_model=ComputeTask, status_code=201)
def copy(project_id: UUID, task_id: UUID, request: Request, service: Service):
    with access(request, project_id, mutation=True) as (db, owner):
        row = queue.task(db, owner, task_id, update=True)
        return queue.with_timing(
            queue.create(
                db,
                owner,
                ComputeDraft(
                    name=row["name"],
                    source=row["source"],
                    parameters=row["parameters"],
                ),
                origin=task_id,
            )
        )


@router.delete(ROOT + "/{task_id}", status_code=204)
def delete(project_id: UUID, task_id: UUID, request: Request, service: Service):
    with access(request, project_id, mutation=True) as (db, owner):
        queue.deletable(db, queue.task(db, owner, task_id, update=True))
    return Response(status_code=204)


def published(request, project_id, task_id):
    with access(request, project_id) as (db, owner):
        row = queue.task(db, owner, task_id, result=True)
    if row["state"] != "succeeded":
        raise ServiceError(409, "compute_result_pending", "这项实验没有已发布的计算结果。")
    return row


@router.get(ROOT + "/{task_id}/result", response_model=SimulationResult)
def result(project_id: UUID, task_id: UUID, request: Request, service: Service):
    return published(request, project_id, task_id)["result"]


@router.get(ROOT + "/{task_id}/plots/{kind}", response_class=Response)
def plot(
    project_id: UUID,
    task_id: UUID,
    kind: PlotKind,
    request: Request,
    service: Service,
    sample: int | None = Query(default=None, ge=0, le=511),
):
    return Response(
        plot_svg(published(request, project_id, task_id), kind, sample),
        media_type="image/svg+xml",
        headers={
            "Cache-Control": "private, no-store",
            "Content-Security-Policy": "default-src 'none'",
        },
    )


@router.get(
    ROOT + "/{task_id}/snapshots",
    response_class=Response,
    responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}}},
)
def snapshots(project_id: UUID, task_id: UUID, request: Request, service: Service):
    return Response(
        snapshot_csv(published(request, project_id, task_id)),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="astroagent-snapshots-{task_id}.csv"'
        },
    )


@router.get(ROOT + "/{task_id}/archive", response_class=Response)
def archive(
    project_id: UUID,
    task_id: UUID,
    request: Request,
    service: Service,
    plots: Annotated[list[PlotKind] | None, Query(max_length=3)] = None,
    sample: Annotated[int | None, Query(ge=0, le=511)] = None,
):
    return Response(
        experiment_zip(published(request, project_id, task_id), plots or [], sample),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="astroagent-experiment-{task_id}.zip"'
        },
    )
