"""User-scoped avatar sanitization and workspace model usage aggregation."""

import io
import json
from datetime import UTC

from PIL import Image, ImageOps, UnidentifiedImageError

from astroagent.config import Settings
from astroagent.errors import ServiceError
from astroagent.local_model_store import ready as local_ready
from astroagent.model_providers import ProviderRegistry
from astroagent.plot_store import ready as plot_ready
from astroagent.profile_schemas import (
    ModelUsageEntry,
    ProfileAccountInfo,
    ProfileSummary,
    WorkspaceUsageStats,
)
from astroagent.trace_store import ready as trace_ready
from astroagent.usage import translation_usage_key
from astroagent.usage_ledger import ready as usage_ledger_ready

MAX_AVATAR_BYTES = 5 * 1024 * 1024
ALLOWED_FORMATS = {"PNG", "JPEG", "WEBP", "GIF"}
AVATAR_SIZE = (256, 256)
MAX_SOURCE_PIXELS = 4096 * 4096
NON_LLM_PLOT_MODELS = {"direct-table-plot", "chat-proposal"}


def normalize_avatar(raw: bytes) -> tuple[bytes, str]:
    """Decode raster upload, strip EXIF/polyglot data, and re-encode a 256px PNG."""
    if not raw:
        raise ServiceError(400, "avatar_empty", "请选择有效的图片文件。")
    if len(raw) > MAX_AVATAR_BYTES:
        raise ServiceError(413, "avatar_too_large", "头像图片不能超过 5 MiB。")
    try:
        with Image.open(io.BytesIO(raw)) as opened:
            fmt = (opened.format or "").upper()
            if fmt not in ALLOWED_FORMATS:
                raise ServiceError(
                    422, "invalid_avatar_format", "仅支持 PNG、JPEG、WEBP 或 GIF 图片。"
                )
            if opened.width * opened.height > MAX_SOURCE_PIXELS:
                raise ServiceError(
                    422,
                    "invalid_avatar_image",
                    "头像像素过大，请使用不超过 4096 × 4096 像素的图片。",
                )
            opened.seek(0)
            opened.load()
            oriented = ImageOps.exif_transpose(opened)
            converted = oriented.convert("RGBA" if "A" in oriented.getbands() else "RGB")
            square = ImageOps.fit(converted, AVATAR_SIZE, method=Image.Resampling.LANCZOS)
            output = io.BytesIO()
            square.save(output, format="PNG", optimize=True)
            return output.getvalue(), "image/png"
    except ServiceError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ServiceError(
            422, "invalid_avatar_image", "无法读取头像图片，请更换 PNG、JPEG 或 WEBP 文件。"
        ) from exc


def save_user_avatar(identity, user_id: str, raw: bytes) -> str:
    content, content_type = normalize_avatar(raw)
    with identity.store.connect() as db:
        db.execute(
            (
                "INSERT INTO public.auth_avatars(user_id, content_type, content, updated_at) "
                "VALUES (%s, %s, %s, now()) "
                "ON CONFLICT (user_id) DO UPDATE SET "
                "content_type=EXCLUDED.content_type, content=EXCLUDED.content, updated_at=now()"
            ),
            (user_id, content_type, content),
        )
        row = db.execute(
            "UPDATE public.auth_users SET avatar_updated_at=now() "
            "WHERE id=%s RETURNING avatar_updated_at",
            (user_id,),
        ).fetchone()
    ts = int(row["avatar_updated_at"].timestamp() * 1_000_000)
    return f"/api/v1/auth/avatar?v={ts}"


def delete_user_avatar(identity, user_id: str) -> str:
    with identity.store.connect() as db:
        db.execute("DELETE FROM public.auth_avatars WHERE user_id=%s", (user_id,))
        db.execute("UPDATE public.auth_users SET avatar_updated_at=NULL WHERE id=%s", (user_id,))
    return ""


def _iso_utc(value) -> str | None:
    if value is None:
        return None
    if getattr(value, "tzinfo", None) is None:
        return value.replace(tzinfo=UTC).isoformat()
    return value.astimezone(UTC).isoformat()


def _label_map(identity, user_id: str | None = None) -> dict[str, str]:
    labels: dict[str, str] = {}
    try:
        catalog = ProviderRegistry(identity.store, Settings()).catalog(user_id=user_id)
        for entry in catalog.models:
            if entry.id and entry.label:
                labels[entry.id] = entry.label
    except Exception:
        pass
    return labels


