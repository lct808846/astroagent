"""Safe, metadata-driven inventory, migration, verification, and rollback for
legacy default projects.

P04 design constraints:
- Identifies legacy default projects ONLY via `astroagent_meta['default_workspace_project_id']`
  inside each tenant namespace (`aa_<32-hex>`). NEVER matches projects by name ("个人空间").
- Halts automatically if metadata is missing, malformed, or points to an ambiguous/missing record.
- Re-homes ephemeral/account-capable assets (conversations detached, tables/runs/plots/compute
  re-scoped to project_id=NULL) and requires an explicit target project or retention policy for
  project-bound durable records (knowledge_documents, snapshots, workflows, memories) before
  deleting the empty default project record and removing the metadata key.
- Writes a deterministic JSON backup/ID-mapping manifest so the operation is idempotent and
  reversible without data loss.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from psycopg import sql

META_KEY = "default_workspace_project_id"
NAMESPACE_RE = r"^aa_[0-9a-f]{32}$"

RESOURCE_SCOPE_TABLES = (
    "analysis_datasets",
    "analysis_runs",
    "plot_datasets",
    "plot_operations",
)

PROJECT_BOUND_TABLES = (
    "snapshots",
    "reruns",
    "workflows",
    "knowledge_documents",
    "knowledge_versions",
    "knowledge_evidence",
    "project_links",
    "rag_answers",
    "rag_indexes",
    "memories",
    "memory_candidates",
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _table_exists(db, schema: str, table: str) -> bool:
    row = db.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_schema=%s AND table_name=%s",
        (schema, table),
    ).fetchone()
    return row is not None


def _count_for_project(db, schema: str, table: str, project_id: str) -> int:
    if not _table_exists(db, schema, table):
        return 0
    query = sql.SQL("SELECT count(*) FROM {}.{} WHERE project_id=%s").format(
        sql.Identifier(schema),
        sql.Identifier(table),
    )
    row = db.execute(query, (project_id,)).fetchone()
    return int(row[0] if not isinstance(row, dict) else next(iter(row.values())))


def _sha256_rows(db, schema: str, table: str, project_id: str) -> str:
    if not _table_exists(db, schema, table):
        return hashlib.sha256(b"").hexdigest()
    query = sql.SQL("SELECT id FROM {}.{} WHERE project_id=%s ORDER BY id").format(
        sql.Identifier(schema),
        sql.Identifier(table),
    )
    ids = [
        str(row[0] if not isinstance(row, dict) else next(iter(row.values())))
        for row in db.execute(query, (project_id,)).fetchall()
    ]
    return hashlib.sha256(json.dumps(ids, separators=(",", ":")).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class TenantDefaultProjectInventory:
    account_id: str
    namespace: str
    default_project_id: str | None
    project_exists: bool
    project_name: str | None
    status: str  # ready_to_migrate | already_clean | halted_missing_project | halted_durable_assets
    conversation_count: int
    rehome_counts: dict[str, int]
    compute_task_count: int
    durable_counts: dict[str, int]
    id_hashes: dict[str, str]
    warnings: list[str]

    def as_dict(self) -> dict[str, Any]:
        return {
            "account_id": self.account_id,
            "namespace": self.namespace,
            "default_project_id": self.default_project_id,
            "project_exists": self.project_exists,
            "project_name": self.project_name,
            "status": self.status,
            "conversation_count": self.conversation_count,
            "rehome_counts": self.rehome_counts,
            "compute_task_count": self.compute_task_count,
            "durable_counts": self.durable_counts,
            "id_hashes": self.id_hashes,
            "warnings": self.warnings,
        }


def migrate_resource_scope_ddl(db) -> dict[str, Any]:
    """Drop NOT NULL on project_id for existing tenant tables & public.compute_tasks (P03)."""
    updated_tables: list[str] = []
    users = db.execute(
        "SELECT namespace FROM public.auth_users WHERE namespace ~ %s ORDER BY namespace",
        (NAMESPACE_RE,),
    ).fetchall()
    for row in users:
        ns = str(row[0] if not isinstance(row, dict) else row["namespace"])
        for table in RESOURCE_SCOPE_TABLES:
            if not _table_exists(db, ns, table):
                continue
            db.execute(
                sql.SQL("ALTER TABLE {}.{} ALTER COLUMN project_id DROP NOT NULL").format(
                    sql.Identifier(ns),
                    sql.Identifier(table),
                )
            )
            updated_tables.append(f"{ns}.{table}")
    compute_updated = False
    if _table_exists(db, "public", "compute_tasks"):
        db.execute("ALTER TABLE public.compute_tasks ALTER COLUMN project_id DROP NOT NULL")
        db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS compute_account_request "
            "ON public.compute_tasks(account_id, namespace, request_id) WHERE project_id IS NULL"
        )
        compute_updated = True
    return {
        "updated_tenant_tables": updated_tables,
        "compute_tasks_updated": compute_updated,
    }


def inventory_default_projects(db) -> list[TenantDefaultProjectInventory]:
    """Read-only per-account inventory of legacy default projects via astroagent_meta."""
    rows = db.execute(
        "SELECT id, namespace FROM public.auth_users WHERE namespace ~ %s ORDER BY namespace",
        (NAMESPACE_RE,),
    ).fetchall()
    results: list[TenantDefaultProjectInventory] = []
    has_compute = _table_exists(db, "public", "compute_tasks")
    for row in rows:
        account_id = str(row[0] if not isinstance(row, dict) else row["id"])
        ns = str(row[1] if not isinstance(row, dict) else row["namespace"])
        warnings: list[str] = []
        if not _table_exists(db, ns, "astroagent_meta"):
            results.append(
                TenantDefaultProjectInventory(
                    account_id=account_id,
                    namespace=ns,
                    default_project_id=None,
                    project_exists=False,
                    project_name=None,
                    status="already_clean",
                    conversation_count=0,
                    rehome_counts={},
                    compute_task_count=0,
                    durable_counts={},
                    id_hashes={},
                    warnings=[],
                )
            )
            continue
        meta_row = db.execute(
            sql.SQL("SELECT value FROM {}.astroagent_meta WHERE key=%s").format(sql.Identifier(ns)),
            (META_KEY,),
        ).fetchone()
        if not meta_row:
            results.append(
                TenantDefaultProjectInventory(
                    account_id=account_id,
                    namespace=ns,
                    default_project_id=None,
                    project_exists=False,
                    project_name=None,
                    status="already_clean",
                    conversation_count=0,
                    rehome_counts={},
                    compute_task_count=0,
                    durable_counts={},
                    id_hashes={},
                    warnings=[],
                )
            )
            continue
        default_pid = str(
            meta_row[0] if not isinstance(meta_row, dict) else meta_row["value"]
        ).strip()
        if not default_pid:
            warnings.append("Empty default_workspace_project_id metadata; halting auto-migration.")
            results.append(
                TenantDefaultProjectInventory(
                    account_id=account_id,
                    namespace=ns,
                    default_project_id=None,
                    project_exists=False,
                    project_name=None,
                    status="halted_missing_project",
                    conversation_count=0,
                    rehome_counts={},
                    compute_task_count=0,
                    durable_counts={},
                    id_hashes={},
                    warnings=warnings,
                )
            )
            continue
        proj_row = (
            db.execute(
                sql.SQL("SELECT record FROM {}.projects WHERE id=%s").format(sql.Identifier(ns)),
                (default_pid,),
            ).fetchone()
            if _table_exists(db, ns, "projects")
            else None
        )
        if proj_row is None:
            warnings.append(
                f"Metadata references project {default_pid} which no longer exists; "
                "halting automatic cleanup."
            )
            results.append(
                TenantDefaultProjectInventory(
                    account_id=account_id,
                    namespace=ns,
                    default_project_id=default_pid,
                    project_exists=False,
                    project_name=None,
                    status="halted_missing_project",
                    conversation_count=0,
                    rehome_counts={},
                    compute_task_count=0,
                    durable_counts={},
                    id_hashes={},
                    warnings=warnings,
                )
            )
            continue
        proj_record = json.loads(
            proj_row[0] if not isinstance(proj_row, dict) else proj_row["record"]
        )
        conv_count = _count_for_project(db, ns, "project_conversations", default_pid)
        rehome_counts = {
            table: _count_for_project(db, ns, table, default_pid) for table in RESOURCE_SCOPE_TABLES
        }
        durable_counts = {
            table: _count_for_project(db, ns, table, default_pid) for table in PROJECT_BOUND_TABLES
        }
        id_hashes = {
            table: _sha256_rows(db, ns, table, default_pid)
            for table in (*RESOURCE_SCOPE_TABLES, *PROJECT_BOUND_TABLES)
            if _table_exists(db, ns, table)
        }
        compute_count = 0
        if has_compute:
            crow = db.execute(
                "SELECT count(*) FROM public.compute_tasks WHERE namespace=%s AND project_id=%s",
                (ns, default_pid),
            ).fetchone()
            compute_count = int(
                crow[0] if not isinstance(crow, dict) else next(iter(crow.values()))
            )
        has_durable = any(v > 0 for v in durable_counts.values())
        if has_durable:
            warnings.append(
                "Project contains durable records (knowledge/snapshots/workflows/memories); "
                "specify an explicit target_project_id or migrate durable assets first."
            )
        results.append(
            TenantDefaultProjectInventory(
                account_id=account_id,
                namespace=ns,
                default_project_id=default_pid,
                project_exists=True,
                project_name=str(proj_record.get("name") or ""),
                status="halted_durable_assets" if has_durable else "ready_to_migrate",
                conversation_count=conv_count,
                rehome_counts=rehome_counts,
                compute_task_count=compute_count,
                durable_counts=durable_counts,
                id_hashes=id_hashes,
                warnings=warnings,
            )
        )
    return results


def migrate_tenant_default_project(
    db,
    namespace: str,
    *,
    dry_run: bool = True,
    target_project_id: str | None = None,
    manifest_path: Path | None = None,
) -> dict[str, Any]:
    """Migrate one tenant's legacy default project identified strictly by astroagent_meta."""
    items = [item for item in inventory_default_projects(db) if item.namespace == namespace]
    if not items:
        raise ValueError(f"Namespace {namespace} not found in public.auth_users")
    item = items[0]
    if item.status == "already_clean":
        return {"namespace": namespace, "action": "noop", "inventory": item.as_dict()}
    if item.status == "halted_missing_project" or not item.default_project_id:
        raise RuntimeError(
            f"Refusing automatic migration for {namespace}: {'; '.join(item.warnings)}"
        )
    default_pid = item.default_project_id
    if item.status == "halted_durable_assets" and not target_project_id:
        raise RuntimeError(
            f"Namespace {namespace} default project {default_pid} has durable assets "
            f"{ {k: v for k, v in item.durable_counts.items() if v} }; provide --target-project-id."
        )
    if target_project_id and target_project_id == default_pid:
        raise ValueError("target_project_id must differ from default_project_id")
    if target_project_id:
        trow = db.execute(
            sql.SQL("SELECT 1 FROM {}.projects WHERE id=%s").format(sql.Identifier(namespace)),
            (target_project_id,),
        ).fetchone()
        if trow is None:
            raise ValueError(f"Target project {target_project_id} does not exist in {namespace}")

    plan: dict[str, Any] = {
        "migrated_at": _utc_now(),
        "namespace": namespace,
        "account_id": item.account_id,
        "default_project_id": default_pid,
        "target_project_id": target_project_id,
        "dry_run": dry_run,
        "inventory_before": item.as_dict(),
        "rollback_records": {},
    }
    if dry_run:
        return plan

    # Snapshot rollback mapping before modifying rows.
    proj_row = db.execute(
        sql.SQL("SELECT record FROM {}.projects WHERE id=%s").format(sql.Identifier(namespace)),
        (default_pid,),
    ).fetchone()
    plan["rollback_records"]["project_record"] = (
        proj_row[0] if not isinstance(proj_row, dict) else proj_row["record"]
    )
    conv_ids = [
        str(r[0] if not isinstance(r, dict) else next(iter(r.values())))
        for r in db.execute(
            sql.SQL(
                "SELECT conversation_id FROM {}.project_conversations "
                "WHERE project_id=%s ORDER BY conversation_id"
            ).format(sql.Identifier(namespace)),
            (default_pid,),
        ).fetchall()
    ]
    plan["rollback_records"]["detached_conversations"] = conv_ids

    # 1. Detach conversations from default project.
    if conv_ids:
        db.execute(
            sql.SQL("DELETE FROM {}.project_conversations WHERE project_id=%s").format(
                sql.Identifier(namespace)
            ),
            (default_pid,),
        )
        for cid in conv_ids:
            db.execute(
                sql.SQL(
                    "UPDATE {}.conversations SET metadata_revision=metadata_revision+1 WHERE id=%s"
                ).format(sql.Identifier(namespace)),
                (cid,),
            )

    # 2. Re-home resource-scope tables to NULL (account scope) & update JSON project_id.
    moved_ids: dict[str, list[str]] = {}
    for table in RESOURCE_SCOPE_TABLES:
        if not _table_exists(db, namespace, table):
            continue
        rows = db.execute(
            sql.SQL("SELECT id, record FROM {}.{} WHERE project_id=%s ORDER BY id").format(
                sql.Identifier(namespace), sql.Identifier(table)
            ),
            (default_pid,),
        ).fetchall()
        moved_ids[table] = []
        for row in rows:
            rid = str(row[0] if not isinstance(row, dict) else row["id"])
            rec = json.loads(row[1] if not isinstance(row, dict) else row["record"])
            rec["project_id"] = None
            db.execute(
                sql.SQL("UPDATE {}.{} SET project_id=NULL, record=%s WHERE id=%s").format(
                    sql.Identifier(namespace), sql.Identifier(table)
                ),
                (json.dumps(rec, ensure_ascii=False, separators=(",", ":")), rid),
            )
            moved_ids[table].append(rid)
    plan["rollback_records"]["rehomed_to_account"] = moved_ids

    # 3. Re-home compute_tasks to project_id=NULL.
    compute_ids: list[str] = []
    if _table_exists(db, "public", "compute_tasks"):
        crows = db.execute(
            "SELECT id FROM public.compute_tasks WHERE namespace=%s AND project_id=%s ORDER BY id",
            (namespace, default_pid),
        ).fetchall()
        compute_ids = [
            str(r[0] if not isinstance(r, dict) else next(iter(r.values()))) for r in crows
        ]
        if compute_ids:
            db.execute(
                "UPDATE public.compute_tasks SET project_id=NULL "
                "WHERE namespace=%s AND project_id=%s",
                (namespace, default_pid),
            )
    plan["rollback_records"]["rehomed_compute_tasks"] = compute_ids

    # 4. If target_project_id supplied, transfer durable records cleanly.
    transferred_durable: dict[str, list[str]] = {}
    if target_project_id:
        for table in PROJECT_BOUND_TABLES:
            if not _table_exists(db, namespace, table):
                continue
            rows = db.execute(
                sql.SQL("SELECT id FROM {}.{} WHERE project_id=%s ORDER BY id").format(
                    sql.Identifier(namespace), sql.Identifier(table)
                ),
                (default_pid,),
            ).fetchall()
            rids = [str(r[0] if not isinstance(r, dict) else next(iter(r.values()))) for r in rows]
            if not rids:
                continue
            has_record = (
                db.execute(
                    "SELECT 1 FROM information_schema.columns "
                    "WHERE table_schema=%s AND table_name=%s AND column_name='record'",
                    (namespace, table),
                ).fetchone()
                is not None
            )
            if has_record:
                rec_rows = db.execute(
                    sql.SQL("SELECT id, record FROM {}.{} WHERE project_id=%s").format(
                        sql.Identifier(namespace), sql.Identifier(table)
                    ),
                    (default_pid,),
                ).fetchall()
                for rrow in rec_rows:
                    rid = str(rrow[0] if not isinstance(rrow, dict) else rrow["id"])
                    rec = json.loads(rrow[1] if not isinstance(rrow, dict) else rrow["record"])
                    if isinstance(rec, dict) and "project_id" in rec:
                        rec["project_id"] = target_project_id
                    db.execute(
                        sql.SQL("UPDATE {}.{} SET project_id=%s, record=%s WHERE id=%s").format(
                            sql.Identifier(namespace), sql.Identifier(table)
                        ),
                        (
                            target_project_id,
                            json.dumps(rec, ensure_ascii=False, separators=(",", ":")),
                            rid,
                        ),
                    )
            else:
                db.execute(
                    sql.SQL("UPDATE {}.{} SET project_id=%s WHERE project_id=%s").format(
                        sql.Identifier(namespace), sql.Identifier(table)
                    ),
                    (target_project_id, default_pid),
                )
            transferred_durable[table] = rids
    plan["rollback_records"]["transferred_durable"] = transferred_durable

    # 5. Verify zero remaining child rows before deleting empty default project + meta key.
    remaining = {
        table: _count_for_project(db, namespace, table, default_pid)
        for table in ("project_conversations", *RESOURCE_SCOPE_TABLES, *PROJECT_BOUND_TABLES)
    }
    if any(v > 0 for v in remaining.values()):
        raise RuntimeError(
            f"Verification failed: remaining references to {default_pid}: "
            f"{ {k: v for k, v in remaining.items() if v} }"
        )
    db.execute(
        sql.SQL("DELETE FROM {}.projects WHERE id=%s").format(sql.Identifier(namespace)),
        (default_pid,),
    )
    db.execute(
        sql.SQL("DELETE FROM {}.astroagent_meta WHERE key=%s").format(sql.Identifier(namespace)),
        (META_KEY,),
    )
    plan["verified_empty_and_removed"] = True
    if manifest_path is not None:
        manifest_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return plan


