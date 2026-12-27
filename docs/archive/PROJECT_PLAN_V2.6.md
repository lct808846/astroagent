# Siderfolio V2.6 开发文档｜智能文献与论文研究闭环

**日期** 2026-12-06　**目标版本** `v2.6.0`　**实施基线** `v2.5.4`（`76059f3`）　**状态** 规划设计稿，待确认实施

在 `v2.5` 已交付跨库星表检索、FITS 图像库与 LaTeX 论文协作工作台的基础上，`v2.6` 顺承 [版本路线图](../ROADMAP.md) 中顺延的文献研究与自动化追踪规划，补齐论文投稿最后一公里，完整打通「**多源文献入库（BibTeX / RIS / Zotero / ADS / arXiv）→ 引文与参考文献脉络拓展 → 项目 RAG 精读与溯源 → 定时前沿简报 → 主流天文期刊模板与 SyncTeX 双向定位写作**」端到端科研闭环。

全部文献书目、引文关系、arXiv 原文摘要、RAG 原文证据与 SyncTeX 坐标均保持真实来源与确定性处理，严格区分「原始出版元数据 / 原文摘要」「模型导读 / 解释」与「用户个人笔记」，严禁伪造引用、爬取付费墙全文或绕过确认外发数据。

---

## 1. 实施基线、底座复用与发布范围

### 1.1 现有底座复用（后端零新增外部核心依赖、零新增中间件容器）

当前后端（[pyproject.toml](../../pyproject.toml)）、前端（[package.json](../../frontend/package.json)）与隔离编译镜像（[containers/latex/Dockerfile](../../containers/latex/Dockerfile)）已具备支撑 `v2.6` 的绝大部分运行底座：

| 已有能力与模块 | 现状边界 | V2.6 增量复用方式 |
| --- | --- | --- |
| 个人文献库（[literature_store.py](../../src/astroagent/literature_store.py) · [literature_service.py](../../src/astroagent/literature_service.py) · [api/literature.py](../../src/astroagent/api/literature.py)） | 已具备租户私有表 `literature_items` / `literature_save_receipts`、三层查重（bibcode / DOI / 标题+年份）、单条 DOI/bibcode 预览导入与乐观锁 `revision` | 扩展支持 **BibTeX / RIS 批量预览导入与导出**、**Zotero 只读同步**、**文献与项目知识库双向关联**，保留旧单条接口与乐观锁完全兼容 |
| NASA ADS 适配器（[ads.py](../../src/astroagent/ads.py) · [mcp_server.py](../../src/astroagent/mcp_server.py)） | 仅支持固定 `/v1/search/query` 单页检索与 `lookup_identifier`，受 `astronomy_queries` 小时配额保护 | 复用同一端点、Token 与配额体系，扩展 **ADS `citations()` / `references()` / `similar()` 引文链查询** 与 **增量日期窗口追踪**，并同步至统一工具目录与本地 MCP |
| 项目知识库与混合 RAG（[knowledge_service.py](../../src/astroagent/knowledge_service.py) · [rag_service.py](../../src/astroagent/rag_service.py)） | 支持 `%PDF-` / UTF-8 Markdown 上传（`<= 20 MiB`）、SHA-256 去重、`PARSER_SLOT` 并发槽、PostgreSQL 词法 + `pgvector` 语义检索与用户确认后引用回答 | 复用全部解析、存储配额与检索管道；新增文献详情页直接挂载本地 PDF 或经显式确认拉取 **arXiv 开放获取 PDF**，并将 `bibcode` / `DOI` 写入关联桥接表，实现 RAG 证据一键推引用 |
| LaTeX 论文协作与离线编译（[paper_store.py](../../src/astroagent/paper_store.py) · [paper_archive.py](../../src/astroagent/paper_archive.py) · [paper_ai.py](../../src/astroagent/paper_ai.py) · [latex_worker.py](../../src/astroagent/latex_worker.py)） | 仅内置 `aa` 与 `zh_astro` 两套模板；已实现 `merge_bibtex_entries()`、`sync_bibtex` 交接、Yjs 实时协同与离线 XeLaTeX 容器；桌面 PDF 为原生 `<iframe>`，移动端已用 `pdfjs-dist`（`6.5.438`）渲染 | 1) 新增 **ApJ/AJ (`apj`)、MNRAS (`mnras`)、RAA (`raa`)** 模板；2) 离线编译器开启 `-synctex=1` 输出 `output.synctex.gz`，后端纯 Python 解析实现双向精准跳转；3) 基于已有 `pdfjs-dist` 构建桌面/移动统一的交互式 PDF 视图，保留原生新标签页打开 |
| 加密凭据、出站防线与域名发信（[auth_security.py](../../src/astroagent/auth_security.py) · [external_mcp_client.py](../../src/astroagent/external_mcp_client.py) · [auth_mail.py](../../src/astroagent/auth_mail.py) · [auth_mail_quota.py](../../src/astroagent/auth_mail_quota.py)） | 已具备 `Fernet` 对称加密、`validate_outbound_address()` DNS/IP SSRF 校验、SMTP 发信及 UTC 时/日/月配额防线 | 1) 用 `Fernet` 密文保存用户 Zotero 只读 API Key；2) 复用出站 DNS/IP 校验保护 Zotero / arXiv 请求；3) 复用 SMTP 发信通道交付定时科研简报，并增设 **70% 邮件配额保护水位**，确保安全类邮件永不被挤占 |
| 统一工具目录与内置技能（[tool_catalog.py](../../src/astroagent/tool_catalog.py) · [skills_data](../../src/astroagent/skills_data/astronomy-literature-curation/SKILL.md)） | 已内置 `astronomy-literature-curation` 与 `latex-table-and-bib-authoring` 等技能 | 新增只读工具 `explore_ads_citations` 与 `search_personal_literature`，升级既有文献与写作技能，形成对话内文献调研→入库→入稿联动 |

> **依赖与容器变更说明**：后端不新增任何第三方 Python 包（复用 `requests`/`httpx`、`defusedxml`、`cryptography`、`pypdf`、`psycopg`）；前端不新增 PDF 或编辑器重型依赖（复用 `pdfjs-dist` 与 `@codemirror/view`）；不新增 Redis / Celery 等独立中间件容器；仅在需要补齐期刊宏包或验证模板编译时，按 `.\scripts\dev.ps1` / Bake 流程核对并更新 `latex-compiler` 镜像。

### 1.2 分期范围

| 优先级 | 交付范围 |
| --- | --- |
| **P0 发布门槛** | 1) **BibTeX / RIS 批量导入导出**：确定性解析、两段式预览与三层冲突裁决、可选 ADS 补全核验、按筛选/标签/勾选导出 `.bib` / `.ris` 与一键推送论文 `references.bib`；<br>2) **Zotero 只读同步**：Fernet 加密保存只读 API Key、收藏夹浏览、增量差异预览与确认入库、一键解绑清理；<br>3) **ADS 引文与参考文献链**：单篇文献查看施引（Citations）、参考文献（References）与相关阅读（Co-reads），支持已保存态标记、一键入库与 Agent 只读工具 `explore_ads_citations`；<br>4) **文献库 ↔ 项目 RAG ↔ 论文手稿闭环**：租户桥接表 `literature_knowledge_links`、文献详情直传本地 PDF 或显式确认拉取开放获取 arXiv PDF 入项目知识库、RAG 证据卡片携带 bibcode 并支持一键同步 `.bib`；<br>5) **arXiv / ADS 自动化追踪与定时简报**：订阅规则管理、arXiv Atom（`defusedxml`）+ ADS 增量抓取、PostgreSQL 租约锁轻量调度、站内简报箱 + 受配额水位保护的可选定时邮件 + 可选 AI 导读；<br>6) **论文投稿增强**：新增 **ApJ/AJ、MNRAS、RAA** 内置期刊模板；`latex-compiler` 输出 `synctex.gz` 与后端纯 Python 双向坐标解析；基于 `pdfjs-dist` 的可交互 PDF 预览实现**源码 ↔ PDF SyncTeX 双向跳转**。 |
| **P1 增量（视反馈与排期安排）** | 1) 文献库自定义分组/多级收藏夹与批量标签整理；<br>2) 论文工作台集成 `latexdiff` 版本对比高亮 PDF 与审稿回复（Rebuttal）逐条追踪清单；<br>3) 面向个人文献库的多篇跨文献结构化对比表（对比方法、样本、波段与核心结论，全部引用回原文页段）；<br>4) 支持 OpenAlex / Crossref 作为无 ADS Token 时的补充 DOI 书目源（需单独立项核对数据口径与限流）。 |
| **明确不做（保持边界）** | 1) **绝不自动爬取付费墙论文全文**、不绕过出版社登录/反爬/代理（仅接受用户主动上传的本地 PDF 或显式确认的官方开放获取 arXiv PDF）；<br>2) **绝不向 Zotero 写回数据**（V2.6 严格只读拉取，避免误覆盖用户外部文献库）；<br>3) **不引入全自动无监督写作或自动改稿**（所有对 `.bib`、`.tex` 与知识库的写入均须用户显式触发或确认）；<br>4) **不引入外部消息队列/调度集群**（保持单机 Compose / GCP 部署架构简洁可备份恢复）。 |

