"""Render authorized catalog selections directly into a private chat run artifact."""

import hashlib
import re
from io import BytesIO
from threading import Lock

from astroagent.catalog_analysis import catalog_plot
from astroagent.catalog_schemas import CatalogQueryInput
from astroagent.catalog_service import resolve_query
from astroagent.errors import ServiceError

_RENDER_LOCK = Lock()


def requests_catalog_plot(message: str) -> bool:
    """A non-statistical chart tool request implies execution, except explicit opt-outs."""
    return not bool(
        re.search(
            r"(?:不要|不需要|暂不|先别|只需解释如何|仅解释如何|如何|怎么)\s*(?:直接)?"
            r"(?:绘(?:制|图)|画(?:图|出来)|出图|可视化|生成.{0,8}图)"
            r"|(?:只|仅)(?:需要|提供|给出)?(?:绘图|画图)?(?:方法|思路|脚本|代码)"
            r"|\b(?:do not|don't|how to)\s+(?:plot|draw|chart|visualize)\b"
            r"|\b(?:script|code|explanation) only\b",
            message,
            re.I,
        )
    )


def render_catalog_plot(detail, options, data) -> bytes:
    """Trusted fixed-template rendering; no user/model strings become executable code."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    if not data.samples or not data.x or (options.kind != "hist" and not data.y):
        raise ServiceError(422, "catalog_plot_empty", "所选数据没有可绘制的有效数值。")
    if options.kind == "sky":
        x, y = detail.data.coordinates.longitude, detail.data.coordinates.latitude
    else:
        x, y = options.x, options.y
    cols = {column.name: column for column in detail.data.columns}

    def label(key):
        unit = cols[key].unit if key in cols else None
        return f"{key} ({unit})" if unit else str(key)

    with _RENDER_LOCK:
        figure = Figure(figsize=(8.8, 5.8), layout="constrained", facecolor="white")
        FigureCanvasAgg(figure)
        ax = figure.subplots()
        if options.kind == "hist":
            ax.hist(data.x, bins="auto", color="#315779", edgecolor="white", linewidth=0.4)
        elif options.kind == "density":
            bins = ax.hexbin(data.x, data.y, gridsize=40, mincnt=1, cmap="viridis")
            figure.colorbar(bins, ax=ax, label="Count")
        else:
            ax.scatter(data.x, data.y, s=10, alpha=0.72, color="#315779", linewidths=0)
        if options.kind == "cmd":
            ax.invert_yaxis()
        ax.set_xlabel(label(x), parse_math=False)
        ax.set_ylabel("Count" if options.kind == "hist" else label(y), parse_math=False)
        ax.set_title(f"{detail.entry.key}  |  n = {data.samples}", parse_math=False)
        ax.grid(alpha=0.17)
        out = BytesIO()
        figure.savefig(out, format="png", dpi=180)
        return out.getvalue()


def execute_catalog_chat_plot(agent, arguments, publish):
    """Compute and publish only the actual figure; never send data points to the model."""
    ref = arguments.reference
    with agent.store.access(agent.user, "agent_catalog_plot") as db:
        if not ref and arguments.search:
            ref = agent.resolve_name(db, arguments.search)
        if not ref:
            raise ServiceError(422, "catalog_plot_missing", "请先确定唯一的星表及其版本。")
        detail = agent.store.detail(db, agent.user, ref.catalog_id, ref.version)
        if detail.entry.asset_type != "catalog" or not detail.entry.policy.allow_model_summary:
            raise ServiceError(
                403, "catalog_plot_denied", "该星表未允许模型使用统计摘要，未生成图表。"
            )
        options = arguments.statistics
        if not options or options.kind == "stats":
            raise ServiceError(422, "catalog_plot_missing", "请指定图表类型及字段。")
        if arguments.statement:
            selection = resolve_query(detail, CatalogQueryInput(statement=arguments.statement))
        elif arguments.query is not None:
            selection = arguments.query
        else:
            selection = options.selection
        if arguments.statement or arguments.query is not None:
            updates = {}
            for field in options.selection.model_fields_set:
                value = getattr(options.selection, field)
                if field == "row_limit" and field in selection.model_fields_set:
                    value = min(value, selection.row_limit)
                elif field in selection.model_fields_set and getattr(selection, field) != value:
                    raise ServiceError(
                        422,
                        "catalog_plot_selection_conflict",
                        "绘图筛选与查询筛选不一致，请统一条件。",
                    )
                updates[field] = value
            selection = selection.model_copy(update=updates)
        # The same row filter/limit applies as in the interactive catalog plot.
        # In particular the statistics.selection supplied by the chat tool is not discarded.
        options = options.model_copy(update={"selection": selection})
        data = catalog_plot(db, detail, options)
        agent.store.audit(db, agent.user, ref.catalog_id, ref.version, "agent_catalog_plot", "ok")
    raw = render_catalog_plot(detail, options, data)
    fingerprint = hashlib.sha256(
        f"{ref.catalog_id}:{ref.version}:{options.model_dump_json()}".encode()
    ).hexdigest()[:12]
    name = f"catalog-{options.kind}-{fingerprint}.png"
    allow_download = detail.entry.policy.allow_download
    preview = publish(name, raw, ref, allow_download)
    if not preview:
        raise ServiceError(503, "catalog_plot_artifact_unavailable", "图像未能保存到本次对话。")
    return {
        "status": "completed",
        "chart": options.kind,
        "catalog": detail.entry.name,
        "version": ref.version,
        "samples": data.samples,
        "total_matching_rows": data.total_rows,
        "preview_url": preview,
        **({"download_url": f"{preview}?download=1"} if allow_download else {}),
        "message": (
            "图表已生成并随本轮回答展示。请用自然简短的文字说明图表、实际有效点数和来源；"
            "不要输出执行参数、准备卡片或要求用户再次执行。"
        ),
    }, ref
