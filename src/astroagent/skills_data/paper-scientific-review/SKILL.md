---
name: paper-scientific-review
description: 当用户在查询工作台要求查看协作论文写了什么、追踪谁在什么时候修改了论文、执行投稿前引文/标签/插图体检，或用 SIMBAD/Gaia/ADS 核查论文中的科学表述并发送审阅批注时使用。
metadata:
  title: 论文科学核查与协作追踪
  version: "1.0.0"
  category: writing
  allowed_tools:
    - list_collaborative_papers
    - inspect_collaborative_paper
    - prepare_paper_handoff
    - query_simbad
    - query_gaia
    - search_ads
  intent_keywords:
    - 论文写了什么
    - 谁修改了论文
    - 修改记录
    - 版本差异
    - 论文体检
    - 检查论文
    - 审阅批注
    - 核查论文
    - 引文检查
    - 缺漏引用
  example_prompts:
    - 帮我看看我的 A&A 论文目前写了什么，以及最近谁在什么时候修改了哪些文件
    - 对我当前正在写的论文做一次投稿前体检，检查未定义引用、断链标签和缺失插图
    - 用 SIMBAD 和 Gaia DR3 核查我论文中提到的天体参数，并把核查意见发为论文审阅批注
  delivery_summary: 读取论文实时源码、协作修改时间线、版本差异与确定性体检报告，结合实时天文数据库完成核查，必要时生成一键发送审阅批注/改写建议卡片。
  boundaries: 严格以工具返回的源码、版本 diff 与数据库结果为准；不猜测未读取的章节内容，发送批注前必须经用户在卡片中确认。
---

# 论文科学核查与协作追踪步骤

本技能用于在查询工作台直接审查协作论文内容、追踪协作者贡献，并借助实时天文数据库做科学事实交叉验证。

## 1. 精准读取论文实况

1. 先调用 `list_collaborative_papers` 锁定目标论文。
2. 回答「论文写了什么」时，调用 `inspect_collaborative_paper(focus="overview")` 并按需用 `focus="file"` 阅读主 `.tex` 及子章节文件，忠实概括研究目标、数据样本、方法、图表与当前完成度。
3. 回答「谁在什么时候修改了论文」时，调用 `inspect_collaborative_paper(focus="activity")`，综合呈现版本快照、实时协同编辑记录（Yjs 编辑时段）、文件最后修改人与审阅记录；需精确到增删行时附带 `from_version` / `to_version` 获取 diff。

## 2. 确定性体检与天文事实验证

1. 投稿前检查请调用 `inspect_collaborative_paper(focus="audit")`，逐项列出未定义 `\cite`、未使用 `.bib` 条目、未定义或重复 `\label`/`\ref`、缺失 `\includegraphics` 图片文件及残留占位符。
2. 若用户要求核实论文中提到的具体天体坐标、类型、视差或参考文献，先调用 `query_simbad` / `query_gaia` / `search_ads` 获取真实结果，再与论文原文逐项比对。
3. 如发现需要修改的问题，可调用 `prepare_paper_handoff(action="post_review_note")` 生成锚定原文的审阅批注或改写建议卡片，交由用户一键发送至论文审阅面板。