---

## 2. 架构总览与端到端科研数据流

```mermaid
flowchart LR
    subgraph External["受控外部只读数据源"]
        ADS["NASA ADS API\n检索 / 引文链 / 增量"]
        ARXIV["arXiv Atom & OA PDF\n白名单 HTTPS + defusedxml"]
        ZOT["Zotero Web API v3\n只读 API Key (Fernet)"]
        FILE["用户本地文件\n.bib / .ris / .pdf"]
    end

    subgraph Tenant["租户私有 Schema (aa_<32-hex>)"]
        SUB["订阅与定时简报\nliterature_subscriptions\ndigest_runs / entries"]
        LIT["个人天文文献库\nliterature_items\nsave_receipts"]
        LINK["文献-知识桥接\nliterature_knowledge_links"]
        RAG["项目知识库与 RAG\nknowledge_documents\npgvector 混合检索"]
    end

    subgraph Collab["论文协作与隔离编译"]
        PAPER["paper_collab\nreferences.bib / main.tex\nYjs 协同 + ApJ/MNRAS/RAA"]
        TEX["latex-compiler 容器\n--network none\nXeLaTeX -synctex=1"]
        SYNC["纯 Python SyncTeX 解析\nPDFjs 双向跳转"]
    end

    MAIL["域名 SMTP 邮件\n70% 配额保护水位"]

    ADS --> SUB
    ARXIV --> SUB
    SUB -- "站内简报 / 可选邮件" --> MAIL
    SUB -- "一键收藏" --> LIT
    ADS -- "引文链 / 标识核验" --> LIT
    ZOT -- "预览确认增量拉取" --> LIT
    FILE -- "两段式预览导入" --> LIT

    LIT <--> LINK
    LINK <--> RAG
    FILE -- "本地 PDF" --> RAG
    ARXIV -- "用户确认 OA PDF" --> RAG

    LIT -- "sync_bibtex / 导出 .bib" --> PAPER
    RAG -- "带 bibcode 原文证据" --> PAPER
    PAPER --> TEX
    TEX -- "output.pdf + synctex.gz" --> SYNC
    SYNC <--> PAPER
```

核心隔离原则维持不变：
- 个人文献库、Zotero 凭据、订阅规则、简报记录与项目知识库全部保存在用户私有 PostgreSQL schema（`aa_<32-hex>`）中，跨账号天然不可见；
- 论文协作与编译产物位于 `paper_collab.*`，继续由 `paper_collab.members` 角色模型（`owner` / `editor` / `reviewer`）与下载权限控制访问；
- 控制面仅新增一张极简调度索引表 `public.digest_schedule_index`（仅存到期调度指针与租约，不存任何科研正文、检索词细节或文献摘要），确保定时扫描无需遍历全部租户 schema。

---

## 3. 智能文献生态：BibTeX / RIS、Zotero 与 ADS 引文链

### 3.1 BibTeX / RIS 确定性批量导入与导出（`src/astroagent/literature_io.py`）

#### 解析与导入规范
沿用现有 [literature_schemas.py](../../src/astroagent/literature_schemas.py) 的**两段式预览 → 冲突裁决 → 幂等确认**模型，确保任何批量导入前用户都能看到精确的去重与字段冲突详情：

1. **格式与容量限制**：
   - 支持上传文件或直接粘贴文本，格式支持 `.bib`（BibTeX / BibLaTeX 常见条目）与 `.ris`（EndNote / Zotero / ADS / 期刊站导出的标准 RIS）；
   - 单次文件或文本上限 `<= 2 MiB`，UTF-8（允许 BOM）严格解码，拒绝含 `\x00` 的二进制内容；
   - 单批次解析上限 `100` 条（超出时清晰报错提示分批导入，不做静默截断）；受账号总文献上限 `MAX_LITERATURE_ITEMS_PER_ACCOUNT = 5000` 约束。
2. **BibTeX 确定性解析要点**：
   - 沿用 [paper_latex.py](../../src/astroagent/paper_latex.py) 的平衡花括号与注释屏蔽思路，正确处理嵌套 `{...}`、双引号值、`#` 字符串拼接、`@string` 宏定义与多行字段；
   - **天文学期刊宏映射表**：内置标准 AASTeX / ADS 期刊缩写表（如 `\apj` → `The Astrophysical Journal`、`\apjl`、`\apjs`、`\aap`、`\mnras`、`\aj`、`\pasp`、`\araa`、`\nat`、`\sci`、`\caa` / `\raa` 等），在导入展示时展开可读期刊名，同时在导出 `.bib` 时保留/还原标准形式；
   - **字段提取与规范化**：
     - 优先从 `adsurl`（匹配 `/abs/<bibcode>`）或条目 citekey（符合 19 位 ADS bibcode 特征）识别真实 `bibcode`；
     - 规范化 `doi`（调用现有 `validate_doi()`）；提取 `eprint` / `archivePrefix` 中的 `arXiv` 标识（如 `2401.12345` 或 `astro-ph/0601001`，存入 `arxiv_id`）；
     - 解析作者列表（按顶层 `and` 拆分并清理保护花括号，保留 `Last, First` 顺序）与 4 位整数年份；
     - 清理常见 LaTeX 重音转义（如 `{\'e}`、`{\"o}`、`{\o}`）为规范 UTF-8 文本，保留物理/数学记号可读性。
3. **RIS 确定性解析要点**：
   - 按 `TY  - ` 开始、`ER  - ` 结束切分记录，支持重复标签合并（`AU`/`A1`/`A2` 作者列表、`KW` 标签、`N2`/`AB` 摘要、`T1`/`TI` 标题、`JO`/`JF`/`T2` 期刊、`PY`/`Y1` 年份前 4 位、`DO` DOI、`UR`/`L1` 链接与 ADS URL 识别）。
4. **预览、可选 ADS 核验与冲突裁决**：
   - `POST /api/v1/literature/import/batch/preview` 返回逐条预览列表、解析告警、与库内已有文献的精确/疑似匹配（复用 `_build_conflicts` 的 `exact_bibcode`、`exact_doi`、`suspected_title_year`）；
   - **可选「向 ADS 补全并核验」开关**（默认关闭以保持秒级响应）：开启时对本批次中有 `bibcode` 或 `DOI` 的条目（单批最多联网核验 `25` 条，防配额瞬间耗尽）批量查询 ADS（用 `bibcode:("a" OR "b" ...)` 合并单次或少量请求减少配额消耗）；核验成功的条目标记 `provider="ADS"` 并补全官方摘要、被引数与 ADS 链接，未命中者清晰标注「未通过 ADS 核验，按导入元数据入库（`provider="manual"`）」，绝不伪造 ADS 来源；
   - `POST /api/v1/literature/import/batch/confirm` 使用 `client_request_id` 保证幂等，支持全局默认冲突策略（`skip` / `update_metadata`）加单条覆盖，入库记录 `import_source="bibtex_import" | "ris_import"`，并在 `literature_save_receipts` 留下完整回执。

