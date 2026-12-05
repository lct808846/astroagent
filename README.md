<div align="center">
  <img src="frontend/public/siderfolio-logo.png" alt="Siderfolio Logo" width="88" height="88" />
  <h1>Siderfolio</h1>
  <p><strong>面向天文学研究者与高校课程实验的 AI 辅助科研工作台</strong></p>
  <p>
    依托单位：<strong>大理大学天文与信息研究院</strong>（<a href="https://www.dali.edu.cn/twy/">Institute of Astronomy and Information, Dali University</a>）
  </p>
  <p>
    平台首页：<a href="https://www.siderfolio.com/">https://www.siderfolio.com/</a> ·
    在线登录：<a href="https://www.siderfolio.com/login">https://www.siderfolio.com/login</a>
  </p>
  <p>
    天文星表与 FITS 图像 · 科研项目与文献 · LaTeX 论文协作 · 科研绘图与 N 体模拟
  </p>
</div>

---

## 项目简介

**Siderfolio** 是一套面向个人天文学研究者与小型科研课题组的全栈 AI 科研工作台，围绕「**真实数据源优先、物理单位明确、过程可核查、结果可复现、多账号严格隔离**」的原则构建。

研究者可以在同一工作台内以自然语言完成天体识别与视场检索、天文文献调研与归档、基于个人 PDF/Markdown 资料的带引文问答、可审阅脚本的隔离科研绘图，以及基于 **REBOUND** / **PeTar** 的小规模 N 体数值实验；所有外部查询与计算均保留完整条件、坐标系、单位、来源链接与运行追踪，并支持单轮数据打包与项目级归档备份。

---

## 2.5 版本亮点

