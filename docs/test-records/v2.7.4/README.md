# v2.7.4 测试与发布记录

- 日期：2026-12-24（北京时间）
- 正式基线：v2.7.3，`633d3687b459883bd9f2d8267a85f60e1faecaa3`
- 输入：main `37ecb9cbf2de7c09a5891e92d07c1c8a1f29094d`，另含 N 体修复 `9f8dba5be884d141c1d09434fe813ff611f8ef71`。本地旧开发目录不被覆盖。
- 环境：GitHub Actions Linux Runner 的合成测试数据；学院和 GCP 正式站点分开核验。

## 已有证据（非本次候选的完整测试结果）
| 检查 | 被测提交 | 结果 |
|---|---|---|
| 双 HTTPS 入口、跨来源拒绝、现有身份隔离 | `dfbb6dea62360d89bb0744cf1f7fe5a7b7e0623d` | [Tests 51497473439](https://github.com/lct808846/astroagent/actions/runs/51497473439) 通过，[College gate 51497473507](https://github.com/lct808846/astroagent/actions/runs/51497473507) 通过 |
| N 体任务切换旧诊断修复 | `9f8dba5be884d141c1d09434fe813ff611f8ef71` | [Tests 50206323974](https://github.com/lct808846/astroagent/actions/runs/50206323974) 通过；真实站点回归待验收 |
| 顶栏版本号 | `37ecb9cbf2de7c09a5891e92d07c1c8a1f29094d` | 静态差异审查通过，仅删除 WorkspaceHeader.vue 中版本标签和专属样式；其它版本展示不变。真实界面待验收。 |

## 本次候选验收
候选源码提交：`7d95b6df352b8e2997a0d1f6c0649967b3f2fba6`。2026-12-24 14:50（北京时间）核对 [Tests 51528928892](https://github.com/lct808846/astroagent/actions/runs/51528928892)：**11 个作业全部通过，无失败作业。**

| 环境 / 检查 | 实际结果 |
|---|---|
| Python Linux：编译、Ruff、离线 pytest、依赖审计 | 通过 |
| PostgreSQL / 独立绘图：postgres 测试与 JUnit 门槛 | 通过 |
| 前端：npm 依赖审计、typecheck、lint、Vitest、构建、OpenAPI 生成检查、Playwright（含邮件导航/双入口） | 通过 |
| 8 个容器矩阵：后端、前端、PostgreSQL、入口、绘图执行器、沙箱、计算 Worker、LaTeX | 全部通过；真实 REBOUND/PeTar 双体、XeLaTeX A&A、沙箱科学运行时、内置图件分别在对应矩阵通过 |
| 条件跳过 | 非对应容器矩阵的专项步骤按配置跳过；真实上游 live 用例不在本次离线流程内 |

本次记录更新仅涉及测试文档。main 的 Tests 与 College deployment gate、正式标签工作流及真实站点专项验收仍待完成，不能据候选 CI 判定实际部署成功。

专项步骤：打开查询工作台验证品牌名称仍显示、版本号不显示；确认首页页脚与设置版本显示 2.7.4；切换两条已完成 N 体任务，确认新任务加载前不显示旧诊断；检查 PDF 空白页/损坏内容流；验证学院 LAN 和公网 Host/Origin 独立同源及跨来源拒绝。

## 生产验收（尚未执行）
- GCP：正式工作流镜像摘要、部署报告及公网首页、登录和匿名拒绝；不修改现有账号数据。
- 学院：核对实际安装 SHA、LAN 健康与原账号、`dev.siderfolio.com` 是否指向同一现有实例。源码中支持双入口不代表主机已应用配置。若无法访问内网，明确记录未验证。