#### 规范化导出与论文推送
- `POST /api/v1/literature/export` 支持两种输入范围：**显式勾选的 `item_ids`（最多 500 条）** 或 **当前筛选条件（`q` / `year` / `tag` / `project_id`，最多 1000 条）**；
- **BibTeX 导出（`.bib`）**：
  - 优先复用真实 ADS `bibcode` 作为 citekey；对手动录入条目（`MANUAL-*`）确定性生成人类可读且冲突安全的 citekey（如 `FirstAuthorYearTitleWord`，重名自动追加 `a`/`b` 后缀）；
  - 支持选项 `journal_style: "ads_macro" | "full_name"` 与 `include_abstract: bool`（默认 `false` 保持手稿 `.bib` 精简）；
  - 字符转义严格防止花括号不平衡或注入多余 `@` 条目；
- **RIS 导出（`.ris`）**：输出 UTF-8 标准 RIS，兼容 Zotero / EndNote / Mendeley 导入；
- **一键推送至论文手稿**：在文献列表多选栏与详情页提供「推送引用到论文」，选择当前用户具有 `owner` 或 `editor` 权限的目标论文与 `.bib` 文件，直接复用 [api/papers.py](../../src/astroagent/api/papers.py) 的 `sync_bibtex` 与 Yjs 服务端编辑广播，幂等去重追加并回报新增/跳过键清单。

---

### 3.2 Zotero 只读同步（`src/astroagent/zotero_client.py`）

1. **只读授权与凭据保护**：
   - 用户在文献工作台「外部同步（Zotero）」弹窗输入 Zotero `User ID`（纯数字）与 **只读 API Key**（界面明确引导用户仅勾选 Zotero `Allow library access` 只读权限，禁止勾选写权限）；
   - 服务端首次校验通过 `GET https://api.zotero.org/keys/{key}` 检查密钥权限，若发现该 Key 具备写权限仍允许绑定但展示温和安全提示「建议收窄为仅只读密钥」；
   - 凭据使用 [auth_security.py](../../src/astroagent/auth_security.py) 的 `cipher(settings)`（Fernet 对称加密）保存于用户私有 schema `literature_zotero_connections`；任何接口永不回传明文 Key，仅返回 `zotero_user_id`、`key_hint`（末 4 位）、`connected_at` 与 `last_synced_at`；支持一键解绑并物理删除密文记录。
2. **出站安全与限流防线**：
   - 目标域名严格硬编码为 `https://api.zotero.org`（`Zotero-API-Version: 3`），禁止用户自定义任意 Zotero 基址以杜绝 SSRF；
   - 复用 [external_mcp_client.py](../../src/astroagent/external_mcp_client.py) 的 `validate_outbound_address()` 校验解析 IP，禁用重定向（`allow_redirects=False`），超时 `20 s`，单次同步分页拉取上限 `200` 条条目（遵循 Zotero `Backoff` / `Retry-After` 响应头，单用户每小时同步预览上限纳入 `astronomy_queries` 配额）。
3. **收藏夹浏览、增量预览与确认导入**：
   - `GET /api/v1/literature/zotero/collections` 列出用户的 Zotero Collections 树（含条目计数）；
   - `POST /api/v1/literature/zotero/sync/preview` 支持指定 `collection_key`（或全部顶层文献），忽略 `attachment` / `note` 子项，提取书目字段（标题、作者、年份、期刊、DOI、URL、`extra` 字段中的 `bibcode` / `arXiv`），按 `zotero_item_key` + 既有三层查重计算差异（新增 / 已有更新 / 已同步跳过）；
   - `POST /api/v1/literature/zotero/sync/confirm` 仅经用户审阅确认后写入个人文献库，默认附加可选标签（如 `zotero:<收藏夹名>`），并在元数据记录 `external_refs.zotero_item_key` 与 `zotero_version`，实现后续高效增量比对。

---

### 3.3 ADS 引文与参考文献链（Citation Traversal）

1. **后端接口扩展（[ads.py](../../src/astroagent/ads.py)）**：
   - 在 `AdsService` 新增 `explore_relations(bibcode, relation, *, rows=10, start=0, sort="citation_count_desc")`；
   - 支持三种 ADS 原生关系算子（均走现有 `ADS_ENDPOINT`、同一 Bearer Token 与 `astronomy_queries` 配额，并校验 `bibcode` 格式与合法性）：
     - `citations`：`q = f'citations(bibcode:"{bibcode}")'`（谁引用了这篇论文）
     - `references`：`q = f'references(bibcode:"{bibcode}")'`（这篇论文引用了哪些文献）
     - `similar`：`q = f'similar(bibcode:"{bibcode}")'`（ADS 主题相似 / 协同阅读推荐）
   - 同步在 `ADS_FIELDS` 或扩展查询字段中读取 `identifier`（用于提取权威 `arXiv:*` 标识，供第 4 节开放获取 PDF 导入使用，保持对旧 `PaperData` 字段向后兼容）。
2. **个人文献库交互**：
   - 仅对拥有真实 ADS `bibcode`（非 `MANUAL-*`）的文献在详情页展示「引文脉络」标签区，分为 `施引文献`、`参考文献`、`相似文献` 三项分段切换（`UiSegmented`）；
   - 每条结果自动比对当前账号文献库（复用 `status_by_bibcodes`），直接标出「已在库」或提供单条/批量勾选「加入文献库」，并保留点击跳转到 ADS 原始关系检索页的来源链接。
3. **对话 Agent 与本地 MCP 接入**：
   - 在 [tool_catalog.py](../../src/astroagent/tool_catalog.py) 与 [mcp_server.py](../../src/astroagent/mcp_server.py) 注册只读工具 `explore_ads_citations`（`access_scope="account_readonly"`、`side_effect_level="readonly"`、`requires_confirmation=False`），严格要求传入真实 `bibcode`、`relation`、有界分页（`rows <= 10`）；
   - 返回结果与其他 ADS 检索批次一致进入轮次结果面板，用户可继续通过既有 `save_literature` 工具或点击保存按钮幂等入库。

---

## 4. 文献库 ↔ 项目 RAG ↔ 论文手稿深度联动

### 4.1 文献全文挂载与合规 arXiv OA PDF 导入

在个人文献详情页新增「全文与项目精读」区块，打通个人文献库与项目知识库（[knowledge_service.py](../../src/astroagent/knowledge_service.py)）：

1. **路径 A：上传本地 PDF 并关联项目**
   - 用户选择目标科研项目（仅列出当前账号拥有的项目）并拖入/选择本地 `.pdf`；
   - 服务端直接调用 `KnowledgeService.submit()` 执行 `%PDF-` 魔数校验、`<= 20 MiB` 体积检查、`PARSER_SLOT` 并发控制、SHA-256 重复检测与账号 `storage_mib` 配额扣减；
   - 成功后自动将文献库中的规范 `title` / `authors` / `year` / `bibcode` / `doi` 关联写入桥接表 `literature_knowledge_links`（不覆写用户原文件哈希），若语义检索已启用则沿用现有流程提示或触发项目 RAG 索引更新。