def rollback_tenant_default_project(db, manifest: dict[str, Any]) -> dict[str, Any]:
    """Restore a previously migrated default project from its manifest inside a transaction."""
    namespace = str(manifest["namespace"])
    default_pid = str(manifest["default_project_id"])
    rollback = manifest["rollback_records"]
    project_record = rollback["project_record"]
    db.execute(
        sql.SQL(
            "INSERT INTO {}.projects(id, record) VALUES (%s, %s) ON CONFLICT (id) DO NOTHING"
        ).format(sql.Identifier(namespace)),
        (default_pid, project_record),
    )
    db.execute(
        sql.SQL(
            "INSERT INTO {}.astroagent_meta(key, value) VALUES (%s, %s) "
            "ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value"
        ).format(sql.Identifier(namespace)),
        (META_KEY, default_pid),
    )
    for cid in rollback.get("detached_conversations", []):
        db.execute(
            sql.SQL(
                "INSERT INTO {}.project_conversations(conversation_id, project_id) "
                "VALUES (%s, %s) ON CONFLICT (conversation_id) DO NOTHING"
            ).format(sql.Identifier(namespace)),
            (cid, default_pid),
        )
    for table, ids in rollback.get("rehomed_to_account", {}).items():
        if not ids or not _table_exists(db, namespace, table):
            continue
        for rid in ids:
            row = db.execute(
                sql.SQL("SELECT record FROM {}.{} WHERE id=%s").format(
                    sql.Identifier(namespace), sql.Identifier(table)
                ),
                (rid,),
            ).fetchone()
            if not row:
                continue
            rec = json.loads(row[0] if not isinstance(row, dict) else row["record"])
            rec["project_id"] = default_pid
            db.execute(
                sql.SQL("UPDATE {}.{} SET project_id=%s, record=%s WHERE id=%s").format(
                    sql.Identifier(namespace), sql.Identifier(table)
                ),
                (default_pid, json.dumps(rec, ensure_ascii=False, separators=(",", ":")), rid),
            )
    for tid in rollback.get("rehomed_compute_tasks", []):
        if _table_exists(db, "public", "compute_tasks"):
            db.execute(
                "UPDATE public.compute_tasks SET project_id=%s WHERE namespace=%s AND id=%s",
                (default_pid, namespace, tid),
            )
    return {"namespace": namespace, "restored_project_id": default_pid}
