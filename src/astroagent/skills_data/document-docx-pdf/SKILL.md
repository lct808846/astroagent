---
name: document-docx-pdf
description: 当用户需要生成可下载的 Word 文档（.docx）、正式 PDF 报告（.pdf）、技术白皮书、实验总结或科研调研报告时使用。
metadata:
  title: Word / PDF 正式报告生成
  version: "1.1.0"
  category: deliverables
  allowed_tools:
    - create_document
    - sandbox_execute
    - search_web
    - fetch_web_page
    - query_simbad
    - query_gaia
    - query_vizier
    - search_ads
    - astronomy_calculator
    - workspace_list_files
    - workspace_read_file
    - workspace_create_file
  intent_keywords:
    - word
    - docx
    - pdf报告
    - 生成pdf
    - 生成word
    - 导出docx
    - 导出pdf
    - 调研报告
    - 实验报告
    - 白皮书
    - 技术方案文档
  example_prompts:
    - 把本次 M45 星团的分析结果与色星等图整理成一份正式的 Word 和 PDF 科研报告
    - 帮我调研近期系外行星宜居带研究进展并输出一份可下载的 PDF 综述报告
    - 为这套 Python 数据处理流水线撰写一份结构化的 Word 技术文档 (.docx)
  delivery_summary: 在隔离沙箱中生成排版清晰、支持中文无乱码字体、含摘要、着色表格、嵌入式插图与参考文献的 Word（.docx）和/或 PDF（.pdf）文档，并归档至右侧科研画布一键下载。
  boundaries: 必须实际生成真实可打开的 .docx / .pdf 文件并确认 exit_code == 0；如遇 PDF/DOCX 复杂排版需用 sandbox_execute 定制，确保中文字体显式注册 WenQuanYi Zen Hei，避免方框乱码。
---

# Word / PDF 正式报告生成规范

本技能借鉴开源 Agent Skills（`anthropics/skills/docx`、`anthropics/skills/pdf`）的文档工程最佳实践，兼顾可读性、结构层次与科研溯源。

## 1. 内容筹备与结构规划

1. 若报告依赖实测天文数据、文献或最新动态，先完成真实查询（SIMBAD / Gaia / VizieR / ADS / 联网搜索）与沙箱统计/绘图，避免空泛泛谈。
2. 文档标准结构：
   - **标题、副标题、作者与日期**
   - **摘要（Abstract）**：3–5 句交代研究目标、数据来源、核心发现与定量结论。
   - **主体章节（3–7 章）**：背景与目标 → 数据与方法 → 核心结果（配着色统计表与嵌入图件）→ 讨论与局限性 → 结论与后续建议。
   - **要点提示（Callout）**：关键章节附 1 句醒目的核心结论或物理限制提醒。
   - **参考文献与来源（References）**：列出真实 bibcode、DOI 或网页 URL。

## 2. 执行生成与中文排版保障

1. 标准报告使用 `create_document` 的轻量接口，只传标题、格式和短元数据，**不得把摘要、正文、章节、表格或参考文献放进工具参数**。工具会使用同一个模型根据当前要求和真实已获证据独立撰写完整正文，再由服务端渲染。实际已生成的科研图件仅传 `figure_paths`。没有证据缺口时不重复检索。
   - `format="docx"` 生成 `.docx`（`python-docx`，`Microsoft YaHei` 中文字体、深蓝标题层级、着色表头与斑马纹表格、居中插图与图注）。
   - `format="pdf"` 生成 `.pdf`（`ReportLab`，自动注册沙箱内置 `/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc` 中文字体，彻底杜绝中文乱码）。
   - `format="both"` 一次同时交付 `.docx` 与 `.pdf` 两份文件。
2. 默认作者署名为“苍穹数智系统”，用户指定的实际作者保持不变。正文和表格由文本阶段生成，而非对工具 JSON 进行长篇填充。如需对已有 PDF 执行合并、拆分、提取页文本或定制复杂封面/页眉页脚，使用 `sandbox_execute` 调用 `pypdf`、`reportlab` 或 `python-docx`。
3. 内置工具返回 `status=success` 和 `verification.status=passed` 表示实际文件已重新打开并完成结构、页数及归档核验；普通交付直接总结并提供下载，不要再次生成或反复编写检查代码。仅当用户明确要求视觉验收、或回执提示具体问题时，进行一次针对性修复或验证。若需自行检查 DOCX，按实际文件结构遍历段落与表格，先判断表格及行列是否存在，不假定第一张表有指定行数；PDF 字符保真遇到字体缺失时须使用覆盖对应字形的字体，不删除或改写科学符号。自定义脚本需要真实可打开的文件、退出成功和非空产物，不能以仅生成路径声称成功。