2. **路径 B：经显式确认拉取开放获取 arXiv PDF**
   - 仅当文献元数据中包含经 ADS `identifier` 核实或合法格式校验的 `arxiv_id`（严格匹配 `^\d{4}\.\d{4,5}(?:v\d+)?$` 或 `^[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?$`）时，前端才显示「拉取 arXiv 预印本到项目知识库」按钮；
   - 点击后弹出确认弹窗，明确展示目标 URL（`https://arxiv.org/pdf/{arxiv_id}.pdf`）、目标项目与存储配额说明；
   - 用户确认后由后端执行受控拉取：
     - 固定 HTTPS 协议与白名单主机 `arxiv.org`（允许最多 1 次重定向至 `arxiv.org` / `export.arxiv.org` 同域规范路径，复用 `validate_outbound_address()` 阻断私网/元数据地址）；
     - 携带合规 `User-Agent: Siderfolio/<version> (astronomy research workbench)`，超时 `30 s`，流式读取上限严格截断保护在 `20 MiB`（超限立即中止连接并返回 `413`）；
     - 校验响应体头部确为 `%PDF-`（拒绝 HTML 限流页或验证码页，遇到限流返回明确可重试提示，**严禁绕过反爬或抓取任何非 arXiv 出版社站点**）；
     - 校验通过后与路径 A 走完全一致的 `KnowledgeService.submit()` 入库与桥接流程。

### 4.2 双向溯源与 RAG → 论文引用闭环

- **从文献看项目精读**：文献详情页展示已关联的全部项目文档卡片（文档状态、页数、SHA-256 前缀、RAG 索引状态），点击可一键直达对应项目的「指令与知识」RAG 问答视图。
- **从项目 RAG 回溯文献与推论文**：
  - 在 `GET /api/v1/projects/{project_id}/documents` 与 RAG 证据预览/回答结果中，自动附带 `linked_literature` 摘要（`literature_item_id`、`bibcode`、`doi`、`year`、`first_author`）；
  - 当用户在项目 RAG 中对某篇关联文献完成证据确认并获得带页/行引文的回答后，证据卡片底部提供「推送 BibTeX 到论文」与「复制 `\citep{<citekey>}`」快捷操作，直接调用 `sync_bibtex` 写入目标手稿，彻底贯通「读原文 → 取证据 → 写引用」。
- **删除与级联一致性**：
  - 删除个人文献条目时，仅删除 `literature_knowledge_links` 关联记录，**保留项目内已导入的 PDF 原文与既有 RAG 回答**（避免误毁项目科研档案）；
  - 删除项目或项目文档时，自动清理对应 `literature_knowledge_links` 记录，文献库中的书目条目保持完好。

---

## 5. 自动化科研追踪与定时简报（arXiv / ADS 订阅）

### 5.1 订阅规则与双数据源适配器

在文献工作台新增「前沿追踪」视图（作为文献工作区顶部分段切换之一，不新增顶层主导航），允许用户创建个人科研订阅规则：

| 配置项 | 约束与说明 |
| --- | --- |
| 订阅数量上限 | 每账号最多 `10` 条活跃订阅（防止外部 API 与邮件配额被放大滥用） |
| 数据源 `source_type` | `arxiv`（官方 Atom API）或 `ads`（NASA ADS Search API） |
| arXiv 条件 | 必选至少 1 个分类（预置 `astro-ph.SR`、`astro-ph.GA`、`astro-ph.CO`、`astro-ph.EP`、`astro-ph.HE`、`astro-ph.IM` 等最多 6 个）+ 可选关键词/作者过滤（最多 200 字符） |
| ADS 条件 | 标准 ADS 检索式（最多 300 字符，自动限制 `database:astronomy` 并在增量运行时拼接 `entdate:[last_run TO *]`，避免重复抓历史全量） |
| 抓取频率 `cadence` | `daily`（每日一次）或 `weekly`（每周指定星期一次），支持选择投递时间窗（整点 UTC 小时，界面按本地时区换算展示） |
| 投递渠道 | 站内简报箱默认开启；可选勾选「同步发送邮件简报」（仅当账号邮箱已验证且系统 SMTP 已配置时可选） |
| AI 导读开关 `ai_summary_enabled` | 默认关闭；开启时仅对本期新命中前 `10` 篇论文的真实标题与原文摘要生成中文研究要点导读，并明确标注为「模型导读（非原文摘要）」 |

#### arXiv Atom 客户端（`src/astroagent/arxiv.py`）
- 固定访问 `https://export.arxiv.org/api/query`（校验出站地址、禁用非白名单重定向、`User-Agent` 规范标识）；
- 使用全进程节流锁保证对 arXiv 连续请求间隔 `>= 3.0 s`（遵守 arXiv 官方 API 使用条款），单次最多拉取 `25` 篇，响应上限 `2 MiB`；
- 严格使用已安装的 `defusedxml.ElementTree` 解析 Atom XML（防御 XXE / 实体扩展攻击），提取规范 `arxiv_id`、版本号、标题、作者、提交/更新时间、主/次分类、原文摘要、可选 DOI 与官方链接 `https://arxiv.org/abs/<id>`。

### 5.2 轻量级调度与防重机制（`src/astroagent/digest_scheduler.py`）

为保持单机 Docker Compose 与 GCP 部署的简洁性，不引入 Redis / Celery：

1. **控制面轻量索引表 `public.digest_schedule_index`**：
   - 当用户在私有 schema `aa_<hex>` 创建、更新、暂停或删除订阅时，在事务中同步维护 `public.digest_schedule_index` 中的调度指针（仅含 `subscription_id`、`user_id`、`user_namespace`、`enabled`、`next_run_at`、`lease_until`、`consecutive_failures`，**不含任何科研关键词或论文内容**）。
2. **单活轮询协程**：
   - 在 FastAPI 应用生命周期（`lifespan`）内启动轻量后台调度线程/任务（默认开启，可通过 `ASTROAGENT_DIGEST_SCHEDULER_ENABLED=0` 在测试或特殊部署关闭，支持通过管理接口查看运行状态）；
   - 每 `60 s` 扫描 `enabled = true AND next_run_at <= now() AND (lease_until IS NULL OR lease_until < now())` 的到期任务，通过 `SELECT ... FOR UPDATE SKIP LOCKED` 原子领取租约（`lease_until = now() + interval '10 minutes'`），确保多 worker 或重启期间绝不重复派发；
   - 失败时采用指数退避（15 分钟 → 1 小时 → 6 小时），连续失败 `5` 次自动暂停订阅并写入站内异常提示，避免死循环撞击上游 API。
3. **手动「立即试跑」与幂等去重**：
   - 用户可在界面点击「立即检查更新」（单订阅每小时最多手动触发 `2` 次，受 `astronomy_queries` 配额约束）；
   - 每次运行按规范主键（`ads:<bibcode>` 或 `arxiv:<base_id>`）与该订阅历史已推送记录比对去重，仅展示真正新增的条目；若本期无新论文，记录状态 `empty` 并在站内提示「本期无新增论文」，**绝不发送空白打扰邮件**。

### 5.3 邮件简报配额保护与安全边界

- 复用 [auth_mail.py](../../src/astroagent/auth_mail.py) 的 `multipart/alternative` 品牌模板（带内联 CID Logo `cid:siderfolio-logo@siderfolio`）与 [auth_mail_quota.py](../../src/astroagent/auth_mail_quota.py)；
- **核心保护水位（70% 熔断）**：在发送任何简报邮件前检查 `mail_quota_usage()`，若 `hour` / `day` / `month` 任一窗口已用比例 `>= 70%`，**自动跳过本次邮件发送**并将简报状态记为 `delivered_in_app_quota_deferred`（站内简报完整可读），彻底保障注册激活、密码重置、邮箱变更与异地登录安全通知的发信额度；
- **单用户邮件频控**：同一账号每日最多发送 `2` 封简报邮件；若同一时间窗有多条订阅命中新论文，自动合并为一封综合简报邮件发送，减少配额消耗与收件箱噪音；
- **内容安全**：邮件与站内简报中的外部标题、作者与摘要在渲染 HTML 前一律严格转义，严禁原样拼接 HTML；所有链接仅允许指向 `https://ui.adsabs.harvard.edu/...`、`https://arxiv.org/...` 与本站自身 `ASTROAGENT_AUTH_ORIGIN` 链接；AI 导读与原文摘要分块展示并标明来源模型与生成时间。

---

## 6. LaTeX 论文投稿增强：主流天文期刊模板与 SyncTeX 双向定位

### 6.1 新增内置天文期刊模板