def _as_nonneg_int(value) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _extract_token_counts(usage) -> tuple[int | None, int | None, int | None]:
    if not isinstance(usage, dict):
        return None, None, None
    inp = _as_nonneg_int(usage.get("input_tokens"))
    if inp is None:
        inp = _as_nonneg_int(usage.get("prompt_tokens"))
    out = _as_nonneg_int(usage.get("output_tokens"))
    if out is None:
        out = _as_nonneg_int(usage.get("completion_tokens"))
    tot = _as_nonneg_int(usage.get("total_tokens"))
    if inp == 0 and out == 0 and (tot is None or tot == 0):
        return None, None, None
    if tot is None and (inp is not None or out is not None):
        tot = (inp or 0) + (out or 0)
    return inp, out, tot


def _extract_trace_tokens(trace) -> tuple[int | None, int | None, int | None]:
    if not isinstance(trace, dict):
        return None, None, None
    usage = trace.get("usage")
    if isinstance(usage, dict) and usage.get("usage_source") != "unknown":
        inp, out, tot = _extract_token_counts(usage)
        if tot is not None or inp is not None or out is not None:
            return inp, out, tot
    in_sum = out_sum = tot_sum = 0
    has_in = has_out = has_tot = False
    for span in trace.get("spans") or ():
        if not isinstance(span, dict) or span.get("kind") != "model":
            continue
        span_usage = span.get("usage")
        if not isinstance(span_usage, dict) or span_usage.get("usage_source") == "unknown":
            continue
        s_in, s_out, s_tot = _extract_token_counts(span_usage)
        if s_in is not None:
            in_sum += s_in
            has_in = True
        if s_out is not None:
            out_sum += s_out
            has_out = True
        if s_tot is not None:
            tot_sum += s_tot
            has_tot = True
    if not (has_in or has_out or has_tot):
        return None, None, None
    return (
        in_sum if has_in else None,
        out_sum if has_out else None,
        tot_sum if has_tot else (in_sum + out_sum),
    )


def _accumulate_model(
    buckets: dict[str, dict],
    model_id: str,
    channel: str,
    ok: bool,
    timestamp: str | None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    total_tokens: int | None = None,
    call_count: int = 1,
    succeeded_count: int | None = None,
):
    key = (model_id or "").strip() or "未记录模型"
    entry = buckets.setdefault(
        key,
        {
            "model": key,
            "calls": 0,
            "succeeded": 0,
            "failed": 0,
            "chat_calls": 0,
            "paper_calls": 0,
            "translation_calls": 0,
            "plot_calls": 0,
            "rag_calls": 0,
            "local_calls": 0,
            "input_tokens": None,
            "output_tokens": None,
            "total_tokens": None,
            "last_used_at": None,
        },
    )
    entry["calls"] += call_count
    successes = succeeded_count if succeeded_count is not None else int(ok)
    entry["succeeded"] += successes
    entry["failed"] += call_count - successes
    field = f"{channel}_calls"
    if field in entry:
        entry[field] += call_count
    if timestamp and (entry["last_used_at"] is None or timestamp > entry["last_used_at"]):
        entry["last_used_at"] = timestamp
    if isinstance(input_tokens, int) and input_tokens >= 0:
        entry["input_tokens"] = (entry["input_tokens"] or 0) + input_tokens
    if isinstance(output_tokens, int) and output_tokens >= 0:
        entry["output_tokens"] = (entry["output_tokens"] or 0) + output_tokens
    if isinstance(total_tokens, int) and total_tokens >= 0:
        entry["total_tokens"] = (entry["total_tokens"] or 0) + total_tokens


