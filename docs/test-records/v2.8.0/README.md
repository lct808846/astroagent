# AstroAgent v2.8.0 测试与发布验收记录

## 范围与环境

- 候选版本：`2.8.0`；开发工作树基线 `b4d2f1da9cec58cf2f96ce1913dd36485ef0375a`，本地验收代码提交 `739bed172c6cdcc422b9dd95e9a22889e5d10a12`（后一提交仅补充验收记录），候选 CI 提交 `26748042942288350bcccd2ba93ab078db219026`， [Tests #51767683988](https://github.com/lct808846/astroagent/actions/runs/51767683988) 于 2026-12-25 通过 11/11 个作业；本次随后的提交仅补充 CI 验收记录。
- 2026-12-25，Apple Silicon macOS / Docker Desktop linux/amd64 开发镜像；前端 Node 24、Vue/Vite、Vitest，后端 Python 3.12.13，隔离 PostgreSQL/pgvector。所有写操作测试使用一次性容器和合成数据，未测试真实账户数据或变更生产库。
- 本地运行状态与测试结果分开记录。本机实际模型尚未配置，不把合成模型、静态检查或浏览器页面探活等同于真实大模型端到端验收。

## 本地验收（截至 10:03 UTC）

| 项目 | 结果 | 证据与限制 |
| --- | --- | --- |
| 开发启动 | 6/6 healthy | frontend / backend / postgres / compute-worker / plot-executor / latex-compiler，5173 可访问 |
| 前端 ESLint | 通过 | 先发现首页两处空行告警，修复后 0；后续字号更改需 CI 最终复核 |
| Vitest | 17 文件，66 用例通过 | 含 5 个新增欢迎语测试，验证周末、周一、中英文、原文案和轮换 |
| 生产构建 | 通过 | Vue TypeScript + Vite；存在非阻断性大 chunk 警告 |
| 最终 Python 静态检查与契约 | 通过 | Ruff check、372 文件 format --check、实际 OpenAPI JSON 与快照一致；TypeScript 生成一致性由 CI 独立复验 |
| 后端定向用例 | 9 通过，1 deselected | 50 行预览、旧快照导出、学科分类与 EPUB 解析 |
| 后端完整离线测试（首轮） | 781 通过、7 失败、6 跳过、121 deselected | 首轮镜像缺少 Git、部分仓库文件未复制导致失败，完整工作树、Git 可用后复验全部通过，见下一行 |
| 后端完整离线复验 | 790 通过、6 跳过、121 deselected | 真实工作树、Git 环境齐备；迁移备份先于写库及读验失败不执行迁移的测试均通过。跳过：reportlab 未安装、Windows 专属、公开 PDF fixture 与大文件 opt-in；无失败 |
| PostgreSQL 身份边界 + 公共图书馆 | 40 通过、1 deselected | 原件私有隔离、普通成员不可审核、退回/修订/发布冲突、阅读下载、收藏幂等、下架及旧链接权限；一次性测试数据库 |
| 迁移演练 | 通过 | 全新合成库，应用角色 astroagent，pg_dump -Fc → pg_restore 完整读取 → 事务迁移；核对原合成用户 1 条不变、新增 5 张表、schema 所有者 astroagent、发布视图与初始化函数存在；未执行真实生产库迁移 |
| Mac Edge 真机 | 部分通过 | 七个动态场景播放、按视区暂停、鼠标视差、登录粒子效果、设置同步行左对齐、工作台周末欢迎语显示；尚无全面真机移动端、实际 AI 生成、真实协作或外部天文服务验收 |
| 浏览器自动化 | 46 通过、2 跳过、0 失败 | 独立 Playwright Chromium / 合成模型，6 分钟；跳过真实隔离绘图容器及已有 PDF 原件测试（需另设环境）。已生成 5 张新版截图。论文、个人文献与公共图书馆截图使用契约一致的只读展示夹具（不作为后端验收证据） |

## GitHub 候选持续集成

[Tests #51767683988](https://github.com/lct808846/astroagent/actions/runs/51767683988) **11/11 通过**。Python 静态检查、离线测试、PostgreSQL 验收、前端类型/单元/浏览器检查（含邮件导航）、API 生成契约、依赖审计，以及 backend、frontend、plot-executor、latex-compiler、postgres、ingress、sandbox、compute-worker 八类镜像检查全部成功。后续 main 和正式 Release 的部署结果以相应 Actions 报告为准。

## 发布前条件

1. 当前完整候选提交的 CI（Python 静态检查与离线测试、PostgreSQL 接受测试、前端类型/单元/浏览器检查、依赖审计与科学计算回归）通过。
2. 按 v2.8.0 已授权的迁移范围，对生产库做私有备份并验证归档可读；由应用 schema 所有者执行 `0002_library.sql`，核对五张新表及视图、函数，不删除已有业务数据。迁移失败则停止更新，不清空或覆盖数据库。
3. 正式标签指向已验收 main，核对 GCP 发布工作流、实际运行版本、HTTPS 及匿名权限；学院服务器独立检查，CI 成功不能作为学院部署成功的证据。
4. 独立记录真实服务未验项；不把合成数据结果表述为真实科研结果。
