# Siderfolio / Firmament V2.7 实施记录（M1–M5）

- **参考方案**：[PROJECT_PLAN_V2.7.md](../../archive/PROJECT_PLAN_V2.7.md)
- **约束基线**：单 Agent 决策核心（不含多 Agent / Subagent / 角色委派）；完整保留历史 `/turns`、`/turns/stream` 与历史 `RunTrace` 兼容性；不覆盖已有工作区修改。
- **本机开发环境**：Windows Docker Desktop `astroagent-dev`（`http://127.0.0.1:5173`），独立库 `astroagent_dev`。

## 1. 数据库增量迁移（已授权执行）

- 在 `src/astroagent/agent_schema.py` 定义控制面最小调度索引表（`public.agent_run_queue`、`public.agent_schedule_index`，不含研究正文）与租户表（`agent_meta`、`agent_runs`、`agent_steps`、`agent_attempts`、`agent_events`、`agent_checkpoints`、`agent_controls`、`agent_approvals`、`agent_run_artifacts`、`agent_run_logs`、`workspace_files`、`workspace_file_versions`、`agent_schedules`、`agent_deliveries`）。
- 在 `src/astroagent/identity_cli.py` 新增 `install-v27 --expect-database ...`，在 `scripts/dev.ps1` 新增 `-Action InitV27`，并在 `postgres.py`、`projects.py`、`identity.py` 接入容量统计、活动任务删项保护与账号清理。
- 已在 `astroagent_dev` 执行 `.\scripts\dev.ps1 -Action InitV27`（控制面新建 + 2 个租户 schema 校验通过，保留既有数据）。

## 2. M1–M5 交付清单

### M1：持久化运行模型、实时过程流与可恢复 SSE
- **后端**：`agent_schemas.py`、`agent_run_store.py`（`RunEventBroker` 与 `map_legacy_trace_to_timeline`）、`agent_step_events.py`、`agent_runs.py`、`api/runs.py`，并在 `trace_schemas.py` / `trace_runtime.py` / `agent.py` 补充 `step_id` 与 `attempt` 关联。
- **前端**：`api/runs.ts`、`stores/agentRuns.ts`（按 `run_id` 隔离状态、`(run_id, seq)` 去重、断线重连先拉快照再续流、重生成保留已完成步骤）、`AgentRunTimeline.vue`、`RunDetailInspector.vue`，接入 `App.vue`、`ConversationSidebar.vue`、`ResultPanel.vue`、`TurnTracePanel.vue`。

### M2：4 模式 × 3 授权级别、结构化计划、策略闸门与中途插话
- **后端**：`agent_policy.py`（模式/授权/风险矩阵、自然语言禁令解析、受保护路径校验、`arguments_sha256`）、`agent_planner.py`（初始计划、计划修订标 `stale`、设置冻结审计）、`agent_runtime_hooks.py`（`ContextVar` 运行钩子、暂停/停止/插话队列、连续错误防循环）、`agent.py`（只读天文工具并行预取 + 幂等重试 + 工具分发）、`api/runs.py`（`POST /runs/{id}/approvals/{aid}`）。
- **前端**：`AgentApprovalCard.vue`、`AgentPlanPanel.vue`，以及 `App.vue` 中 `UiSelect` 模式/授权胶囊与活动任务插话修订。

### M3：托管项目/会话文件工作区与多语言隔离科研沙箱
- **后端**：`workspace_schemas.py`、`workspace_files.py`（规范目录、受保护路径、乐观锁 `expected_version` 409 冲突检测、不可变版本、双版本统一差异与恢复为新版本、会话工作区复制副本到项目）、`api/workspace.py`、`sandbox_schemas.py`、`sandbox_service.py`、`api/sandbox.py`、`agent_tool_schemas.py`（在 `tool_catalog.py` 注册 12 项 V2.7 工具，仅在 `agent`/`research`/`plan` 模式下注入）。
- **隔离沙箱镜像与执行器**：`containers/sandbox/Dockerfile`、`containers/sandbox/sandbox_worker.py`（非 root `65532:65532`、无网、只读根文件系统，集成 Python 3.12 / NumPy / SciPy / Matplotlib / Astropy / Pandas / nbformat / R / gcc / g++ / gfortran / CJK 字体）；扩展 `plot_executor_daemon.py` 与 `plot_executor_server.py` 提供 `/v1/sandbox/status` 与 `/v1/sandbox/runs/{uuid}`（`backend` 仍无 Docker socket）；更新 `compose.dev.yaml` 与 `scripts/dev.ps1`（新增 `-Action BuildSandbox`）。
- **前端**：`api/workspace.ts`、`api/sandbox.ts`、`WorkspaceFileTree.vue`、`SandboxTerminalPanel.vue`，接入 `ResultPanel.vue`（概览快捷入口 + `workspace`/`terminal` 视图）、`projectResources.ts`、`main.ts`、`ProjectResources.vue`。