当前稳定版：[v2.5.1](https://github.com/lct808846/siderfolio/releases/tag/v2.5.1) · [更新说明](docs/releases/v2.5.1.md)

- **天文数据库**：在星表工作台按天区或观测条件筛选数据，支持跨表筛选、位置交叉匹配、交互式二维／三维绘图与导出。独立 FITS 图像库支持足迹、缩略图、裁切和原始文件下载。
- **科研项目与文献**：按项目整理会话、数据表与分析结果；文献可手动录入，也可按 DOI 或 ADS bibcode 导入。
- **论文工作台**：从内置模板或 ZIP 创建 LaTeX 论文，管理源文件、版本、批注与协作成员，在独立编译容器中生成 PDF 并查看诊断。
- **账号与数据**：公开首页和工作台支持中英文；邀请注册经邮箱验证和管理员审核，已有账号仍可按原方式登录。个人数据可在设置中下载。
- **2.5.1 补丁**：修复滚动时模型选择、会话和项目菜单偶发失去交互的问题。

---

## 2.5 界面截图

首页来自公开站点；工作台截图来自 2.5.1 本地演示环境。图中的账户、项目和查询结果均为演示内容，**不是实际观测数据**。

### 公开首页

了解平台、查看课程案例，或进入科研工作台。

![Siderfolio 2.5 公开首页：平台介绍与课程案例入口](docs/assets/screenshots/v2.5/home.jpg)

### 查询工作台

从示例卡片填入问题，切换科研项目、星表查询与论文协作入口。

![Siderfolio 2.5 查询工作台：示例问题、项目栏和科研工具入口](docs/assets/screenshots/v2.5/workbench.jpg)

<details>
<summary>查看更多：Gaia 结果、N 体实验与 LaTeX 论文协作</summary>

### Gaia DR3 查询结果

结果面板集中显示坐标、检索半径、样本统计、数据表与导出入口。

![Gaia DR3 演示结果面板：检索条件、样本统计与数据表](docs/assets/screenshots/v2.5/gaia-results.jpg)

### N 体数值实验

首页的层级三体案例会预填质量、位置、速度和采样参数。核对后再提交任务；截图显示的是参数确认阶段。

![N 体参数确认界面：层级三体案例与 PeTar 模拟引擎](docs/assets/screenshots/v2.5/nbody.jpg)

### LaTeX 论文协作

从 A&A 或中文 XeLaTeX 模板开始，也可导入已有 LaTeX 项目 ZIP。

![LaTeX 论文协作首页：A&A、中文 XeLaTeX 模板和 ZIP 导入](docs/assets/screenshots/v2.5/papers.jpg)

</details>

---

## 核心能力

| 模块 | 能力说明 |
| --- | --- |
| **天文数据库查询** | 接入 **SIMBAD**（主站自动故障转移至哈佛镜像）、**NASA ADS**（精确检索式、分页与被引排序）与 **ESA Gaia DR3**（固定 `gaiadr3.gaia_source` TAP 查询、质量筛选与基础样本统计）；所有结果保留原始单位、历元、截断状态与来源链接，严禁模型凭记忆伪造测量值或论文。 |
| **科研项目、快照与固定流程** | 按课题组织会话、命名快照、单工具可复现重跑与双快照交集对比；内置「Gaia 视场候选源」「ADS 摘要证据表」固定科研流程，支持项目 ZIP 完整归档与校验恢复。 |
| **项目星表分析** | 支持导入 FITS 表、VOTable、ECSV、CSV 和 TSV，或将 Gaia DR3 与 VizieR 查询结果存入项目。提供坐标变换、球面交叉匹配、统计、筛选与拟合，派生结果保留数据来源并可用于隔离绘图。 |
| **个人文献库与项目 RAG 知识库** | 支持对话内显式授权幂等入库与手动整理个人 ADS 文献；项目知识库支持导入 PDF / Markdown 原文，基于 PostgreSQL 词法检索与 `pgvector` 本地嵌入混合检索，先预览原文证据段并经用户确认后再生成带页/行引文的回答。 |
| **FITS 图像库** | 按天区和观测条件检索 FITS 图像，查看足迹和缩略图，按需裁切或下载原始文件。 |
| **LaTeX 论文协作** | 从内置模板或 ZIP 创建论文，管理源码、版本与批注，在独立 XeLaTeX 编译容器生成 PDF。 |
| **隔离科研绘图与 N 体模拟** | 对话内生成可审阅的 **Python (Matplotlib)** / **Gnuplot** 绘图方案与 **REBOUND** / **PeTar** N 体初始条件草案；用户确认后在无网络、只读根文件系统、受限资源的独立容器中执行并归档高分辨率图表与轨道数据。 |
| **多模态附件分析** | 支持上传 PDF、DOCX、TXT/Markdown、CSV/TSV、JSON 及 PNG/JPG/WebP/GIF 图片附件，后端离线解析文本并对图片执行校验、去元数据重编码与分辨率收敛后传入多模态模型。 |
| **科研技能、MCP 与长期记忆** | 内置 `SKILL.md` 科研技能并按统一服务端工具目录渐进披露；支持本地 `stdio` Astronomy MCP 及默认关闭的受控外部 Streamable HTTP MCP（管理员逐项审批只读工具并锁定摘要，用户逐轮确认外发字段）；支持跨会话长期记忆、>24 轮长对话摘要压缩与脱敏运行追踪（RunTrace）。 |
| **多账号安全与运维管理** | 邮箱注册激活、Argon2id 口令哈希、CSRF 与同源防护、可选 TOTP 双因素认证、多设备登录管理与异地提醒、按账号用量配额与后台审计日志、站内用户反馈与域名邮件通知。 |

---

## 系统架构

Siderfolio 采用**前后端分离 + 单 Agent 服务端编排 + PostgreSQL 双层多租户隔离 + 无网隔离计算沙箱**架构：

```mermaid
flowchart TB
    User["浏览器（桌面端 / 移动端）"] --> Ingress["Caddy HTTPS / 前端静态与同源代理（Node.js）"]

    subgraph App["FastAPI 后端应用（单 Agent 编排层）"]
        Auth["身份认证 · 会话 · 配额 · 审计"]
        Conv["会话服务 · 上下文预算管理 · RunTrace"]
        Agent["单 Agent 引擎 · SKILL.md 技能路由 · 统一工具目录"]
        MemRag["长期记忆服务 · 个人文献库 · 项目 RAG 混合检索"]
        Attach["离线附件解析与图片安全净化"]
    end

    Ingress --> Auth
    Auth --> Conv
    Conv --> Agent
    Conv --> MemRag
    Conv --> Attach

    subgraph Data["数据与向量存储（PostgreSQL 16 + pgvector + pg_trgm）"]
        PublicSchema["控制面 public.*（账号 / 会话 / 配额 / 审计 / MCP 审批）"]
        TenantSchema["租户私有 schema aa_<hex>（会话 / 项目 / 文献 / RAG / 记忆 / 快照）"]
    end

    Auth --> PublicSchema
    Conv --> TenantSchema
    MemRag --> TenantSchema

    subgraph Ext["外部模型与科研服务"]
        LLM["多模型适配（OpenAI / DeepSeek / Anthropic / Gemini）"]
        Astro["SIMBAD · NASA ADS · ESA Gaia DR3 TAP · CDS VizieR TAP"]
        MCP["本地 stdio Astronomy MCP / 受控外部 Streamable HTTP MCP"]
    end

    Agent --> LLM
    Agent --> Astro
    Agent --> MCP

    subgraph Sandbox["隔离执行与本地推理环境"]
        PlotExec["独立绘图执行器 → 无网只读 Python / Gnuplot 容器"]
        Compute["后台计算 Worker → REBOUND / PeTar 隔离容器"]
        LocalAI["本地轻量模型（Ollama 会话命名 / 本地多语言 MiniLM 嵌入）"]
    end

    Agent --> PlotExec
    Agent --> Compute
    MemRag --> LocalAI
    Conv --> LocalAI
```

### 核心架构边界

- **严格多租户隔离**：系统控制面（账号、设备会话、配额、模型配置、审计与外部 MCP 注册表）与业务数据分离；每位注册用户的会话、项目、文献、知识库、绘图记录、计算任务与长期记忆均存储在独立的 PostgreSQL 私有 schema（`aa_<32-hex>`）中。
- **不可信数据与执行隔离**：工具返回、文献原文、附件内容与长期记忆一律按不可信参考数据处理，无法扩大账号/项目权限或绕过用户确认；任何科研绘图脚本、N 体数值模拟与外部 MCP 外发查询均须经用户显式确认后在受限边界内执行。
- **单一契约源**：后端 FastAPI OpenAPI 规范自动生成前端 TypeScript 类型定义，保证前后端接口与数据结构严格一致。

---

## 技术栈

| 层级 | 技术与组件 |
| --- | --- |
| **前端界面** | Vue 3、TypeScript、Vite 7、Pinia、Vue Router、KaTeX、marked + DOMPurify、`popover="manual"` 顶层毛玻璃交互体系 |
| **后端服务** | Python 3.12+、FastAPI、Uvicorn、Pydantic v2、psycopg 3、LangChain Core / OpenAI / Anthropic / Gemini 多协议模型适配 |
| **数据库与检索** | PostgreSQL 16、`pgvector`（语义向量检索）、`pg_trgm`（中英文词法检索）、`sentence-transformers`（本地多语言嵌入） |
| **天文与科学计算** | `astroquery`、`astropy`、`defusedxml`（严格 VOTable 解析）、NumPy、Matplotlib、Gnuplot、REBOUND、PeTar、Pillow、`pypdf` |
| **工具协议与扩展** | `mcp`（Model Context Protocol，支持本地 `stdio` 与受控外部 Streamable HTTP）、内置 `SKILL.md` 技能规范 |
| **认证与安全** | Argon2id（`argon2-cffi`）、Fernet 对称加密（`cryptography`）、TOTP MFA、CSRF 双重防护、出站 DNS/IP 校验 |
| **容器与部署** | Docker Compose、Docker Buildx Bake、Caddy（自动 HTTPS 与边缘头透传）、Rootless 隔离绘图执行器、GitHub Actions CI/CD + GHCR |
| **测试与质量保障** | Pytest、Ruff、Vitest、ESLint、`vue-tsc`、Playwright（Chromium / Edge 端到端）、REBOUND/PeTar 数值回归校验 |

---

## 目录结构

```text
siderfolio/
├── src/astroagent/              # FastAPI 后端源码
│   ├── api/                     # HTTP 路由（会话、项目、文献、知识库、技能、记忆、MCP、绘图、计算、管理等）
│   ├── skills_data/             # 内置 SKILL.md 科研技能定义
│   ├── agent.py                 # 单 Agent 工具调用与执行编排
│   ├── tool_catalog.py          # 统一服务端工具目录与清单摘要
│   ├── skills.py / skill_store.py      # 技能解析、渐进披露与偏好存储
│   ├── memory_service.py / memory_*.py # 长期记忆提取、摘要合成、长对话压缩与检索
│   ├── external_mcp_client.py   # 受控外部 Streamable HTTP MCP 客户端与出站防线
│   ├── simbad.py / ads.py / gaia.py    # 天文数据库适配器与统计分析
│   ├── literature*.py / knowledge*.py / rag*.py # 个人文献库与项目 RAG 知识库
│   ├── plotting*.py / compute*.py      # 隔离绘图与 REBOUND/PeTar 计算队列
│   ├── auth*.py / identity.py / usage.py # 多账号认证、租户隔离与配额审计
│   └── main.py                  # 应用装配与中间件入口
├── frontend/                    # Vue 3 + TypeScript 前端工程
│   ├── src/views/               # 首页、工作台、天文数据库、文献、论文、设置和管理后台
│   ├── src/components/          # 对话卡片、结果面板、UiSelect、StatusNotice、技能与记忆组件
│   ├── src/stores/ & src/api/   # Pinia 状态管理与类型化请求封装
│   └── tests/                   # Vitest 单元测试与 Playwright 端到端浏览器测试
├── containers/                  # 容器构建与部署编排
│   ├── application/             # 后端与计算 Worker Dockerfile 及锁定依赖
│   ├── frontend/                # 前端生产镜像与同源代理入口
│   ├── plotting/                # 无网只读 Python / Gnuplot 绘图沙箱镜像
│   ├── gcp/                     # Ubuntu 服务器 Docker Compose + Caddy HTTPS 生产部署套件
│   └── release/                 # Docker Buildx Bake 多目标发布构建定义
├── scripts/                     # 本地开发、类型生成、CI 验收与发布脚本
├── tests/                       # Python 离线单测与隔离 PostgreSQL 集成测试
├── docs/                        # 架构设计、UI 规范、开发发布手册与验收记录
└── .github/workflows/           # 自动化测试（test.yml）与正式发布（release.yml）流水线
```

---

## 快速开始

### 环境要求

- **Docker 方式（推荐）**：Docker Desktop（Windows 需开启 WSL2 Linux 容器引擎）或 Linux Docker Engine + Docker Compose v2
- **源码方式**：Python `3.12+`、Node.js `24.15+`、PostgreSQL `16`（启用 `pgvector` 与 `pg_trgm` 扩展）

### 1. 本机容器开发环境（推荐）

Windows 上打开 Docker Desktop，确认使用 WSL2 Linux 容器引擎，再在仓库根目录启动开发环境：

```powershell
# 可选：按需复制 .env.dev.example 为 .env.dev 配置本地模型或计算服务
.\scripts\dev.ps1 -Action Start
```

启动后打开 [本地开发预览](http://127.0.0.1:5173)。开发环境使用独立的 PostgreSQL 数据库；Vite 和 FastAPI 支持热重载。首次使用全新实例时，按[开发手册](docs/DEVELOPMENT_AND_RELEASE.md#2-本机启动更新和预览)初始化账号；本地小模型与计算组件按需配置。

常用维护命令：

```powershell
.\scripts\dev.ps1 -Action Update                 # 增量更新并核对服务健康
.\scripts\dev.ps1 -Action Status                 # 查看容器运行状态
.\scripts\dev.ps1 -Action Logs -Service backend  # 查看指定服务日志
.\scripts\dev.ps1 -Action Stop                   # 停止开发环境（保留数据卷）
```

### 2. 本地源码手动启动

源码模式不会替你启动数据库或初始化身份表。先按 `.env.example` 配好本地 PostgreSQL、身份认证密钥与允许来源，再按[部署说明](containers/gcp/README.md)中的身份初始化步骤准备数据库和本地账号。

```powershell
# 后端
python -m pip install -e ".[dev,mcp,rag]"
python -m uvicorn astroagent.main:app --host 127.0.0.1 --port 8000 --workers 1

# 前端（新终端）
cd frontend
npm ci
npm run dev
```

所有外部模型 API 密钥、NASA ADS Token、数据库凭据、SMTP 与外部 MCP 凭据均仅保存在服务端私有配置或环境变量中（详见 `.env.example` 与 `containers/gcp/.env.example`），严禁写入前端 `VITE_*` 变量或提交到仓库。

### 3. 服务器生产部署

面向 Ubuntu Linux 服务器的完整 Docker Compose + Caddy HTTPS 部署、域名邮件配置、隔离绘图/计算启用及备份恢复流程见 [生产部署与启动说明](containers/gcp/README.md)；单次授权的 CI/CD 与 GHCR 正式发布流程见 [开发与发布手册](docs/DEVELOPMENT_AND_RELEASE.md)。

---

## 常用检查与测试

```powershell
# 后端静态检查与离线单元测试（禁止外网 HTTP，无需真实密钥）
python -m ruff check src tests scripts
python -m ruff format --check src tests scripts
python -m pytest -m "not live and not postgres" -q

# 同步并校验 OpenAPI 与前端 TypeScript 类型
python scripts/generate_frontend_types.py --check

# 前端类型检查、Lint、单元测试、生产构建与浏览器端到端测试
cd frontend
npm run typecheck
npm run lint
npm test
npm run build
npm run test:browser
```

隔离 PostgreSQL 集成测试、数值计算回归验收与安全审计说明详见 [测试文档](docs/TESTING.md)。

---

## 相关文档

- [开发与发布手册](docs/DEVELOPMENT_AND_RELEASE.md) — 本地开发栈、容器更新与自动化正式发布流程
- [生产部署说明](containers/gcp/README.md) — Ubuntu 服务器、Caddy HTTPS、RAG、隔离绘图与备份恢复
- [UI 设计规范](docs/UI_DESIGN_SPEC.md) — 主题变量、毛玻璃组件、交互一致性与视觉审查清单
- [域名邮件与用户反馈](docs/SIDERFOLIO_MAIL_AND_FEEDBACK.md) — SMTP 发信、配额监控与站内反馈机制
- [测试文档](docs/TESTING.md) — 离线测试、PostgreSQL 集成与科学数值回归口径
