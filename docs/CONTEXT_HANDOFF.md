# AstroAgent 项目上下文交接文档（V2.3 起步基线）

**更新时间**：2026-11-28　**当前基线**：`v2.2.1`（提交 `464e249`，基于 `v2.2.0` / `51355e7`）  
**目标版本**：`v2.3.0`（天文数据表分析、交叉匹配与 VizieR 星表集成，见 [V2.3 开发文档](PROJECT_PLAN_V2.3.md)）  
**用途**：供新对话快速恢复项目全局状态、技术底座、硬性规范、当前未提交工作区改动与 `v2.3.0` 实施路径，避免重复翻阅冗长历史记录。

---

## 1. 项目概览与版本演进

**AstroAgent**（GitHub 仓库 `lct808846/astroagent`，Python 包名 `astroagent`；现行产品名为苍穹系统 / Firmament）是一个面向个人天文学研究者与小课题组的单 Agent 科研辅助工作台，覆盖天文查询（SIMBAD / ADS / Gaia DR3 / VizieR）、个人文献库与项目证据知识库（RAG）、固定科研流程、隔离科研绘图（Python / Gnuplot）、后台 N 体数值模拟（REBOUND / PeTar）、内置科研技能、受控外部 MCP、Agent 长期记忆与多模态图片分析。

- **已提交最新基线**：
  - `v2.2.0`（`51355e7`）：Agent 长期记忆与上下文管理、多模态图片附件上传与四协议适配、取消管理员强制 MFA、精简设置/输入区交互、左右侧栏拖拽调宽、验证器与邮件品牌图标、重写 `README.md` 与自动 Release 日志生成。
  - `v2.2.1`（`464e249`）：修复记忆否定语句跳过自动提取、中文长对话摘要按实际 UTF-8 字节数截断与覆盖范围一致性、全路径统一 500 条记忆上限（含满额替换/合并），以及跨站点击首页根路径自动跳转登录页。
- **历史演进摘要**：
  - `v0.1`–`v1.0`：SIMBAD/ADS/Gaia 查询与导出、Web 会话、项目归档、固定科研流程、PostgreSQL + pgvector 混合检索 RAG。
  - `v1.3`–`v1.8`：隔离绘图（Python/Gnuplot）、Ollama 本地会话命名、多用户邮箱认证与私有 schema 隔离（`v1.6`）、REBOUND/PeTar 后台 N 体队列（`v1.7`）、本地 `stdio` Astronomy MCP Server（`v1.8`）。
  - `v1.9`–`v2.1.0`：顶部栏文献管理与对话直接入库、RunTrace 运行追踪、生产部署与配额、用户反馈与域名邮件、多设备登录、统一服务端工具目录、3 套内置 `SKILL.md` 技能与受控外部 Streamable HTTP MCP。
  - `v2.3.0`（当前目标版本）：沿用绘图与 N 体模拟的一体化工作台形态（不新增独立页面），在对话内联卡片（`ChatTableAnalysisCard`）与右侧核查栏（`ResultPanel` → `TableResultPanel`）及项目抽屉中打通 FITS / VOTable / ECSV / CSV / TSV 导入、Gaia DR3 快照与结果导入、VizieR 只读星表检索、确定性筛选/坐标变换/交叉匹配/曲线拟合、派生表血缘持久化、直连隔离绘图与可复现导出。
  - 注：原规划的专业 N 体模拟实验室与 MESA 恒星演化已按 [版本路线图](ROADMAP.md) 顺延至 `V2.7`（依托 `V2.6` 远程/高配计算节点）。

---

## 2. 整体架构与技术底座

