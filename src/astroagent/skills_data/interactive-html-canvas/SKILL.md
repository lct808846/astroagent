---
name: interactive-html-canvas
description: 当用户需要制作可交互的网页可视化、天文物理动态演示（如轨道演示、赫罗图交互探索、光变曲线交互器）或单文件 HTML 数据仪表板时使用。
metadata:
  title: 互动网页与可视化画布
  version: "1.0.0"
  category: visualization
  allowed_tools:
    - sandbox_execute
    - workspace_create_file
    - workspace_edit_file
    - query_gaia
    - query_vizier
    - query_simbad
    - astronomy_calculator
  intent_keywords:
    - 交互网页
    - 互动网页
    - 互动演示
    - html页面
    - 可视化网页
    - 仪表板
    - dashboard
    - interactive html
    - 动画演示
    - 网页演示
  example_prompts:
    - 帮我做一个可调节偏心率和半长轴的开普勒轨道互动 HTML 演示页面
    - 根据本次 Gaia DR3 样本生成一个带悬浮星点提示的交互式色星等图 HTML 仪表板
    - 制作一个单文件 HTML 黑体辐射谱交互演示器，支持拖动温度滑块观察维恩峰值移动
  delivery_summary: 生成零外部依赖、单文件自包含的精美互动 HTML/SVG/Canvas 可视化页面并归档至 results/*.html，支持在右侧科研画布直接安全预览与下载。
  boundaries: 所有样式与脚本须完全内联在单个 HTML 文件中（不依赖外网 CDN，确保离线可用与安全沙箱渲染）；禁止在脚本中访问父窗口、Cookie 或外部网络。
---

# 互动网页与科研可视化画布设计规范

本技能借鉴开源前端美学与互动可视化技能（`anthropics/skills/frontend-design`）原则，打造零外链、开箱即用的单文件交互网页。

## 1. 工程与视觉要求

1. **100% 单文件离线自包含**：所有 CSS、SVG、Canvas 2D 与原生 JavaScript 全部内联在同一 `.html` 文件中，绝不引用 `cdn.jsdelivr.net`、`unpkg.com` 或 Google Fonts，确保在隔离沙箱 iframe 及离线浏览器中秒开。
2. **精致的视觉美学**：
   - 采用统一的深空天文或精致浅色科研面板视觉语言，合理留白、清晰字体层级、等宽数字（`font-variant-numeric: tabular-nums`）。
   - 提供直观的交互控件（如温度/偏心率/红移滑块、播放/暂停按钮、悬浮 Tooltip 读数卡片、重置视角按钮）。
3. **物理与数据真实性**：
   - 物理公式（如普朗克黑体谱、开普勒方程、多普勒频移）须严格正确并标明单位；基于真实星表数据时，用 `sandbox_execute` 读取工作区 CSV 并内联序列化为页面 JSON 数据源。

## 2. 生成与交付

1. 通过 `sandbox_execute`（将真实数据处理后输出至 `/output/<name>.html`）生成文件，自动归档为 `results/<name>.html` 并获得安全沙箱预览链接。
2. 生成后在脚本内检查 HTML 文件大小与基本结构完整（含 `<!DOCTYPE html>`、`</html>`），并在回复中介绍交互玩法，提示用户在右侧「科研画布」直接交互预览或下载。
