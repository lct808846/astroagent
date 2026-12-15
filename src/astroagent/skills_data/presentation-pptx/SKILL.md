---
name: presentation-pptx
description: 当用户需要制作 PowerPoint 演示文稿（.pptx）、天文科普/学术汇报幻灯片、组会报告或课程讲义 Slides 时使用，负责分阶段规划、权威资料核实、多张主题融合高清配图绘制、视觉版式编排与质量自检。
metadata:
  title: PowerPoint 演示文稿制作
  version: "2.0.0"
  category: deliverables
  allowed_tools:
    - update_plan
    - create_presentation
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
  intent_keywords:
    - ppt
    - pptx
    - 幻灯片
    - 演示文稿
    - 汇报材料
    - 组会ppt
    - 做一份ppt
    - 生成ppt
    - slides
    - presentation
    - powerpoint
    - deck
  example_prompts:
    - 帮我做一份关于詹姆斯·韦布望远镜（JWST）系外行星大气观测进展的 10 页天文 PPT
    - 基于 M45 的 Gaia DR3 真实数据绘制色星等图并生成一份可下载的组会演示文稿 (.pptx)
    - 做一份面向大学生的黑洞成像与事件视界望远镜（EHT）科普汇报 PPT
  delivery_summary: 按研究级演示标准分阶段推进：核实一手数据、绘制多张与演示主题配色融合的高清图表/视觉示意图、混排十二种编辑级版式生成 16:9 PowerPoint（.pptx）与高清总览预览图，并在对话内直接呈现下载与预览卡片。
  boundaries: 必须真实调用 create_presentation 生成可下载的 .pptx 文件，严禁敷衍拼凑纯文字大纲或连续平淡要点页；天文与科学数据须核实来源，不编造观测数值。
---

# PowerPoint 演示文稿高标准设计与制作规范

本技能融合专业学术 Keynote 与开源 Agent Skills（`anthropics/skills/pptx`）的视觉设计规范，要求将每一份 PPT 当作可直接上台演讲的精品演示文稿来打磨，而不是草率拼凑的提纲。

## 一、四阶段深度制作流程（不可跳步）

1. **阶段 1 · 规划与权威核实**：
   - 制作 6 页及以上 PPT 时，首先调用 `update_plan` 列出 4–5 个清晰执行阶段（数据与事实核实 → 叙事分镜规划 → 主题融合视觉图表绘制 → 幻灯片精排生成与质量自检），并在推进时更新状态。
   - 涉及天体参数、航天任务、前沿观测、最新统计或专业事实时，主动调用 `query_simbad` / `query_gaia` / `search_ads` / `search_web` / `fetch_web_page` / `astronomy_calculator` 核实一手数字，并在对应页面的 `citation` 页脚注明出处。

2. **阶段 2 · 定制主题融合的高清视觉图集（核心拉高质感！）**：
   - **图件数量要求**：
     - 6–8 页 PPT：至少绘制 **3–4 张**高质量定制插图或数据图表；
     - 9–14 页 PPT：至少绘制 **4–6 张**高质量定制图表/科学示意图（包括 1 张高冲击力的**封面视觉主图**或核心总览图！）。
   - **配色深度融合（杜绝「黑底 PPT 贴白底丑图」！）**：
     在 `sandbox_execute` 中用 Matplotlib / Pillow 绘制 240–300 DPI 图片时，背景色与主色必须精准匹配所选 PPT 主题：
     - `observatory_dark`：图板底色 `#16223C`（或透明背景）、坐标轴文字 `#E2E8F0`、网格 `#273A60`（虚线 alpha=0.5）、主色天青 `#38BDF8`、强调暖金 `#F59E0B`、辅色星紫 `#A78BFA`、翠绿 `#34D399`。
     - `editorial_light`：图板底色 `#FFFFFF`、文字 `#1E293B`、网格 `#E2E8F0`、主色钴蓝 `#1D4ED8`、强调琥珀 `#D97706`、辅色青绿 `#0F766E`。
     - `nebula_slate`：图板底色 `#FFFFFF`、文字 `#1E293B`、主色靛蓝 `#4F46E5`、强调青色 `#0D9488`、辅色玫红 `#E11D48`。
     - `academic_ivory`：图板底色 `#FFFEFC`、文字 `#292524`、主色赤陶 `#B45309`、强调深蓝 `#1E3A8A`、辅色墨绿 `#166534`。
   - **图表制作精细度**：
     - 统一配置中文字体：`plt.rcParams['font.sans-serif'] = ['Noto Sans CJK SC', 'WenQuanYi Zen Hei', 'DejaVu Sans']` 与 `plt.rcParams['axes.unicode_minus'] = False`；避免使用缺失的生僻 Unicode 符号（如 `▸` 改用标准矢量绘制或 ASCII/中文标点）。
     - 去掉冗余顶部/右侧边框（`spines['top'].set_visible(False)`），添加清晰的**直接数值标注**、物理分区阴影（如宜居带/雪线/类地与巨行星分界）、单位与图例，拒绝粗糙默认样式！
     - 将每张图保存至 `/output/<meaningful_name>.png`（自动归档为 `figures/<meaningful_name>.png`），可在一次或两次 `sandbox_execute` 调用中分批精心生成。