在现有 `aa`（A&A）和 `zh_astro`（中文 XeLaTeX）基础上，扩展 [src/astroagent/paper_templates/](../../src/astroagent/paper_templates) 与 [paper_archive.py](../../src/astroagent/paper_archive.py) 的 `BUILTIN_TEMPLATES`，新增 3 套天文学高频投稿模板：

| `template_key` | 模板名称 | 核心包含文件 | 编译与许可要求 |
| --- | --- | --- | --- |
| `apj` | **ApJ / AJ / ApJS (AASTeX)** | `aastex631.cls`（或官方当前稳定版 `aastex` 类）、`aasjournal.bst`、`main.tex`、`references.bib`、`Fig1.pdf`、`LICENSE_TEMPLATE.txt` | 默认启用 `twocolumn` 投稿预览布局，内置 `\software{}`、`\facilities{}`、标准 `deluxetable` 与常见天体物理缩写宏，在离线 `latex-compiler` 中通过 `xelatex + bibtex` 零错误编译；附带官方开源许可声明 |
| `mnras` | **Monthly Notices of the RAS (MNRAS)** | `mnras.cls`、`mnras.bst`、`main.tex`、`references.bib`、`Fig1.pdf`、`LICENSE_TEMPLATE.txt` | 预置 `newtxtext`/`newtxmath`（与 Debian `texlive-fonts-extra` 兼容核对）及 `Data Availability` 标准章节，离线编译零错误并生成双栏成品 PDF |
| `raa` | **Research in Astronomy and Astrophysics (RAA)** | `raa.cls`、`raa.bst`、`main.tex`、`references.bib`、`Fig1.pdf`、`LICENSE_TEMPLATE.txt` | 面向国内天文期刊及课题组论文起稿，支持标准 `natbib` 与图表示例；确认与 `xelatex` 字体配置兼容，无缺失宏包报错 |

所有新增模板均遵循既有约束：
- 模板内自带真实可编译的示例矢量图与 `references.bib`（使用真实 Gaia DR3 文献条目），不依赖外网拉取任何宏包；
- 如 `texlive-*` 镜像缺少上述模板所需基础宏包（例如 `aastex` 所需的 `revtex4` / `newtx` 字体宏），在 [containers/latex/Dockerfile](../../containers/latex/Dockerfile) 显式补充并纳入 CI `latex-compiler` 回归用例，对全部 5 套内置模板逐一实测编译出有效 PDF 且 `error` 诊断为 `0`。

### 6.2 SyncTeX 离线编译输出与纯 Python 安全解析

#### 编译器增量（[latex_worker.py](../../src/astroagent/latex_worker.py)）
- 将 `xelatex_cmd` 增量加入 `"-synctex=1"`（仅在编译过程中生成纯文本坐标映射压缩包 `<main_stem>.synctex.gz`，不放宽任何安全策略：继续保持 `--network none`、只读根文件系统、`-no-shell-escape`、`openin_any=p`、`openout_any=p`）；
- 编译成功且 PDF 校验通过后，检查 `run_cwd / f"{main_stem}.synctex.gz"`：
  - 校验为合法 gzip 文件头（`\x1f\x8b`），压缩大小 `<= 15 MiB` 且解压后 `<= 80 MiB`（防 gzip 炸弹）；
  - 复制输出为 `out_dir / "output.synctex.gz"`，由 [paper_compiler.py](../../src/astroagent/paper_compiler.py) 随 PDF 一同按内容寻址保存并在 `paper_collab.compile_jobs` 记录 `synctex_storage_key`、`synctex_size_bytes`、`synctex_sha256`；
  - 若某自定义模板导致未生成 `.synctex.gz` 或超限，**不视为编译失败**，PDF 正常产出，仅将 `has_synctex` 标记为 `false` 并在界面优雅降级隐藏双向跳转提示。

#### 纯 Python SyncTeX 解析模块（`src/astroagent/paper_synctex.py`）
为避免在后端主容器安装 TeX 二进制工具或引入任何子进程调用面，后端采用**纯 Python 受限解析器**直接读取 `output.synctex.gz`：

- **输入表路径归一化**：解析 `Input:<tag>:<path>` 记录，仅保留位于编译作业 `work_dir` 内、能安全映射到当前冻结版本 `paper_collab.version_files` 的相对路径，**过滤掉所有 `/usr/share/texlive/...` 系统宏包路径**，防止暴露容器内部路径或跳转到不可编辑的系统文件；
- **坐标单位精确换算**：
  - SyncTeX 文件头部声明 `Unit`（通常为 `1`）与 `Magnification`（通常为 `1000`），原始坐标单位为 TeX scaled points（`sp`），满足 $1\ \text{TeX pt} = 65536\ \text{sp}$，$1\ \text{in} = 72.27\ \text{TeX pt} = 72\ \text{PDF bp}$；
  - 因此 SyncTeX 到标准 PDF 点坐标（`bp`，与 `pdfjs-dist` `viewport(scale=1)` 坐标系一致）的精确换算系数为：
    $$\text{factor} = \frac{\text{Unit} \times \text{Magnification}}{1000 \times 65536} \times \frac{72}{72.27}$$
  - SyncTeX 纵向坐标 `v` 以页面左上角向下为正，PDF 内部坐标以左下角向上为正；对外 API 统一输出**左上角为原点的归一化页面坐标（`page`, `x_pt`, `y_pt`, `width_pt`, `height_pt` 及相对页宽/页高百分比 `x_ratio`, `y_ratio`, `w_ratio`, `h_ratio`）**，便于前端 `pdfjs-dist` 按任意缩放比例直接绘制高亮框；
- **有界缓存与查询算子**：
  - 解析结果按 `(compile_job_id, synctex_sha256)` 做小容量进程内 LRU 缓存（最多缓存 `16` 份最近打开的编译作业索引），单次查询在毫秒级完成；
  - **正向查询（源码 → PDF）**：`forward(file_path, line, column=None)` 返回该行（或最近有效源码行）在 PDF 上对应的 `page` 及合并后的外接矩形列表 `boxes[]`（支持跨栏/跨行合并）；
  - **反向查询（PDF → 源码）**：`inverse(page, x_pt, y_pt)` 基于点击坐标查找包含点或曼哈顿/欧氏距离最近的用户源码块，返回精确 `file_path`、`line` 与匹配精度标识（`exact` / `nearest`）。

### 6.3 交互式 `pdfjs-dist` 预览与双向跳转体验

目前桌面端 [PaperPdfPanel.vue](../../frontend/src/components/PaperPdfPanel.vue) 使用浏览器原生 `<iframe>` 渲染 PDF（无法获取页面内点击坐标与叠加高亮层），而移动端 [PaperMobilePdf.vue](../../frontend/src/components/PaperMobilePdf.vue) 已基于 `pdfjs-dist`（禁用注释与脚本执行，`AnnotationMode.DISABLE`）实现安全 Canvas 渲染。

V2.6 升级 `PaperPdfPanel.vue`：
- **桌面端默认升级为多页虚拟滚动 `pdfjs-dist` Canvas 预览器**（支持按页宽适配 `FitH` / 整页 `Fit` / 缩放倍率、页码跳转、缩略状态栏与安全纯 Canvas 渲染，同时保留工具栏「新标签页打开原生 PDF」与「下载 PDF」按钮）；
- **正向跳转（源码 → PDF）**：
  - 在 CodeMirror 编辑器工具栏提供「定位到 PDF」按钮与快捷键（`Ctrl/Cmd + Shift + J`），或在行号槽点击同步图标；
  - 调用 `GET /api/v1/papers/{paper_id}/compiles/{job_id}/synctex/forward?file=...&line=...`，自动滚动 PDF 至目标页并在对应位置叠加柔和主题色脉冲高亮框（`--accent-soft` + `--accent` 描边，遵守减弱动效设置）；
