<div align="center">
  <img src="frontend/public/siderfolio-logo.png" alt="苍穹数智系统标志" width="88" height="88" />
  <h1>苍穹数智系统 · Firmament</h1>
  <p><strong>简体中文</strong> · <a href="README.en.md" lang="en">English</a></p>
  <p><strong>面向天文学研究者的 AI 科研工作台</strong></p>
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

**苍穹数智系统（Firmament）** 是面向天文学研究的 AI 工作台，代码仓库名为 **AstroAgent**。从星表与文献检索开始，可以在同一个项目中整理数据、生成可复核的图表、运行 N 体实验，并将结果用于 LaTeX 论文协作。

无需创建项目即可开始独立对话、分析数据表、绘图或运行 N 体模拟。需要按课题整理会话和保存快照时，可以选择科研项目。独立资源与各项目的资源分开列出。

[打开线上工作台](https://www.siderfolio.com/login) · [本地快速开始](#快速开始) · [系统架构](#系统架构)

本文档对应 v2.8.15；[版本验收记录](docs/test-records/v2.8.15/README.md)记录实际测试与部署边界。研究院实例的实际更新状态须独立验收。历史截图不代表本版的全部改动。

## 界面一览

深色与浅色主题、响应式布局、交互式星空动态视觉。首页与登录页素材来源见[视觉素材说明](docs/HOME_VISUAL_ASSETS.md)。

首页与论文入口截图来自 v2.8.0；个人与公共馆藏列表来自 v2.8.6；操作指引和公共文献详情来自 v2.8.7 候选构建。工作台截图来自 v2.8.8；成果下载状态截图来自 v2.8.13 候选构建；PDF 阅读器和翻译设置截图来自 v2.8.11 候选构建。工作区使用离线合成数据及只读界面展示夹具。

### 公开首页

从平台概览浏览科研案例，或登录工作台。

![公开首页：平台介绍与案例入口](docs/assets/screenshots/v2.8.0/home.jpg)

### 查询工作台

用示例问题开始星表、天体或文献检索，在个人空间或科研项目中组织会话。支持的模型可选择推理档位，每个会话独立保留选择，新会话继承最近使用档位。

![查询工作台：新版科研示例和项目导航](docs/assets/screenshots/v2.8.8/workbench.png)

![v2.8.13 成果下载中状态（独立合成传输夹具）](docs/assets/screenshots/v2.8.13/download-busy.png)

![v2.8.13 单服务商选择40个模型（合成目录）](docs/assets/screenshots/v2.8.13/model-selection-40.png)

![操作指引：科研、数据与阅读模块](docs/test-records/v2.8.7/guides/guide-directory-light.png)

### 文献与图书馆

个人文献支持私有 PDF、EPUB、DOCX、TXT、Markdown、TeX、HTML 文件、分类整理和在线阅读。经授权投稿的文件通过管理员审核后，才会进入公共图书馆（登录用户可阅读、下载和收藏）。

![文献库：个人文献与公共图书馆入口](docs/assets/screenshots/v2.8.6/literature.jpg)

![公共图书馆：馆藏筛选与上传发布入口](docs/assets/screenshots/v2.8.6/library.jpg)

![公共文献详情：原文阅读与右侧工具面板](docs/test-records/v2.8.7/library-detail/detail-emerald-1440.png)

个人文献库与公共图书馆的 PDF 阅读器支持划词、逐页、全文及沉浸翻译，双栏同步滚动、扫描件 OCR，以及左右双语、上下双语、纯译文 PDF 导出。独立翻译设置支持账号级个人术语、CSV 导入导出和 Agent 管理；词库亦用于标题和摘要翻译。全文翻译独立于普通 Agent 小时调用额度，仍保留模型用量统计、并发保护和断点续译。Zotero 可同步同一书目下多份 PDF，保留原文件并去重，单份附件失败可独立重试。

![PDF 阅读器与双栏翻译（v2.8.11）](docs/assets/screenshots/v2.8.11/pdf-reader.png)

![翻译设置与个人术语库（v2.8.11）](docs/assets/screenshots/v2.8.11/translation-settings.png)

### LaTeX 论文协作

从 A&A 或中文 XeLaTeX 模板起稿，也可导入已有 LaTeX 项目 ZIP。

![LaTeX 论文协作：论文列表与模板入口](docs/assets/screenshots/v2.8.0/papers.jpg)

---

## 核心能力

| 模块 | 能力说明 |
| --- | --- |
| **天文数据库查询** | 接入 **SIMBAD**（斯特拉斯堡、哈佛、南非三个官方节点依次故障转移）、**NASA ADS**（精确检索式、分页与被引排序）与 **Gaia DR4**（`gaiadr4.gaia_source` TAP 查询、质量筛选与基础样本统计，保留既有 DR3 历史数据）；所有结果保留原始单位、历元、截断状态与来源链接，严禁模型凭记忆伪造测量值或论文。 |
| **科研项目与可复现快照** | 按课题组织会话、数据表、命名快照、单工具可复现重跑与双快照交集对比；支持归档项目及导出项目资料 ZIP。导出默认仅包含文献元数据，原文需另行确认；分析表和完整模拟结果需单独导出，项目 ZIP 无法直接恢复项目。 |
| **星表分析** | 支持导入 FITS 表、VOTable、ECSV、CSV 和 TSV，也可将 Gaia 与 VizieR 查询结果保存为独立数据表或项目数据表。首屏结果最多显示 50 行，完整导出与匹配不因预览截断。提供坐标变换、球面交叉匹配、统计、筛选与拟合，派生结果保留数据来源并可用于隔离绘图。 |
| **个人文献库与项目 RAG 知识库** | 支持对话内显式授权幂等入库与手动整理个人 ADS 文献；项目知识库支持导入 PDF / Markdown 原文，基于 PostgreSQL 词法检索与 `pgvector` 本地嵌入混合检索，按项目设置检索资料，也可指定本轮要查阅的文档；回答保留页码或行号引用。 |
| **公共图书馆与在线阅读** | 私有 PDF、EPUB、DOCX、TXT、Markdown、TeX、HTML 原件，分类、授权投稿、管理员审核与公开馆藏；PDF/EPUB/DOCX 单文件最多 100 MiB，文本格式最多 10 MiB；登录成员可在线阅读、下载或收藏，未投稿的原件保持账号隔离。 |
| **FITS 图像库** | 按天区和观测条件检索 FITS 图像，查看足迹和缩略图，按需裁切或下载原始文件；项目可引用图像而非复制公共原件。扩展数据库仅保留未开放入口。 |
| **LaTeX 论文协作** | 从内置模板或 ZIP 创建论文，管理源码、版本与批注，在独立 XeLaTeX 编译容器生成 PDF。 |
| **隔离科研绘图与 N 体模拟** | 明确要求时，工作台直接执行标准 **Matplotlib** 绘图，或将 **REBOUND** / **PeTar** 模拟提交到独立计算队列。自定义 **Python / Gnuplot** 脚本仍在绘图工具中运行。 |
| **多模态附件分析** | 支持上传 PDF、DOCX、TXT/Markdown、CSV/TSV、JSON 及 PNG/JPG/WebP/GIF 图片附件，后端离线解析文本并对图片执行校验、去元数据重编码与分辨率收敛后传入多模态模型。 |
| **科研技能、MCP 与长期记忆** | 内置 `SKILL.md` 科研技能并按统一服务端工具目录渐进披露；支持本地 `stdio` Astronomy MCP 及默认关闭的受控外部 Streamable HTTP MCP（管理员逐项审批只读工具；用户本轮须明确指定外部服务、工具和参数）；启用记忆后由模型判断值得保存的内容；手动添加的记忆默认为全局，项目可设为仅使用项目记忆。保留脱敏运行追踪。 |
| **多账号安全与运维管理** | 邀请码注册与管理员审核（已配置 SMTP 时邮箱激活，未配置时直接注册）、Argon2id 口令哈希、CSRF 与同源防护、多设备登录管理与异地提醒、按账号用量配额与后台审计日志、站内用户反馈与域名邮件通知。 |

---

## 系统架构

浏览器经同源入口访问 FastAPI，后端 Agent 由模型自主发现与加载所需工具和技能，经受控业务适配器执行实际操作；流式进度、检查点和真实回执贯穿任务。科研数据、模型服务与隔离执行器均遵循独立权限边界。

![苍穹数智系统架构：浏览器、同源接入、FastAPI，以及数据检索、外部服务和隔离执行](docs/assets/siderfolio-architecture.svg)

### 核心架构边界

- **严格多租户隔离**：系统控制面（账号、设备会话、配额、模型配置、审计与外部 MCP 注册表）与业务数据分离；每位注册用户的会话、项目、文献、知识库、绘图记录、计算任务与长期记忆均存储在独立的 PostgreSQL 私有 schema（`aa_<32-hex>`）中。
- **不可信数据与执行隔离**：工具返回、文献原文、附件内容与长期记忆一律按不可信参考数据处理，无法扩大账号/项目权限或绕过用户确认；对话中的明确操作指令不再重复确认；数据范围、执行隔离和外发授权仍由服务端检查。
- **按需工具与能力注册**：模型从轻量发现入口动态选择工具组与技能，不依赖关键词匹配；站内操作沿用业务服务权限检查，浏览器操作以真实回执确认。[Agent 能力说明](docs/AGENT_CAPABILITIES.md)。
- **单一契约源**：后端 FastAPI OpenAPI 规范自动生成前端 TypeScript 类型定义，保证前后端接口与数据结构严格一致。

---

## 技术栈

| 层级 | 技术与组件 |
| --- | --- |
| **前端界面** | Vue 3、TypeScript、Vite 7、Pinia、Vue Router、KaTeX、markdown-it、PDF.js、`popover="manual"` 顶层毛玻璃交互体系 |
| **后端服务** | Python 3.12+、FastAPI、Uvicorn、Pydantic v2、psycopg 3、LangChain Core / OpenAI / Anthropic / Gemini 多协议模型适配 |
| **数据库与检索** | PostgreSQL（CI 使用 17）、`pgvector`（语义向量检索）、`pg_trgm`（中英文词法检索）、`sentence-transformers`（本地多语言嵌入） |
| **天文与科学计算** | `astroquery`、`astropy`、`defusedxml`（严格 VOTable 解析）、NumPy、Matplotlib、Gnuplot、REBOUND、PeTar、Pillow、`pypdf` |
| **工具协议与扩展** | `mcp`（Model Context Protocol，支持本地 `stdio` 与受控外部 Streamable HTTP）、内置 `SKILL.md` 技能规范 |
| **认证与安全** | Argon2id（`argon2-cffi`）、Fernet 对称加密（`cryptography`）、CSRF 双重防护、出站 DNS/IP 校验 |
| **容器与部署** | Docker Compose、Docker Buildx Bake、Caddy（自动 HTTPS 与边缘头透传）、Rootless 隔离绘图执行器、GitHub Actions CI/CD + GHCR |
| **测试与质量保障** | Pytest、Ruff、Vitest、ESLint、`vue-tsc`、Playwright（Chromium / Edge 端到端）、REBOUND/PeTar 数值回归校验 |

---

## 目录结构

```text
astroagent/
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

- **Docker 方式（推荐）**：macOS Docker Desktop + PowerShell 7（主要开发环境）；Windows WSL2 为备选
- **源码方式**：Python `3.12+`、Node.js `24.15+`、PostgreSQL（需与本地实例主版本匹配，CI 使用 17）（启用 `pgvector` 与 `pg_trgm` 扩展）

### 1. 本机容器开发环境（推荐）

macOS 上打开 Docker Desktop，等待引擎就绪，再在仓库根目录启动开发环境：

```bash
# 可选：按需复制 .env.dev.example 为 .env.dev 配置本地模型或计算服务
./scripts/dev-mac.sh -Action Start
```

启动后打开 [本地开发预览](http://127.0.0.1:5173)。开发环境使用独立的 PostgreSQL 数据库；Vite 和 FastAPI 支持热重载。首次使用全新实例时，按[开发手册](docs/DEVELOPMENT_AND_RELEASE.md#2-本机启动更新和预览)初始化账号；本地小模型与计算组件按需配置。

常用维护命令：

```bash
./scripts/dev-mac.sh -Action Update                 # 增量更新并核对服务健康
./scripts/dev-mac.sh -Action Status                 # 查看容器运行状态
./scripts/dev-mac.sh -Action Logs -Service backend  # 查看指定服务日志
./scripts/dev-mac.sh -Action Stop                   # 停止开发环境（保留数据卷）
```

Windows 备选使用 PowerShell 执行 `.\scripts\dev.ps1 -Action Start`；不共享 Mac 的数据卷。

### 2. 本地源码手动启动

源码模式不会替你启动数据库或初始化身份表。先按 `.env.example` 配好本地 PostgreSQL、身份认证密钥与允许来源，再按[部署说明](containers/gcp/README.md)中的身份初始化步骤准备数据库和本地账号。

```bash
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

```bash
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
- [品牌规范](docs/BRAND_GUIDELINES.md) — 产品名、仓库名及科研文档署名
- [视觉素材说明](docs/HOME_VISUAL_ASSETS.md) — 首页与登录页动态素材及来源
- [生产更新与任务排空](docs/DEPLOYMENT_DRAIN.md) — 更新前等待活动任务结束
- [研究院部署说明](containers/college/README.md) — 研究院独立实例、双入口及自动更新
