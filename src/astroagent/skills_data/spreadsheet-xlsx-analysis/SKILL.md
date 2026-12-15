---
name: spreadsheet-xlsx-analysis
description: 当用户需要创建、整理或分析 Excel 工作簿（.xlsx），导出多表统计模型、含动态公式的数据表或带图表的天文/通用电子表格时使用。
metadata:
  title: Excel 工作簿与公式建模
  version: "1.0.0"
  category: deliverables
  allowed_tools:
    - create_spreadsheet
    - sandbox_execute
    - query_gaia
    - query_vizier
    - list_project_tables
    - workspace_list_files
    - workspace_read_file
  intent_keywords:
    - excel
    - xlsx
    - 电子表格
    - 工作簿
    - 导出excel
    - 生成excel
    - 做个表格
    - 公式表
    - spreadsheet
    - workbook
  example_prompts:
    - 把刚才查到的 Gaia DR3 恒星数据与统计汇总做成带动态公式和图表的 Excel 工作簿 (.xlsx)
    - 帮我制作一份望远镜观测时间预算与目标清单 Excel 表格，包含自动求和与平均曝光公式
    - 将多个对比方案整理为多工作表 Excel 文件并附柱状对比图
  delivery_summary: 在隔离沙箱中生成规范的多工作表 Excel（.xlsx），保留真实可计算的 Excel 公式、格式着色、冻结首行、筛选器与原生图表，并支持直接导入工作区 Gaia/VizieR CSV 数据。
  boundaries: 所有汇总统计必须写入真实的 Excel 公式（如 =AVERAGE(...)、=SUM(...)），不得只填死算出的静态数字；数值列保持纯数字类型以支持 Excel 再计算。
---

# Excel 工作簿与公式建模规范

本技能借鉴开源 Agent Skills（`anthropics/skills/xlsx`）的电子表格工程规范，确保交付的 `.xlsx` 文件结构清晰、公式动态可用、可直接二次编辑。

## 1. 核心建模规范

1. **动态公式优先于写死结果**：
   - 求和、均值、极值、占比、误差汇总等均须写入真实 Excel 公式（例如 `=SUM(C2:C20)`、`=AVERAGE(D2:D20)`、`=MAX(E2:E20)`），不要把计算结果硬编码成静态文本。
2. **数值与单位分离**：
   - 列头写明物理量与单位（例如 `parallax (mas)`、`G_mag (mag)`、`budget (USD)`），单元格内保持纯数值，避免把单位拼在数字后面导致 Excel 无法参与公式运算。
3. **多工作表合理分层**：
   - `Summary` / 概览表：放核心 KPI、对比表与原生图表。
   - 原始样本表：可直接通过 `create_spreadsheet` 的 `import_csv_paths` 导入本轮 `data/queries/*.csv` 或工作区 CSV 文件，保留完整真实数据。

## 2. 生成与校验

1. 常规多表与汇总需求优先调用 `create_spreadsheet`（自动着色表头、斑马纹、自动列宽、冻结首行、开启自动筛选，并可附带柱状图或折线图）。
2. 如需复杂条件格式、数据透视表风格统计、多表跨 Sheet 公式联动或散点回归图，使用 `sandbox_execute` 编写 `openpyxl` + `pandas` 脚本输出 `/output/<name>.xlsx`。
3. 运行后核查 `exit_code == 0`、`sheet_names` 与文件大小，并在答复中说明每个工作表的用途与公式设计，提示用户在右侧「科研画布」一键下载 `.xlsx`。