- **反向跳转（PDF → 源码）**：
  - 在 PDF 页面上 **双击**（或 `Ctrl/Cmd + 单击`）任意段落/公式/标题，将 Canvas 坐标换算为页面 `pt` 后调用 `GET /api/v1/papers/{paper_id}/compiles/{job_id}/synctex/inverse?page=...&x=...&y=...`；
  - 自动切换并打开对应 `.tex` 文件（支持 `\input{}` / `\include{}` 多文件工程），滚动 CodeMirror 到目标行并短暂高亮该行；
- **过期编译提示**：当源码已有未编译改动（`isStalePdf` 为 `true`）时，仍允许基于最近一次成功编译的 SyncTeX 执行尽力跳转，并在顶部 `StatusNotice` 给出温和提示「当前为旧版编译映射，重新编译后定位最准确」。

---

## 7. 数据模型、存储隔离与 API 契约

### 7.1 租户私有 Schema（`aa_<32-hex>`）增量表

延续 [literature_store.py](../../src/astroagent/literature_store.py) 与 [table_store.py](../../src/astroagent/table_store.py) 的租户自动幂等建表模式；所有新建表均自动计入 `usage.storage_bytes()` 配额。

1. **兼容扩展 `literature_items`**：
   - 不做破坏性列删改；保留既有表结构与 `record` JSON，向 `LiteratureItem` 模型以向后兼容默认值追加可选字段：
     - `arxiv_id: str | None = None`
     - `external_refs: dict[str, str] = {}`（如 `{"zotero_item_key": "...", "zotero_version": "..."}`）
     - `import_source` 枚举新增 `"bibtex_import"`、`"ris_import"`、`"zotero_sync"`、`"digest_entry"`、`"ads_citation"`。
2. **新增 5 张租户业务表（随 `LiteratureStore._ensure_ready()` 幂等创建，`literature_meta` 升级支持版本 `2`）**：

```sql
CREATE TABLE IF NOT EXISTS literature_knowledge_links (
    id TEXT PRIMARY KEY,
    literature_item_id TEXT NOT NULL REFERENCES literature_items(id) ON DELETE CASCADE,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    document_id TEXT NOT NULL,
    source_kind TEXT NOT NULL CHECK (source_kind IN ('local_upload', 'arxiv_oa', 'manual_link')),
    arxiv_id TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (literature_item_id, project_id, document_id)
);
CREATE INDEX IF NOT EXISTS idx_lit_kb_links_item ON literature_knowledge_links (literature_item_id);
CREATE INDEX IF NOT EXISTS idx_lit_kb_links_proj_doc ON literature_knowledge_links (project_id, document_id);

CREATE TABLE IF NOT EXISTS literature_zotero_connections (
    id TEXT PRIMARY KEY CHECK (id = 'default'),
    zotero_user_id TEXT NOT NULL,
    encrypted_api_key TEXT NOT NULL,
    key_hint TEXT NOT NULL,
    read_only_verified BOOLEAN NOT NULL DEFAULT FALSE,
    last_synced_at TEXT,
    last_library_version INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS literature_subscriptions (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    source_type TEXT NOT NULL CHECK (source_type IN ('arxiv', 'ads')),
    cadence TEXT NOT NULL CHECK (cadence IN ('daily', 'weekly')),
    schedule_hour_utc INTEGER NOT NULL CHECK (schedule_hour_utc BETWEEN 0 AND 23),
    schedule_weekday_utc INTEGER CHECK (schedule_weekday_utc BETWEEN 0 AND 6),
    email_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    ai_summary_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    record TEXT NOT NULL,              -- JSON: 分类/检索式、上次窗口游标、失败信息
    last_run_at TEXT,
    next_run_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS literature_digest_runs (
    id TEXT PRIMARY KEY,
    subscription_id TEXT NOT NULL REFERENCES literature_subscriptions(id) ON DELETE CASCADE,
    trigger_mode TEXT NOT NULL CHECK (trigger_mode IN ('scheduled', 'manual')),
    status TEXT NOT NULL CHECK (status IN ('succeeded', 'empty', 'failed')),
    email_status TEXT NOT NULL DEFAULT 'not_requested',
    new_count INTEGER NOT NULL DEFAULT 0,
    total_fetched INTEGER NOT NULL DEFAULT 0,
    summary_markdown TEXT,
    summary_model_label TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lit_digest_runs_sub
    ON literature_digest_runs (subscription_id, created_at DESC);

CREATE TABLE IF NOT EXISTS literature_digest_entries (
    id TEXT PRIMARY KEY,
    subscription_id TEXT NOT NULL REFERENCES literature_subscriptions(id) ON DELETE CASCADE,
    run_id TEXT NOT NULL REFERENCES literature_digest_runs(id) ON DELETE CASCADE,
    dedupe_key TEXT NOT NULL,          -- ads:<bibcode> | arxiv:<base_id>
    record TEXT NOT NULL,              -- JSON: 真实书目元数据、官方链接、摘要、AI 一句话导读
    saved_item_id TEXT REFERENCES literature_items(id) ON DELETE SET NULL,
    dismissed BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TEXT NOT NULL,
    UNIQUE (subscription_id, dedupe_key)
);
CREATE INDEX IF NOT EXISTS idx_lit_digest_entries_run
    ON literature_digest_entries (run_id, created_at DESC);
```

### 7.2 控制面与论文协作面最小增量迁移

1. **控制面 `public.digest_schedule_index`**（仅调度指针，无科研内容）：

```sql
CREATE TABLE IF NOT EXISTS public.digest_schedule_index (
    subscription_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES public.auth_users(id) ON DELETE CASCADE,
    user_namespace TEXT NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    next_run_at TIMESTAMPTZ NOT NULL,
    lease_until TIMESTAMPTZ,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS idx_digest_schedule_due
    ON public.digest_schedule_index (enabled, next_run_at)
    WHERE enabled = TRUE;
```

2. **论文协作面 `paper_collab.compile_jobs` 幂等增列**（在 [paper_store.py](../../src/astroagent/paper_store.py) 的 `SCHEMA_STATEMENTS` 末尾追加 `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`）：

```sql
ALTER TABLE paper_collab.compile_jobs
    ADD COLUMN IF NOT EXISTS synctex_storage_key TEXT,
    ADD COLUMN IF NOT EXISTS synctex_size_bytes BIGINT,
    ADD COLUMN IF NOT EXISTS synctex_sha256 TEXT;
```

> **迁移与数据保护纪律**：生产数据库与日常开发库的结构变更须按 [AGENTS.md](../../AGENTS.md) 单独核对与授权，先从 `v2.5.4` 备份并在独立临时 PostgreSQL 副本完成升级与回滚演练后，方可执行生产更新。

### 7.3 HTTP API 契约清单（定稿后须运行 `python scripts/generate_frontend_types.py`）

#### 文献导入导出、Zotero 与引文链（`/api/v1/literature`）
- `POST /api/v1/literature/import/batch/preview`：上传/粘贴 `.bib` 或 `.ris` 预检，返回解析结果、冲突详情与可选 ADS 核验结果；
- `POST /api/v1/literature/import/batch/confirm`：幂等提交批量入库并返回回执；
- `POST /api/v1/literature/export`：导出 `.bib` 或 `.ris`（返回带规范 `Content-Disposition` 的文件流）；
- `GET /api/v1/literature/zotero/status` / `PUT /api/v1/literature/zotero/connection` / `DELETE /api/v1/literature/zotero/connection`：查看、绑定（校验只读密钥）与解绑 Zotero；
- `GET /api/v1/literature/zotero/collections`：读取 Zotero 收藏夹目录；
- `POST /api/v1/literature/zotero/sync/preview` & `POST /api/v1/literature/zotero/sync/confirm`：预览与确认增量拉取；
- `GET /api/v1/literature/items/{item_id}/relations?kind=citations|references|similar&start=0&rows=10&sort=...`：查询单篇 ADS 文献的施引、参考文献或相似文献，自动附带 `already_saved_item_id`；
- `POST /api/v1/literature/items/{item_id}/push-to-paper`：将一条或多条文献（亦支持 `POST /api/v1/literature/push-to-paper` 批量）确定性转为 BibTeX 并安全合并至指定论文的 `.bib` 文件。