def build_profile_summary(identity, user, service) -> ProfileSummary:
    with identity.store.connect() as db:
        row = db.execute(
            "SELECT created_at, last_login, avatar_updated_at FROM public.auth_users WHERE id=%s",
            (user["id"],),
        ).fetchone()
        sessions_count = db.execute(
            (
                "SELECT count(*) AS n FROM public.auth_sessions WHERE user_id=%s AND NOT revoked "
                "AND expires_at>now() AND last_seen>now()-(%s * interval '1 second')"
            ),
            (user["id"], identity.settings.idle_seconds),
        ).fetchone()["n"]

    public = identity.store.public_user(user)
    account = ProfileAccountInfo(
        id=public["id"],
        email=public["email"],
        username=public["username"],
        avatar_url=public["avatar_url"],
        admin=public["admin"],
        created_at=_iso_utc(row["created_at"] if row else None) or "",
        last_login=_iso_utc(row["last_login"] if row else None),
        active_sessions=int(sessions_count),
    )

    labels = _label_map(identity, user_id=user["id"])
    model_buckets: dict[str, dict] = {}
    conversations_count = turns_count = completed_turns = failed_turns = 0
    projects_count = snapshots_count = workflows_count = knowledge_documents_count = 0
    plot_datasets_count = plot_operations_count = rag_answers_count = local_tasks_count = 0
    simbad_queries = ads_queries = gaia_queries = 0
    used_bytes = 0
    storage_ready = False

    with service.repository.connection() as db:
        storage_ready = bool(db.execute("SELECT to_regclass('conversations')").fetchone()[0])
        if storage_ready:
            conversations_count = db.execute("SELECT count(*) FROM conversations").fetchone()[0]
            projects_count = db.execute("SELECT count(*) FROM projects").fetchone()[0]
            snapshots_count = db.execute("SELECT count(*) FROM snapshots").fetchone()[0]
            workflows_count = db.execute("SELECT count(*) FROM workflows").fetchone()[0]
            knowledge_documents_count = db.execute(
                "SELECT count(*) FROM knowledge_documents"
            ).fetchone()[0]
            used_bytes = int(service.repository._used(db))

            durable_usage = usage_ledger_ready(db)
            if durable_usage:
                stats = db.execute(
                    "SELECT count(*) AS turns, count(*) FILTER"
                    " (WHERE state='completed') AS completed, "
                    "count(*) FILTER (WHERE state IN ('failed','interrupted')) AS failed FROM turns"
                ).fetchone()
                turns_count, completed_turns, failed_turns = stats[0], stats[1], stats[2]
                # Only numeric independent receipts are needed for the usage page.
                for row in db.execute(
                    "SELECT model,channel,count(*) AS calls, "
                    "count(*) FILTER (WHERE succeeded) AS ok, "
                    "max(used_at) AS latest,sum(input_tokens)"
                    " AS input,sum(output_tokens) AS output, "
                    "sum(total_tokens) AS total, "
                    "sum(simbad_queries) AS simbad,sum(ads_queries) AS ads, "
                    "sum(gaia_queries) AS gaia "
                    "FROM usage_ledger GROUP BY model,channel"
                ):
                    _accumulate_model(
                        model_buckets,
                        row[0],
                        row[1],
                        True,
                        row[4],
                        input_tokens=int(row[5]) if row[5] is not None else None,
                        output_tokens=int(row[6]) if row[6] is not None else None,
                        total_tokens=int(row[7]) if row[7] is not None else None,
                        call_count=int(row[2]),
                        succeeded_count=int(row[3]),
                    )
                    simbad_queries += int(row[8] or 0)
                    ads_queries += int(row[9] or 0)
                    gaia_queries += int(row[10] or 0)
            else:
                trace_tokens_by_turn: dict[str, tuple[int | None, int | None, int | None]] = {}
                if trace_ready(db):
                    for row in db.execute("SELECT turn_id, record FROM run_traces"):
                        try:
                            trace_obj = json.loads(row[1])
                        except (TypeError, ValueError):
                            continue
                        counts = _extract_trace_tokens(trace_obj)
                        if any(v is not None for v in counts):
                            trace_tokens_by_turn[row[0]] = counts

                for row in db.execute("SELECT record FROM turns"):
                    turns_count += 1
                    record = json.loads(row[0])
                    status = record.get("execution_status")
                    ok = status == "completed"
                    if ok:
                        completed_turns += 1
                    elif status in {"failed", "interrupted"}:
                        failed_turns += 1
                    if status in {"completed", "failed", "interrupted"}:
                        inp, out, tot = _extract_token_counts(record.get("model_usage"))
                        if inp is None and out is None and tot is None:
                            fallback = trace_tokens_by_turn.get(record.get("turn_id") or "")
                            if fallback is not None:
                                inp, out, tot = fallback
                        _accumulate_model(
                            model_buckets,
                            record.get("model") or "",
                            "chat",
                            ok,
                            record.get("received_at"),
                            input_tokens=inp,
                            output_tokens=out,
                            total_tokens=tot,
                        )
                    response = record.get("response") or {}
                    simbad_queries += len(response.get("results") or ())
                    ads_queries += len(response.get("literature_results") or ())
                    gaia_queries += len(response.get("gaia_results") or ())

            if plot_ready(db):
                plot_datasets_count = db.execute("SELECT count(*) FROM plot_datasets").fetchone()[0]
                plot_operations_count = db.execute(
                    "SELECT count(*) FROM plot_operations"
                ).fetchone()[0]
                if not durable_usage:
                    for row in db.execute("SELECT record FROM plot_operations WHERE kind='plan'"):
                        op = json.loads(row[0])
                        if op.get("state") not in {"completed", "failed", "interrupted"}:
                            continue
                        if op.get("imported"):
                            continue
                        req = op.get("request") or {}
                        # Custom/direct plot plans (direct-table-plot, chat-proposal)
                        # do not invoke a remote LLM.
                        if "proposal" in req:
                            continue
                        model_id = (req.get("model_id") or req.get("model") or "").strip()
                        if model_id in NON_LLM_PLOT_MODELS:
                            continue
                        inp, out, tot = _extract_token_counts(op.get("model_usage"))
                        _accumulate_model(
                            model_buckets,
                            model_id or "绘图方案模型",
                            "plot",
                            op.get("state") == "completed",
                            op.get("created_at"),
                            input_tokens=inp,
                            output_tokens=out,
                            total_tokens=tot,
                        )

            if db.execute("SELECT to_regclass('rag_answers')").fetchone()[0]:
                if durable_usage:
                    rag_answers_count = db.execute("SELECT count(*) FROM rag_answers").fetchone()[0]
                else:
                    for row in db.execute("SELECT record FROM rag_answers"):
                        rag_answers_count += 1
                        rag = json.loads(row[0])
                        rag_state = rag.get("state")
                        if rag_state not in {
                            "completed",
                            "insufficient_evidence",
                            "failed",
                            "interrupted",
                        }:
                            continue
                        inp, out, tot = _extract_token_counts(rag.get("model_usage"))
                        _accumulate_model(
                            model_buckets,
                            rag.get("model") or "",
                            "rag",
                            rag_state in {"completed", "insufficient_evidence"},
                            rag.get("created_at"),
                            input_tokens=inp,
                            output_tokens=out,
                            total_tokens=tot,
                        )

            if local_ready(db):
                local_tasks_count = db.execute(
                    "SELECT count(*) FROM local_assistant_tasks WHERE kind='automatic_title'"
                ).fetchone()[0]

    with identity.store.connect() as db:
        row = db.execute(
            "SELECT value FROM public.auth_meta WHERE key=%s", (translation_usage_key(user["id"]),)
        ).fetchone()
        if row:
            for model_id, entry in json.loads(row["value"]).items():
                _accumulate_model(
                    model_buckets,
                    model_id,
                    "translation",
                    True,
                    entry.get("last_used_at"),
                    input_tokens=entry.get("input_tokens"),
                    output_tokens=entry.get("output_tokens"),
                    total_tokens=entry.get("total_tokens"),
                    call_count=entry["calls"],
                    succeeded_count=entry["succeeded"],
                )

    # Include collaborative Paper Studio AI Assistant model calls & token usage
    try:
        with identity.store.connect() as db:
            if db.execute("SELECT to_regclass('paper_collab.audit') AS ok").fetchone()["ok"]:
                paper_ai_rows = db.execute(
                    """
                    SELECT detail, created_at
                    FROM paper_collab.audit
                    WHERE actor_id = %s AND action = 'paper_ai_turn'
                    """,
                    (user["id"],),
                ).fetchall()
                for prow in paper_ai_rows:
                    detail = prow["detail"] if isinstance(prow["detail"], dict) else {}
                    inp, out, tot = _extract_token_counts(detail)
                    _accumulate_model(
                        model_buckets,
                        str(detail.get("model") or ""),
                        "paper",
                        bool(detail.get("ok", True)),
                        _iso_utc(prow["created_at"]),
                        input_tokens=inp,
                        output_tokens=out,
                        total_tokens=tot,
                    )
                    simbad_queries += _as_nonneg_int(detail.get("simbad_queries")) or 0
                    ads_queries += _as_nonneg_int(detail.get("ads_queries")) or 0
    except Exception:
        pass

    models = [
        ModelUsageEntry(
            **{
                **item,
                "label": labels.get(item["model"], item["model"]),
            }
        )
        for item in sorted(
            model_buckets.values(),
            key=lambda v: (v["calls"], v["last_used_at"] or ""),
            reverse=True,
        )
    ]
    token_values = [m.total_tokens for m in models if m.total_tokens is not None]
    known_total_tokens = sum(token_values) if token_values else None
    total_calls = sum(m.calls for m in models)

    return ProfileSummary(
        account=account,
        total_model_calls=total_calls,
        distinct_models_count=len(models),
        known_total_tokens=known_total_tokens,
        models=models,
        workspace=WorkspaceUsageStats(
            conversations_count=conversations_count,
            turns_count=turns_count,
            completed_turns=completed_turns,
            failed_turns=failed_turns,
            projects_count=projects_count,
            snapshots_count=snapshots_count,
            workflows_count=workflows_count,
            knowledge_documents_count=knowledge_documents_count,
            plot_datasets_count=plot_datasets_count,
            plot_operations_count=plot_operations_count,
            rag_answers_count=rag_answers_count,
            local_tasks_count=local_tasks_count,
            simbad_queries=simbad_queries,
            ads_queries=ads_queries,
            gaia_queries=gaia_queries,
            used_bytes=used_bytes,
            budget_bytes=service.repository.settings.storage_bytes,
            storage_ready=storage_ready,
        ),
    )