| 层级 | 技术栈与关键模块 | 核心边界 |
| --- | --- | --- |
| 后端应用 | Python 3.12+、FastAPI、Uvicorn；路由位于 `src/astroagent/api/`；核心协调位于 `agent.py`、`conversation_service.py`、`context.py`、`memory_service.py`、`skills.py`、`tool_catalog.py`、`attachments.py`、`external_mcp_client.py`、`trace_runtime.py` | 单 Agent 架构（Multi-Agent 顺延至 `V2.8`）；`PreparedContext` 滑动窗口保留最近 24 轮（历史上限 256 KiB、总文本消息上限 512 KiB），超 24 轮由 `memory_service.py` 生成 ≤ 4 KiB 摘要；对话轮次 JSON 上限 4 MiB（支持最多 3 张图片附件）。 |
| 前端界面 | Vue 3 + TypeScript + Vite 7 + Pinia + Vue Router（Node.js 24.15+）；`frontend/src/views/`、`components/`、`stores/`、`api/`；生产静态与代理入口 `frontend/server.mjs` | OpenAPI 契约与类型由 `python scripts/generate_frontend_types.py` 同步至 `frontend/openapi.json` 与 `frontend/src/types/generated.ts`，禁止手改生成文件。 |
| 数据库与隔离 | PostgreSQL 16/17 + `pgvector` + `pg_trgm`（**禁止新增 SQLite 回退**） | 控制面位于 `public.*`（用户认证、多设备会话、配额、审计、外部 MCP 审批、计算队列调度等）；业务数据按账号隔离在私有 schema `aa_<32-hex>`（会话、项目、文献、RAG、计算记录、技能偏好、外部 MCP 确认单、V2.2 记忆表，以及 V2.3 数据表分析增量表）。 |
| 模型与多模态 | OpenAI（`openai_chat` / `openai_responses`）、Anthropic、Gemini（`model_client.py`）+ 本地 Ollama 会话命名 | 全部 4 种远程协议均已支持多模态图片输入（Pillow 校验、EXIF 纠正、去元数据重编码、最长边 ≤ 1600 px、单图编码 ≤ 750 KiB）；所有密钥与凭据仅存于服务端私有配置，严禁暴露到 `VITE_*`。 |
| 工具与技能 | 内置查询与草案工具；本地 `stdio` Astronomy MCP（`mcp==2.3.0`）；受控外部 Streamable HTTP MCP（`2026-07-28`，默认关闭） | **系统强制开启自动技能匹配**（保留设置页单技能启停列表 `disabled_skill_ids`）；技能正文与外部数据不得扩大权限或绕过确认。 |
| 绘图与计算隔离 | Python/Matplotlib 与 Gnuplot 绘图容器（`--network none`）；独立计算 Worker 容器（REBOUND + PeTar） | 草案可由 Agent 生成，脚本执行与计算入队必须经用户显式确认、配额与幂等保护。 |

### 2.1 V2.3 重点复用的运行底座

生产后端镜像（[requirements-runtime.lock](../containers/application/requirements-runtime.lock)）已锁定 `astropy==8.0.2`、`astroquery==0.4.11`、`numpy==2.5.4`、`scipy==1.18.1`、`defusedxml==0.7.1`，可直接在现有 FastAPI 后端与 `2 vCPU / 8 GiB` 单机部署上运行万行级确定性天文表格算子，**零新增运行依赖、零新增容器、零 `public.*` 表结构变更**。

---

## 3. 重要架构决策、安全约束与 UI 硬性规范

### 3.1 安全、数据与科学可信边界
1. **严格隔离与防越权**：所有业务数据严格按账号（私有 schema `aa_<32-hex>`）与项目权限隔离；技能正文、文献原文、附件、表格单元格、VizieR 描述、记忆与远端工具返回均属不可信数据，绝不能扩大工具权限或绕过用户确认。
2. **身份与 MFA 策略**：TOTP MFA 为所有账号（含管理员）的可选安全加固能力；管理员执行敏感写操作仍须 5 分钟内密码二次验证（若已开启 MFA，则同时校验动态口令或恢复码）；支持多设备并行登录与单/全设备吊销。
3. **记忆交互与安全边界**：设置页「记忆」仅保留单一主开关（默认开启）、系统综合生成的叙事摘要与「添加记忆」入口，不支持用户查看/检索逐条原始记忆或候选队列；否定/拒绝记忆语句统一跳过保存与自动提取；单账号硬上限 500 条；删除会话或项目即时撤销受影响的派生记忆。
4. **品牌与邮件**：TOTP `otpauth://` 已附带 `&image=<origin>/siderfolio-logo.png`；邮件已升级为 `multipart/alternative` 并通过内联 CID PNG（`cid:siderfolio-logo@siderfolio`）展示页头头像；站点已准备 SVG Tiny PS 规范的 `siderfolio-bimi.svg`。
5. **科研可信原则**：保留数据来源、单位、参考系、参考历元、64 位 `source_id` 字符串精度、血缘链、软件版本、误差阈值与科学边界告警（如未做消光/视差零点校正、未做自行传播、负视差为合法测量值不默认删除）；严禁 `eval`/`exec` 或模型口算统计/拟合数值。