#### 文献 ↔ 项目知识库联动（`/api/v1/literature` & `/api/v1/projects`）
- `GET /api/v1/literature/items/{item_id}/knowledge-links`：列出该文献已挂载到的全部项目文档及 RAG 状态；
- `POST /api/v1/literature/items/{item_id}/attach-pdf`：Multipart 上传本地 PDF 至指定项目知识库并建立桥接；
- `POST /api/v1/literature/items/{item_id}/fetch-arxiv-pdf`：经用户显式确认后从白名单 `arxiv.org` 拉取开放获取 PDF 至指定项目知识库并建立桥接；
- `DELETE /api/v1/literature/items/{item_id}/knowledge-links/{link_id}`：解除关联（保留项目原文档）；
- 现有 `GET /api/v1/projects/{project_id}/documents` 与 RAG 回答证据响应补充可选字段 `linked_literature`（向后兼容，无关联时为 `null`）。

#### 科研追踪与定时简报（`/api/v1/literature/subscriptions` & `/digests`）
- `GET /api/v1/literature/subscriptions` / `POST ...` / `PATCH .../{subscription_id}` / `DELETE .../{subscription_id}`：管理个人 arXiv / ADS 订阅规则；
- `POST /api/v1/literature/subscriptions/{subscription_id}/run`：手动立即检查更新；
- `GET /api/v1/literature/digests/runs` & `GET /api/v1/literature/digests/runs/{run_id}`：查看站内简报历史与条目明细；
- `POST /api/v1/literature/digests/entries/{entry_id}/save`：一键将简报条目幂等收藏入个人文献库（并标记已收藏状态）；
- `POST /api/v1/literature/digests/entries/{entry_id}/dismiss`：标记忽略该简报条目。

#### 论文模板与 SyncTeX（`/api/v1/papers`）
- `GET /api/v1/papers`（现有 `templates` 字段自动包含新增的 `apj`、`mnras`、`raa` 模板元信息）；
- `PaperCompileJobSummary` 新增只读字段 `has_synctex: bool = False`；
- `GET /api/v1/papers/{paper_id}/compiles/{job_id}/synctex/forward?file=<rel_path>&line=<int>&column=<int>`：源码行 → PDF 定位框；
- `GET /api/v1/papers/{paper_id}/compiles/{job_id}/synctex/inverse?page=<int>&x=<float>&y=<float>`：PDF 点坐标 → 源码文件与行号。

### 7.4 Agent 工具目录与内置科研技能更新

- **新增只读工具（[tool_catalog.py](../../src/astroagent/tool_catalog.py)）**：
  1. `explore_ads_citations`：按单篇真实 `bibcode` 查询 ADS 施引/参考文献/相似论文（同步注册至本地 `stdio` [mcp_server.py](../../src/astroagent/mcp_server.py)）；
  2. `search_personal_literature`：在当前账号个人文献库中按关键词、标签或年份执行只读检索（返回真实已存书目、用户标签与是否已关联项目知识库，避免模型盲目重复搜 ADS）。
- **内置技能升级**：
  - 升级 `astronomy-literature-curation`（[SKILL.md](../../src/astroagent/skills_data/astronomy-literature-curation/SKILL.md)）：指导助手先查个人文献库，再结合 `search_ads` 与 `explore_ads_citations` 梳理文献脉络，发现关键文献后引导用户确认入库或导入 arXiv OA 全文到项目 RAG；
  - 升级 `latex-table-and-bib-authoring`：指导论文写作与引文补全优先引用个人文献库或经过 ADS 核验的真实 citekey，按目标期刊模板（`aa` / `apj` / `mnras` / `raa` / `zh_astro`）生成合规引文与表格语法。

---

## 8. 前端工作区设计与 UI 规范合规清单

所有界面改动严格遵循 [UI 设计规范 4.0](../UI_DESIGN_SPEC.md) 与 [AGENTS.md](../../AGENTS.md) 四大硬性要求：

| 页面 / 区域 | 新增或扩展的界面元素 | 规范与无障碍要点 |
| --- | --- | --- |
| **文献工作台（[LiteratureWorkspace.vue](../../frontend/src/views/LiteratureWorkspace.vue)）** | 1) 顶部副栏新增分段切换（`.ui-segmented`，由 `motionEngine` 驱动磁吸滑动指示器）：「文献库」「前沿追踪（简报）」；<br>2) 批量操作栏支持勾选多条文献执行「导出 BibTeX / RIS」与「推送至论文 `.bib`」；<br>3) 扩展 [LiteratureImportDialog.vue](../../frontend/src/components/LiteratureImportDialog.vue) 居中毛玻璃 `<dialog>`，采用分段标签整合「DOI / Bibcode」「手工录入」「BibTeX / RIS 批量」「Zotero 同步」四类入口；<br>4) 文献详情右侧主区增加「引文脉络（施引 / 参考 / 相似）」与「全文与项目精读（本地 PDF / arXiv OA PDF 关联列表）」分组卡。 | - **严禁添加独立「刷新」按钮**：切换分段、完成导入/同步/挂载后自动刷新列表与详情；<br>- **禁用原生 `<select>`**：年份、标签、目标项目、目标论文、订阅频率、数据源、UTC 投递时段全部使用 `UiSelect`；<br>- **统一错误与成功反馈**：所有读取/同步/拉取错误走顶部 `StatusNotice`（`popover="manual"`），成功操作走 `SuccessToast`；<br>- **禁止嵌套空状态卡片**：空文献列表、空引文、空订阅或空简报统一使用扁平无框 `.ui-empty-inline`。 |
| **项目管理抽屉 & RAG 证据面板（[ProjectManageDrawer.vue](https://github.com/lct808846/astroagent/blob/v2.6.0/frontend/src/components/ProjectManageDrawer.vue)）** | 项目知识库文档条目与 RAG 证据卡片显示绑定文献胶囊（`--badge-ads-*` 语义色板 + `bibcode` 文字标签），并提供「推送 BibTeX 到论文」与「复制 `\citep{...}`」操作。 | 颜色仅作辅助，必须配合文字标签；严禁将外部 PDF 元数据作为未转义 HTML 注入。 |
| **论文工作台（[PapersWorkspace.vue](../../frontend/src/views/PapersWorkspace.vue) · [PaperPdfPanel.vue](../../frontend/src/components/PaperPdfPanel.vue)）** | 1) 「从模板新建」弹窗自动呈现 5 套内置模板卡片（A&A、ApJ/AJ、MNRAS、RAA、中文 XeLaTeX）与徽章；<br>2) 桌面与移动端统一基于 `pdfjs-dist` 渲染多页 PDF，顶部精简工具栏提供缩放、页码、「源码 → PDF 同步」与「新标签页打开 / 下载」；<br>3) 支持双向定位脉冲高亮与快捷键提示（接入 `InteractionHints`）。 | - 全部颜色使用语义 CSS 变量，验证 6 套主题（`emerald` / `celestial` / `parchment` / `nebula` / `obsidian` / `dome`）与减弱动效模式下的高亮对比度；<br>- 全量新增文案通过 `useI18n()`（`t()` / `bi()`）提供完整简体中文与 English 对照；<br>- 窄屏（`<= 980px`）延续既有列表/详情与编辑器/PDF 面板切换体验，不出现横向溢出。 |

---

## 9. 安全防线、科学可信与配额矩阵