3. **阶段 3 · 版式编排与视觉节奏（拒绝千篇一律文字墙）**：
   - **严禁连续两页使用相同的纯文字版式**！主动混排以下 **12 种**高表现力版式：
     - `title`：强视觉封面——推荐传入 1 张精绘封面主图 `image_path`，自动启用左右编辑式视觉封面（左排版、右主图）。
     - `metrics`：3–4 张大字号指标卡（大数字 + 标签 + 注解），配合底部 `callout` 一句话总览洞察。
     - `cards_grid`：**2×2 / 3 列 / 3×2 视觉特征卡片矩阵**（通过 `cards` 数组传入 `badge`、`title`、`value`、`body`），最适合展示多颗行星、多台望远镜、多维特征或案例对比！
     - `timeline`：**水平视觉进程 / 轨道顺序 / 历史里程碑轴**（通过 `timeline_items` 传入 `phase`、`title`、`detail`），最适合空间顺序、任务演进、物理演化阶段！
     - `hero_image`：**宽屏大图特写页**（大尺寸展示核心科学图件 + 底部 2–3 条关键看点卡片），让重磅可视化成为页面绝对主角！
     - `image_text`：左图右深度解读（62/38 黄金分割，右侧使用 `**核心词**：量化结论` 富文本格式，自动加粗高亮引导词）。
     - `comparison` / `two_column`：带彩色标题带与 VS 对比徽章的双栏深度对照卡，搭配底部 `callout` 总结差异本质。
     - `table`：出版级细线着色数据表（数值自动右对齐、首列加粗），搭配底部 `callout` 点出表中最值得注意的物理规律。
     - `section`：大气章节过渡页（仅在 10 页以上演示文稿中用于清晰分篇，一般 1–2 页为宜，切忌过多水页数）。
     - `bullets`：编号结构化要点卡（自动渲染为带 `01/02/03` 徽章的分层卡片，仍建议整套中不超过 1–2 页）。
     - `summary`：深色视觉收束页（编号核心结论 + 展望收尾）。
   - **文案与信息密度准则**：
     - 每一页标题要有**结论性**或**强信息量**（例如用「金星的失控温室效应：464 °C 远超水星」而非干瘪的「金星介绍」）。
     - 要点与卡片正文善用 `**加粗关键词**：核心数值与物理机制` 写法，系统会自动渲染双层字重与强调色。
     - 善用 `callout` 字段在关键页底部放一句「核心洞察 / 物理规律总结」。
     - 每页必须填写充实的 `notes`（演讲者逐页讲稿，80–200 字，包含衔接词、数据背景与口头解释）。

4. **阶段 4 · 生成校验与质量自检**：
   - 调用 `create_presentation` 时确保 `render_preview_sheet=true`，且 `slides` 中的每个 `image_path` 精确对应前序生成的 `figures/<name>.png` 文件名。
   - 检查工具返回的 JSON 审计字段：`verified`、`slide_count`、`preview_generated`、`embedded_images_count`、`missing_images`、`layout_distribution`、`quality_warnings`。
   - 若 `missing_images` 非空或出现严重 `quality_warnings`（如缺图、过多重复版式），必须修正后重新生成一次，确保最终产物零缺陷！
   - 在最终回复中清晰总结页数、配色主题、每页版式与配图亮点及核心数据出处；文件下载与预览卡片会自动展示在回复正下方，无需引导用户去翻找侧边栏（也可提一句可在「科研画布」全览）。
