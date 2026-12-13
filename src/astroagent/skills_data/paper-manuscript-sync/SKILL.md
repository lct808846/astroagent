---
name: paper-manuscript-sync
description: 当用户希望把查询工作台的真实天体数据、ADS 参考文献、数据分析结果或科研绘图（PDF/PNG）一键同步到协作 LaTeX 论文，或基于当前研究一键起稿新论文时使用。
metadata:
  title: 论文协作同步与成果入稿
  version: "1.0.0"
  category: writing
  allowed_tools:
    - list_collaborative_papers
    - inspect_collaborative_paper
    - prepare_paper_handoff
    - search_ads
    - list_project_tables
    - query_simbad
    - query_gaia
    - query_vizier
  intent_keywords:
    - 同步到论文
    - 写入论文
    - 导入论文
    - 论文协作
    - bibtex
    - references.bib
    - 入稿
    - 写进论文
    - 新建论文
    - 插入图表
    - latex草稿
  example_prompts:
    - 把刚才检索到的 ADS 文献生成 BibTeX 同步到我论文的 references.bib 中，并跳过重复条目
    - 将刚才绘制的色星等图 figure.pdf 导入我的 A&A 论文并附上规范的 figure 环境和图注
    - 基于本轮 Gaia DR3 查询与拟合结果，帮我一键起草一篇新的 A&A 论文初稿
  delivery_summary: 核验目标协作论文结构与已有内容后，目标与内容明确时直接执行，支持去重写入 BibTeX、插入 LaTeX 段落/表格、导入科研矢量图 PDF 或新建协作论文。
  boundaries: 仅生成待用户确认的联动卡片，确认前不静默修改论文文件；所有引文键、观测数值与图表路径必须来自本轮或会话真实工具输出，严禁编造数据或文献。
---

# 论文协作同步与成果入稿步骤

本技能用于打通「查询工作台」与「论文协作空间」，确保所有科研成果入稿均真实可溯源、格式规范且仅将用户本轮明确指定的内容写入协同文稿。

## 1. 定位目标论文与上下文核查

1. 若用户要写入已有论文，先调用 `list_collaborative_papers` 列出当前账号可访问的协作论文，确认唯一 `paper_id`、主入口文件与用户角色（`owner` / `editor` / `reviewer`）。
2. 在写入 BibTeX 或正文段落前，按需调用 `inspect_collaborative_paper(focus="overview")` 或 `focus="file"` 检查现有 `references.bib` 已收录引文键、符号约定与章节结构，避免重复或风格冲突。
3. 若用户希望从零起稿，可直接使用 `prepare_paper_handoff(action="create_paper_from_research")`。

## 2. 按场景选择规范联动动作

1. **文献入库（`action="sync_bibtex"`）**：仅使用 `search_ads` 真实返回的 bibcode、作者、年份、标题、DOI 构造标准 `@ARTICLE{...}` 条目；服务端写入时会自动去重。
2. **图表入稿（`action="attach_plot_figure"`）**：优先使用科研绘图生成的矢量 `figure.pdf`，设定清晰的 `figure_target_path`（如 `figures/m45_cmd.pdf`）、规范的 `\caption` 与 `\label`，并生成 A&A / 标准 LaTeX `\begin{figure}` 块。
3. **正文/结果入稿（`action="insert_latex_draft"`）**：如目标论文为多人协作或用户角色为 `reviewer`，优先选用 `insert_mode="review_suggestion"` 以审阅建议形式提交，供合作者核准。
4. 调用 `prepare_paper_handoff` 后，清楚说明目标论文、目标文件、数据来源与单位约定，依据实际回执报告，不在用户缺少目标或内容时猜测，也不生成确认卡片。
