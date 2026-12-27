# 苍穹数智系统 v2.8.6 科研画布专项预验收（基于 v2.8.5）

- 时间：2026-12-27 10:15（北京时间）。
- 验收基线：`f1cbac84f3afc68ccf56dfbd5bf5b58bce558880`（v2.8.5），验收了 Mac 工作区未提交的 Agent 专项优化及科研画布增量；未打新版本标签。
- 接续说明：原 Codex 任务因使用额度不足中断。保留既有源码和测试记录，补跑最后新增的脚本入口回归及完整浏览器全套。未提交、推送或发布，不删除或迁移业务数据。
- 前一阶段真实模型与外部检索的基线和对照结果见[Agent 专项验收](../../agent-optimization/20261227T005800Z/README.md)，本次不重复计量为新的真实模型测试。

## 用户要求与验收结果

| 需求 / 问题 | 实际改动与验收 |
|---|---|
| 沙箱不再是一级入口 | `ResultPanel.vue` 改为预览、文件、来源 3 个标签；单独打开工作区脚本后才提供显式运行入口。测试断言打开画布、选中脚本之前不加载沙箱能力，不自动运行；点击执行后仅产生一次请求。后台执行及回执保留。 |
| 文件预览准确、会话隔离 | 以运行 ID、文件 ID 绑定产物；`RunFilePreview.vue`、`DeckPreview.vue` 等分类型渲染。真实 PPTX、DOCX、PDF、PNG 文件经过隔离接口回放，PDF 延迟返回时先打开 Word 仍保留正确预览；原件下载逐字节一致。 |
| PPT 任务只在聊天展示成品 | `canvas-artifacts.ts` 优先演示稿，配图留在文件列表按需加载；专门要求原图时保留独立图件。浏览器验证只出现一个 PPT 卡片且没有提前请求 PNG；用户收起画布后新任务不强制打开。 |
| 最大化、切换与来源 | 验证点击最大化后宽度大于 1200px、Esc 恢复此前宽度并保持当前页；预览第 3 页内容正确；来源页显示 Gaia 来源；文件标签显示配图不显示重复总览。标签动画位置断言及截图已保存。 |
| 数据预览 | `CanvasTable.vue` 对表格排序与搜索保持字符串源编号精度；`library_parser.py` 对 CSV/TSV/XLSX 提供有限预览，不执行公式或解外部链接；测试覆盖缺失单元格和多行，真实 openpyxl 测试文件中的编号 `5853498713190525696`、数值、公式和第二张工作表正确。 |
| 保留总 Token | `TurnTracePanel.vue` 折叠时显示总量与用时；缓存命中是输入子集，不重复相加。168,458 Token 的回归通过，未上报时明确提示。 |
| 长会话和文件工作区状态 | `agent_run_store.py` 返回最新一批运行后按时间顺序显示，避免最近生成文件在长会话刷新后消失；脚本编辑时抑制自动刷新、切换作用域时使旧请求失效、禁止执行截断脚本。独立 PostgreSQL 恢复/补充等定向 4 项通过，未实际中断用户任务。 |

## 测试结果（均为实际记录）

| 项目 | 结果 | 证据 |
|---|---|---|
| 后端离线完整回归 | 953 通过、12 跳过、131 排除、3 子测试通过；284.25 s | `outputs/canvas/backend2.log`，Codex 中断前已完成 |
| 独立 PostgreSQL 恢复相关集成 | 4 通过，65.80 s | `outputs/canvas/afterpg.log`，Codex 中断前已完成 |
| 前端单元测试 | 24 文件、102 测试全部通过 | `outputs/canvas/unit4.log` |
| 前端 TypeScript/Vite 生产构建 | 通过，含既有大分块警告 | `outputs/canvas/build4.log` |
| ESLint、Ruff、OpenAPI 契约 | ESLint 0 警告；Ruff 404 文件格式一致；OpenAPI matches | `outputs/canvas/lint4.log`、`check.log` |
| 接续的定向浏览器回归 | 12/12 通过，38.5 s，包含新增显式脚本入口 | `outputs/canvas/p4.log` |
| 最新完整浏览器验收 | 74 通过、1 跳过、0 失败，3.2 min；与定向测试重叠，不累加 | `outputs/canvas/final-browser.log` |
| 本地服务 | 查询工作台 HTTP 200，健康检查 HTTP 200/ok，六项开发容器 healthy | 实际本地只读探活；后端及前端源码均绑定开发目录，自动重载，无须强行重启 |

初次后端全量出现 5 项隔离测试缺 Git 的环境问题，补齐临时测试环境依赖后重新通过。该次不是删除或屏蔽用例。浏览器全套的跳过项是 `container-live.spec.ts`（需要单独预置真实容器绘图历史）；不宣称通过。本次浏览器使用本机独立合成服务 18985 和前端 18573，真实生成的文档原件进行回放；没有在用户数据库创建测试对话。脚本执行入口的接口使用模拟回执，真实沙箱功能另见前阶段专项验收。

## 验收截图

- [PPT 成品与会话](ppt-only.png)
- [PPT 第三页](deck.png)
- [文件归档](files.png)
- [PDF 独立预览](fit-pdf.png)
- [最大化](maximized.png)

## 复跑与边界

在已有隔离服务就绪的前提下，从 `frontend/` 执行：

```sh
export ASTROAGENT_BROWSER_API_PORT=18985 ASTROAGENT_BROWSER_FRONT_PORT=18573 ASTROAGENT_BROWSER_EXTERNAL_FIXTURE=1
export ASTROAGENT_ACCEPTANCE_ARTIFACTS="$PWD/../outputs/opt285/glyph"
export ASTROAGENT_ACCEPTANCE_PUBLIC_PDF="$(find "$ASTROAGENT_ACCEPTANCE_ARTIFACTS" -name '*.pdf' | head -1)"
npm run test:browser -- agent-artifacts.spec.ts workbench.spec.ts agent-resume.spec.ts --timeout=30000
npm run test:browser -- --timeout=30000
```

原始文件、模拟回执及日志留在忽略目录 `outputs/`。未进行公网真实并发负载、实际生产账单、Office 原生内容排版专业审阅、真实设备多浏览器兼容及学院服务器更新验证；不能用隔离回放代替这些验收。AIP 镜像真实响应仍需恢复后复验，属于前阶段保留项。当前本地代码待用户验收，正式发布另行处理。
