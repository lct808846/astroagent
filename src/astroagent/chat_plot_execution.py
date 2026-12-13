"""Execute standard research charts after an explicit request, never model code."""

import json
import re
from uuid import uuid4

from astroagent.errors import ServiceError
from astroagent.plot_data import from_snapshot
from astroagent.plot_schemas import (
    PlotCustomPlanRequest,
    PlotProposal,
    PlotRunRequest,
    TurnDatasetRequest,
)
from astroagent.schemas import GaiaQueryResult


def requests_chart(message):
    if re.search(
        r"不要|别画|先别|不出图|不绘图|怎么|如何|能否|能不能|只.{0,5}(?:脚本|方案)|[?？]|"
        r"\b(?:do not|don't|how|could|would|script only)\b",
        message,
        re.I,
    ):
        return False
    return bool(
        re.search(
            r"绘(?:图|制)|画.{0,14}图|出图|画一下|生成.{0,12}图|\b(?:plot|draw|chart)\b",
            message,
            re.I,
        )
    )


def chart_script(proposal):
    counts = {"histogram": 1, "scatter": 2, "line": 2, "errorbar": 3}
    if len(proposal.columns) != counts[proposal.chart]:
        raise ServiceError(
            422, "plot_column_count", "请给出对应的绘图列。误差棒图需要 X、Y 和 Y 误差列。"
        )
    if proposal.filters or proposal.engine != "python":
        raise ServiceError(
            422,
            "plot_template_unsupported",
            "对话直接绘图支持 Matplotlib 标准图。请先把筛选结果存成数据表；自定义脚本请用绘图工作台。",  # noqa: E501
        )
    config = {
        "columns": proposal.columns,
        "chart": proposal.chart,
        "title": proposal.title,
        "xlabel": proposal.axes.get("x", proposal.columns[0]),
        "ylabel": proposal.axes.get(
            "y", proposal.columns[1] if len(proposal.columns) > 1 else "Count"
        ),
        "invert_y": any(
            x in proposal.axes.get("y", "").lower() for x in ("反向", "反转", "invert", "reversed")
        ),
    }
    # All model-supplied strings are serialized as data, never interpreted as Python.
    return "config_json = " + repr(json.dumps(config, ensure_ascii=True)) + "\n" + _SCRIPT


_SCRIPT = """import csv
import json
import math
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
cfg = json.loads(config_json)
rows = []
with open('/input/data.csv', encoding='utf-8-sig', newline='') as source:
    for row in csv.DictReader(source):
        try:
            values = [float(row[col]) for col in cfg['columns']]
        except (ValueError, TypeError, KeyError):
            continue
        if all(map(math.isfinite, values)):
            rows.append(values)
if not rows:
    raise ValueError('No finite data in the selected columns')
data = list(zip(*rows))
fig, ax = plt.subplots(figsize=(9, 6), layout='constrained')
plt.rcParams['font.sans-serif'] = ['WenQuanYi Zen Hei', 'DejaVu Sans']
if cfg['chart'] == 'histogram':
    ax.hist(data[0], bins='auto')
elif cfg['chart'] == 'line':
    ax.plot(data[0], data[1])
elif cfg['chart'] == 'errorbar':
    ax.errorbar(data[0], data[1], yerr=data[2], fmt='o', ms=3)
else:
    ax.scatter(data[0], data[1], s=10, alpha=0.7)
ax.set_title(cfg['title'], parse_math=False)
ax.set_xlabel(cfg['xlabel'], parse_math=False)
ax.set_ylabel(cfg['ylabel'], parse_math=False)
if cfg['invert_y']:
    ax.invert_yaxis()
fig.savefig('/output/figure.png', dpi=180)
fig.savefig('/output/figure.pdf')
"""


class ChatPlotExecution:
    def __init__(self, service, conversation_id, turn_id, project_id, request):
        self.service = service
        self.conversation_id = conversation_id
        self.turn_id = turn_id
        self.project_id = project_id
        self.request = request
        self.receipt = None

    def __call__(self, proposal, results):
        if not requests_chart(self.request.message):
            return {"status": "not_executed", "message": "本轮没有明确要求出图。"}
        if self.receipt is not None:
            return self.receipt
        plot = self.service.plotting
        spec = proposal.model_dump(
            include={
                "engine",
                "chart",
                "title",
                "columns",
                "axes",
                "filters",
                "explanation",
                "warnings",
            }
        )
        spec["script"] = chart_script(proposal)
        data_id = self._dataset(proposal, results)
        plan = plot.save_proposal(
            self.project_id,
            str(uuid4()),
            PlotCustomPlanRequest(
                dataset_id=data_id,
                question=self.request.message[:4000],
                proposal=PlotProposal.model_validate(spec),
            ),
        )
        run = plot.run(
            self.project_id, str(uuid4()), PlotRunRequest(plan_id=plan["id"], confirm_execute=True)
        )
        self.receipt = {
            "status": run["state"],
            "title": proposal.title,
            "url": f"/conversations/{self.conversation_id}?result=plot&plot_run={run['id']}",
            "message": run.get("error") or "以运行状态为准，请给出查看链接。",
        }
        return self.receipt

    def _dataset(self, proposal, results):
        plot = self.service.plotting
        kind = proposal.data_source_kind
        identifier = str(uuid4())
        if kind == "project_table":
            tables = self.service.tables
            visible = tables.list_tables_for_agent(
                self.project_id, conversation_id=self.conversation_id
            )
            if proposal.dataset_id not in {row["dataset_id"] for row in visible["tables"]}:
                raise ServiceError(
                    404, "plot_dataset_not_found", "找不到当前对话可用的绘图数据表。"
                )
            return tables.send_to_plot(self.project_id, proposal.dataset_id).plot_dataset.id
        if kind == "project_dataset" and proposal.dataset_id:
            return proposal.dataset_id
        if kind == "history_turn_gaia" and proposal.source_turn_id:
            source = TurnDatasetRequest(
                conversation_id=self.conversation_id,
                turn_id=proposal.source_turn_id,
                query_index=proposal.gaia_query_index,
            )
            return plot.turn(self.project_id, identifier, source)["id"]
        if kind == "current_turn_gaia":
            snapshot = {
                "id": identifier,
                "turn_id": self.turn_id,
                "name": "Gaia DR3",
                "response": {
                    "gaia_results": [
                        r.model_dump(mode="json") for r in results if isinstance(r, GaiaQueryResult)
                    ]
                },
            }
            info, data, raw = from_snapshot(
                identifier, self.project_id, snapshot, proposal.gaia_query_index
            )
            return plot.store.save_dataset(info, data, raw)["id"]
        if kind == "attachment_csv":
            matches = [
                item
                for item in self.request.attachments
                if item.filename == proposal.attachment_filename
                and not item.truncated
                and item.filename.lower().endswith((".csv", ".tsv"))
            ]
            if len(matches) == 1:
                att = matches[0]
                return plot.upload(self.project_id, identifier, att.filename, att.text.encode())[
                    "id"
                ]
        raise ServiceError(
            422, "plot_source_missing", "请指定可用的数据表、Gaia 查询结果或完整的 CSV/TSV 附件。"
        )