| 风险面 | 防御措施 |
| --- | --- |
| **SSRF 与内网探测** | Zotero 固定 `https://api.zotero.org`、arXiv 固定 `https://export.arxiv.org` 与 `https://arxiv.org`；全部经 `validate_outbound_address()` 校验解析后 IP，拒绝私网、环回、链路本地及云元数据地址，禁用跨域名重定向。 |
| **凭据泄露** | Zotero API Key 使用服务端 `Fernet` 加密落库，禁止写入 `VITE_*`、前端本地存储、审计明细、RunTrace 或项目/账号 ZIP 导出包；任何日志仅记录脱敏 `key_hint`。 |
| **XML / BibTeX / Gzip 炸弹** | arXiv Atom 强制 `defusedxml` 解析；`.bib`/`.ris` 限制 `<= 2 MiB` 且纯线性状态机扫描无灾难性回溯正则；`synctex.gz` 强制流式限流解压 `<= 80 MiB`、限制文件体积 `<= 15 MiB` 且过滤非作业目录路径。 |
| **版权与合规边界** | arXiv PDF 仅对公开预印本在用户显式确认后拉取，严禁抓取商业期刊付费墙或绕过验证码；PDF 魔数校验拒绝非 `%PDF-` 响应。 |
| **不可信外部文本与提示注入** | 外部 BibTeX/RIS/Zotero 字段、arXiv 摘要、ADS 标题与 PDF 原文一律视为不可信数据；前端纯文本渲染或经 DOMPurify 清洗；注入 AI 导读或 Agent 上下文时套用不可信数据隔离边界，绝不能触发未授权工具调用。 |
| **配额与滥用控制** | 1) ADS 引文链、Zotero 同步、arXiv 追踪与手动试跑均计入账号 `astronomy_queries` 小时配额；<br>2) 挂载 PDF 与简报存储计入账号 `storage_mib`；<br>3) AI 简报导读计入账号 `model_requests` 配额；<br>4) 邮件简报执行 **70% SMTP 保护熔断** + 单账号每日最多 `2` 封合并简报；<br>5) 单账号订阅上限 `10` 条、单次批量导入上限 `100` 条。 |

---

## 10. 实施顺序与验收门槛

### 10.1 分阶段里程碑（M0–M6）

| 阶段 | 核心交付 | 退出条件 |
| --- | --- | --- |
| **M0 数据契约与增量存储** | `literature_schemas.py` 扩展、`literature_store.py` 租户 5 表自动初始化、控制面 `public.digest_schedule_index` 与 `paper_collab.compile_jobs` SyncTeX 增量列迁移脚本 | 独立临时 PostgreSQL 升级/回滚演练通过，旧 `v2.5.4` 文献与论文数据零回归，存储配额正确计量 |
| **M1 BibTeX / RIS 与 Zotero 只读** | `literature_io.py`（确定性解析、ADS 宏展开/导出、两段式冲突预览）、`zotero_client.py`（Fernet 加密、出站防线、增量同步）、对应 API 路由与 `push-to-paper` 复用 | 覆盖嵌套花括号、特殊字符、ADS 宏、畸形条目、恶意超限文件、Zotero 模拟响应与 SSRF 拦截离线单测通过 |
| **M2 ADS 引文链与文献↔RAG 联动** | 扩展 `ads.py`、`tool_catalog.py`、`mcp_server.py`（`explore_ads_citations`、`search_personal_literature`）；实现本地 PDF 挂载与受控 arXiv OA PDF 拉取及 `literature_knowledge_links`；更新内置 Skills | 离线回放引文链/arXiv PDF/非 PDF 拦截单测通过；隔离 PostgreSQL 验证文献↔项目文档双向溯源与删除级联边界 |
| **M3 自动化追踪与定时简报** | `arxiv.py`（`defusedxml` + 速率礼仪）、`digest_service.py`、`digest_scheduler.py`（租约锁 + 失败退避）、简报邮件模板与 **70% SMTP 配额保护水位** | 离线验证 Atom XXE 拦截、去重幂等、并发租约防重、空结果不发信、70% 配额自动降级为站内简报与 AI 导读标签分离 |
| **M4 论文期刊模板与 SyncTeX** | 新增 `apj` / `mnras` / `raa` 内置模板、`latex_worker.py` 开启 `-synctex=1` 与安全校验、`paper_synctex.py` 纯 Python 双向坐标解析与 API | `latex-compiler` 容器实测全部 5 套内置模板零错误编出 PDF + `synctex.gz`；SyncTeX 正反向坐标精度与路径过滤基准单测通过 |
| **M5 前端全链路工作台** | 运行 `generate_frontend_types.py` 同步类型；实现文献工作台批量导入导出/Zotero/引文链/全文联动/前沿追踪 UI、项目 RAG 推引用入口与 `PaperPdfPanel.vue` `pdfjs-dist` SyncTeX 双向跳转 | `npm run typecheck`、`npm run lint`、Vitest 单元测通过；6 套主题、中英文切换、窄屏适配与 4 项 UI 硬性规范逐条审查通过 |
| **M6 端到端验收与发布准备** | 全量离线单测、隔离 PostgreSQL 多账号隔离测试、`latex-compiler` 回归、Playwright 端到端浏览器验收、实网 `-m live`（ADS/arXiv）可选复核、同步 [ROADMAP.md](../ROADMAP.md) 与发布说明 | 所有证据归档至 `docs/test-records/v2.6.0/<类型>/<UTC时间>/`，待用户明确批准后执行 `v2.6.0` 发布 |

### 10.2 关键技术与科学验收标准

1. **书目解析与往返保真基准**：
   - 使用包含 20+ 条真实格式样例的固定夹具（嵌套花括号标题、多作者 `and` 分隔、LaTeX 变音符号、`\apj`/`\aap`/`\mnras` 期刊宏、含 `adsurl` 与 `eprint` arXiv 标识、以及标准 RIS 样例），验证「导入 → 存库 → 导出 `.bib`/`.ris` → 再导入」零重复条目、零字段乱码、零花括号失衡，且 `bibcode` 与 `DOI` 100% 精确保留。
2. **SyncTeX 坐标精度与安全基准**：
   - 使用固定双栏论文（含 `\input{sections/intro.tex}` 多文件结构、数学公式与图表），在真实 `latex-compiler` 中编译产出 `output.pdf` 与 `output.synctex.gz`；
   - 验证正向跳转（多文件不同行号）命中的页码与垂直位置误差 `< 6 pt`，反向跳转回原文件与行号误差 `<= 2` 行；验证系统宏包路径（`/usr/share/texlive/...`）与伪造路径穿越（`../../etc/passwd`）被彻底过滤或拦截；验证超限 gzip 炸弹在解压阶段安全拒绝。
3. **内置期刊模板离线编译回归**：
   - 全部 5 套模板（`aa`、`zh_astro`、`apj`、`mnras`、`raa`）在无网 `latex-compiler` 容器中执行「创建论文 → 推送 1 条新 BibTeX 并 `\citep{}` 引用 → 触发编译」，全部产出有效 `%PDF-` 且 `error` 级诊断为 `0`、`has_synctex = true`。
4. **多账号隔离与配额保护验收**：
   - 在隔离 PostgreSQL 中以账号 A / B 并行验证：个人文献、Zotero 加密凭据、文献-项目关联、订阅规则、简报记录与论文协作权限严格隔离，跨账号访问返回 `404` / `403`；
   - 构造 SMTP 日配额已用 `70%` 场景，验证定时简报自动保留站内可读、跳过邮件发送且不抛未捕获异常；同时验证登录/重置密码类安全邮件仍可正常发送。
5. **离线测试与兼容性底线**：
   - 默认 `pytest -m "not live and not postgres"` 严格禁止任何外部 HTTP（ADS、arXiv、Zotero 均使用本地固定夹具与注入 session）；真实 ADS 引文链与 arXiv Atom/OA PDF 联调归入 `-m live`；
   - 既有 SIMBAD、ADS、Gaia DR3、VizieR、课题组星表与 FITS 图像库、隔离绘图、REBOUND/PeTar 模拟、长期记忆与外部 MCP 全量回归通过。

开发阶段按 [AGENTS.md](../../AGENTS.md) 约定不主动运行全量测试，预览统一使用本机 `http://127.0.0.1:5173`；验收与正式发布均按用户明确安排执行。[开发与发布手册](../DEVELOPMENT_AND_RELEASE.md)
