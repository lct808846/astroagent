---
name: latex-table-and-bib-authoring
description: 当用户需要把项目数据表统计/拟合结果或天文查询数据整理为 A&A/ApJ/中文期刊规范的 LaTeX 三线表（booktabs），或批量整理规范 BibTeX 文献并同步入稿时使用。
metadata:
  title: 天文 LaTeX 表格与 BibTeX 编排
  version: "1.1.0"
  category: writing
  allowed_tools:
    - list_collaborative_papers
    - inspect_collaborative_paper
    - prepare_paper_handoff
    - list_project_tables
    - search_personal_literature
    - search_ads
    - explore_ads_citations
  intent_keywords:
    - 三线表
    - booktabs
    - latex表格
    - 论文表格
    - 生成表格
    - 生成bibtex
    - bib条目
    - 参考文献格式
    - a&a格式
    - apj格式
    - mnras格式
    - raa格式
    - 表格代码
  example_prompts:
    - 把刚才的数据统计与拟合结果整理成 A&A / ApJ / MNRAS 规范的 LaTeX 三线表并准备同步到论文
    - 从我的个人文献库检索星团相关论文并生成标准 BibTeX 追加到论文 references.bib
    - 读取我论文现有的符号约定，把当前项目表前 10 行整理成可编译的 LaTeX 示例表
  delivery_summary: 基于真实数据、个人文献库与 ADS 核验文献生成符合目标期刊模板（aa/apj/mnras/raa/zh_astro）的 LaTeX 表格或 BibTeX 条目，并支持在卡片中一键同步写入协作论文。
  boundaries: 所有表格数值、误差、单位与 BibTeX 元数据必须严格取自真实工具输出或用户提供数据，严禁补写缺失值或编造统计量与引文。
---

# 天文 LaTeX 表格与 BibTeX 编排规范

本技能用于将科研分析结果与文献检索结果转化为可直接通过 XeLaTeX 编译的发表级 LaTeX 代码。

## 1. 期刊模板与三线表规范

1. 先通过 `inspect_collaborative_paper` 确认目标论文模板（`aa`、`apj`、`mnras`、`raa` 或 `zh_astro`）及宏包约定：
   - `aa` / `mnras` / `raa` / `zh_astro`：优先使用 `booktabs`（`\toprule`、`\midrule`、`\bottomrule`），避免竖线；
   - `apj`（AASTeX）：可使用标准 `deluxetable` 或 `booktabs` 表格，并配合 `\facilities{}` / `\software{}` 宏规范署名。
2. 表头明确标注物理量符号与国际天文规范单位（如 `$\varpi$ (mas)`、`$\mu_{\alpha^*}$ ($\mathrm{mas\,yr^{-1}}$)`、`$G$ (mag)`、`$\mathrm{km\,s^{-1}}$`、`$M_\odot$`）。
3. 数值与误差对齐有效数字（如 `$1.23 \pm 0.04$`），缺失值统一使用 `\dots` 或 `--` 标注，严禁自行估算或填补缺失测量。

## 2. BibTeX 规范与入稿联动

1. 优先通过 `search_personal_literature` 复用用户个人文献库中已收藏的真实 `bibcode` / `citekey`，若不足再调用 `search_ads` 或 `explore_ads_citations` 核验补全，绝不编造任何 citekey 或 bibcode。
2. BibTeX 键优先采用 NASA ADS `bibcode`（如 `2018A&A...616A...1G`），避免重名冲突；标题中的专有名词与缩写（如 `{Gaia}`、`{DR3}`、`{NGC}`）用花括号保护大小写。
3. 若用户已有目标协作论文，先用 `list_collaborative_papers` 定位，再用 `prepare_paper_handoff`（`insert_latex_draft` 或 `sync_bibtex`）生成一键同步卡片供用户核对提交。