### M4：进程内持久化 `AgentWorker`、租约围栏、检查点恢复与通知扩展
- **后端**：`agent_worker.py`（进程内 `ThreadPoolExecutor` + PostgreSQL `FOR UPDATE SKIP LOCKED` 认领 + 按账号公平并发上限 + 同会话写串行 + `lease_generation` 心跳围栏 + 启动过期租约恢复 + `waiting_job` 外部计算任务对账）、`agent_run_store.py`（带检查点中断运行自动重入队）、`agent_runs.py`（队列化、取消时联动外部计算任务并分别记录）、`workspace_alerts.py` 与 `api/workspace_preferences.py`（扩展 `agent_done` / `agent_failed` / `agent_approval` 无正文聚合提醒）、`main.py` 生命周期接入。
- **前端**：`App.vue` 活动任务区新增「补充当前任务」「排队下一条」「暂停」「恢复」与排队数量徽章；`ResearchAlerts.vue` 接入 3 项研究任务通知开关。

### M5：长期定时研究计划、时区/DST、增量去重与版本化溯源报告
- **后端**：`agent_schedule_schemas.py`、`agent_reports.py`（DOI / bibcode / arXiv / 星表增量去重、不可用数据源不推进游标且显式说明、写入 `results/report_vN.md` / `results/report.md` / `results/provenance.json` / `literature/references.bib` 与 `v(N)` vs `v(N-1)` 差异）、`agent_schedules.py`（IANA 时区与 DST 重复/跳过时刻处理、未来 3 次触发预览、Agent 提议默认未启用须显式确认并继承约束）、`agent_scheduler.py`（进程内轮询、单次停机补跑、归档/禁用重验与去重邮件通知）、`api/schedules.py`、`projects.py`（项目资源计数增加 `workspace_files` 与 `schedules`）。
- **前端**：`api/schedules.ts`、`ProjectSchedulesPanel.vue`（列表、确认启用、暂停/恢复、立即执行、交付历史与版本 diff 查看、新建弹窗含实时 3 次触发预览），接入 `projectResources.ts`、`ProjectResources.vue` 与 `AgentRunTimeline.vue`（草稿确认跳转条）。

## 3. 本机同步与运行校验

- OpenAPI 契约与前端类型已同步：[openapi.json](../../../frontend/openapi.json)、[generated.ts](../../../frontend/src/types/generated.ts)。
- 已构建多语言沙箱镜像 `astroagent-dev-sandbox:fb27c01bc2376104b799`（digest `sha256:e9ae07a2631a893fc76df0f1ffcf9c8accb04a1bb27332fa296adf5fff6de34c`）。
- 已执行 `.\scripts\dev.ps1 -Action Update`：增量重建 `plot-executor`（`astroagent-dev-plot-executor:7753dfb6049d96518da6`），其余镜像复用缓存；6 个开发容器（`postgres`、`backend`、`frontend`、`compute-worker`、`latex-compiler`、`plot-executor`）均为 `healthy`。
- 实时探活 `/v1/sandbox/status` 返回 `ready: true`，检出 Python 3.12.13、NumPy 2.2.6、SciPy 1.15.2、Matplotlib 3.10.3、Astropy 7.0.1、Pandas 2.2.3、nbformat 5.10.4、R 4.2.2、gcc/g++/gfortran 12.2.0。
- `backend` `StatReload` 与 `frontend` Vite HMR 日志无报错；对新增 7 个 V2.7 Vue 组件执行静态扫描，未发现原生 `<select>`、嵌套 `.ui-empty-card` 或独立刷新按钮。

## 4. 未验证项（待后续专项测试与验收）

按仓库规范，开发阶段未主动运行自动化测试套件，以下项留待明确安排验收时执行：
- 后端单测与代码检查：`python -m pytest -q`、`python -m ruff check src tests scripts`、`python -m ruff format --check src tests scripts`
- 前端检查与测试：`npm run typecheck`、`npm run lint`、`npm test`、`npm run test:browser`
- V2.7 端到端功能与视觉验收（`PROJECT_PLAN_V2.7.md` §13 A01–A13，含跨会话实时流、Plan 批准、审批/禁令拦截、中途插话、多语言沙箱实跑、版本冲突/恢复、服务重启恢复、定时 DST 与版本化报告比对，以及 6 套主题与窄屏视觉审查）。