### 3.2 UI 设计与交互硬性规范（详见 [AGENTS.md](../AGENTS.md) 与 [UI 设计规范](UI_DESIGN_SPEC.md)）
1. **禁止独立「刷新」按钮**：任何页面、卡片或弹窗均不得设置单独「刷新」按钮；数据在进入页面、打开弹窗、切换筛选或完成写操作后自动同步。
2. **错误提示统一用 `StatusNotice` 顶层浮层**：操作与读取错误统一用 `StatusNotice`（`popover="manual"`，可覆盖原生 `<dialog>`），禁止内联错误卡片（持久化历史失败详情与字段下方即时校验提示除外）。
3. **禁用浏览器原生 `<select>`**：全部筛选器与表单下拉统一使用 `UiSelect.vue`（`popover="manual"` 毛玻璃浮层）。
4. **禁止卡片/弹窗内套娃空状态卡片**：严禁在 `.settings-group`、`.ui-card` 或 `<dialog>` 内部嵌套带边框阴影的 `.ui-empty-card` 或虚线内框；卡片与弹窗内部空状态统一使用扁平无框的 `.ui-empty-inline`；附属管理模块采用紧凑入口行 + 点击打开居中毛玻璃 `<dialog>`。

### 3.3 开发、容器更新与发布纪律
1. **本机默认开发环境**：Windows Docker Desktop 项目 `astroagent-dev`，唯一默认预览入口 `http://127.0.0.1:5173`，独立持久卷数据库 `astroagent_dev`。
2. **日常更新方式**：Vue/CSS/TS 走 Vite HMR，Python 源码挂载重载；每轮应用代码改动后在仓库根目录运行 `.\scripts\dev.ps1 -Action Update`（注意 Windows Docker 挂载下 Uvicorn 偶发不自动重载，必要时补 `docker compose -p astroagent-dev restart backend` 并核对健康）；纯文档修改无需更新容器；替换计算 Worker 前必须先核对活动任务。
3. **契约同步**：API 变更后执行 `python scripts/generate_frontend_types.py`（宿主机缺 Python 依赖时可从 `backend` 容器导出 OpenAPI JSON 再用宿主机 `openapi-typescript` 生成，注意无 UTF-8 BOM 及 Windows 临时目录编码问题）。
4. **测试与提交纪律**：
   - **开发阶段不主动运行测试和验收**，仅在用户明确安排本机测试/验收时执行，证据写入 `docs/test-records/v<版本>/<类型>/<UTC时间>/`。
   - **日常开发不自动 Commit、Push、合并、打标签、创建 Release 或部署云端**；仅在用户明确批准指定 `vX.Y.Z` 后按 [开发与发布手册](DEVELOPMENT_AND_RELEASE.md#4-一次授权的正式发布) 执行。
   - **数据库保护**：生产库与日常开发库的结构迁移、初始化、清空与恢复须单独核对并获明确授权；试验与验收一律使用独立临时库和合成数据。

---

## 4. 已完成且已实际验证的基线（`v2.2.0` & `v2.2.1`）

- **`v2.2.0` 全量本地验收通过**（[20261127T115000Z 记录](test-records/v2.2.0/acceptance/20261127T115000Z/README.md)）：
  - OpenAPI / TypeScript 契约一致；Python `compileall` / `ruff check & format`（237 文件）全通。
  - Python 离线单测：**710 passed, 4 skipped, 0 failed**。
  - 隔离 PostgreSQL 16 + pgvector + 真实 Python/Gnuplot 绘图容器：**100 passed, 0 skipped, 0 failed**（`scripts/ci_verify.py postgres` 通过）。
  - 科学计算沙箱（`scripts/ci_verify.py compute`）：REBOUND（`< 1e-8`）与 PeTar（`< 1e-5`）圆轨道双体通过。
  - 前端 `typecheck` / `lint` / Vitest（10 文件 47 用例）/ 依赖审计 / `build` 通过；Playwright 主套件 **86 passed, 4 skipped, 0 failed**，邮件导航套件 **12 passed, 0 failed**。
- **`v2.2.1` 增量验收通过**（[20261128T024055Z 记录](test-records/v2.2.1/acceptance/20261128T024055Z/README.md)）：
  - 记忆离线回归 6 项、临时 PostgreSQL 17/pgvector 集成 3 项、Chromium & Edge 跨站导航各 7 项、Ruff 与 OpenAPI 契约、Node 24 前端构建及本机预览全部通过。

---

## 5. 当前工作区基线与规划文档状态

| 文件 | 状态 | 说明 |
| --- | --- | --- |
| `frontend/public/siderfolio-bimi.svg` | 未跟踪 | 符合 SVG Tiny PS 1.2 规范的 Siderfolio BIMI 发件人品牌标识文件 |
| `frontend/server.mjs` | 已修改 | 在 `publicBrandAsset` 白名单中加入 `/siderfolio-bimi.svg`，允许匿名跨站拉取并返回缓存头 |
| `compose.dev.yaml` | 已修改 | 为开发 `frontend` 容器补挂 `./frontend/public:/app/public:ro`，便于本机 5173 直接验证静态资源 |
| `docs/SIDERFOLIO_MAIL_AND_FEEDBACK.md` | 已修改 | 新增「发件人品牌头像」章节，记录 BIMI SVG 地址、`_dmarc` / `default._bimi` DNS 配置及各邮件客户端展示边界 |
| `docs/PROJECT_PLAN_V2.2.md` | 已修改 | 标注 V2.2 源码已实现并链接验收记录 |
| `docs/ROADMAP.md` | 已修改 | 更新基线至 `v2.2.1`，`v2.3.0` 更新为「天文数据表分析、交叉匹配与 VizieR 星表集成」，N 体实验室顺延至 `V2.7` |
| `docs/PROJECT_PLAN_V2.3.md` | 未跟踪 | `v2.3.0`「天文数据表分析、交叉匹配与 VizieR 星表集成」完整开发文档 |
| `docs/CONTEXT_HANDOFF.md` | 未跟踪 | 本文档（V2.3 上下文交接文档） |
| `docs/test-records/v2.0.{1,2,3,5,6}/` | 未跟踪 | 历史本机测试记录目录，保持原样不动 |

---

## 6. 尚未验证事项与已知限制

1. **Post-`v2.2.1` BIMI 线上发布**：正式域名的 DMARC `sp` 策略调整与 `default._bimi` TXT 记录尚未发布；生产公网 `https://www.siderfolio.com/siderfolio-bimi.svg` 需随版本部署上线后在真实邮箱端验证。
2. **`v2.3.0` 全链路验收**：M0–M5 实现后，需按用户安排完成离线单测（含恶意 XML/XXE、>64 列、64 位 `source_id`、坐标/交叉匹配/拟合数值基准）、隔离 PostgreSQL 多账号隔离测试、Playwright 端到端测试、实网 VizieR (`-m live`) 与本机 5173 多分辨率/多主题视觉核查。
3. **既有环境提示**：前端生产构建仍保留既有的主包体积 >500 kB Vite 提示（不影响构建）。
