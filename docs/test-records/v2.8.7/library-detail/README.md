# 公共馆藏详情 · 本地验收（v2.8.7 未发布候选）

- 日期：2026-12-27（北京时间）；基线：v2.8.6 `4e1dab8d30f8442844b32aee4c8d2df3efffad21`，加本地未提交增量。
- 环境：MacBook Air M5、本地 Chromium；生产构建静态服务与合成 API fixture 独立于日常开发数据库。全部演示书目、账号及 DOI 为合成，不修改真实馆藏或公网环境。
- 范围：`LibraryWorkspace.vue`、`LibraryReview.vue`、`LibraryReader.vue` 与 `library-v3-review.spec.ts`，无 API 契约或数据库迁移。

## 变更与结果

| 验收项 | 结果 |
| --- | --- |
| 2048×1174 桌面详情主体居中、约 1030px 单列阅读卡片；左侧索引、筛选、切换、返回均保留 | 通过 |
| 1440×900 浅色、390×844 深色窄屏、标题长文换行、无横向溢出 | 通过 |
| 主阅读操作突出；多格式优先 PDF，仍可切换 TXT 等格式；下载与收藏为次级操作 | 通过 |
| 馆藏管理收纳为右上角可键盘操作菜单；普通成员无管理入口；编辑对话框和投稿审核不变 | 通过 |
| DOI 真实标识展示，非 DOI 保留原始标识符；没有独立期刊及摘要字段则不虚构 | 通过 |
| 个人文献库、公共馆藏详情、筛选、投稿、撤回、审核、摘录、导航、入场动效与减弱动效回归 | 通过 |

- TypeScript / Vite 生产构建成功；ESLint 0 警告。
- Chromium `library-v3-review.spec.ts`：16/16 通过，21.0 秒，[原始报告](browser-report.json)。
- 最终合并 trace 用量回执变更后，以项目指定 Node 24.15.0 Docker 镜像离线执行 Vitest：24 文件 103/103 通过。Mac 主机 Node26.15.1 不符合规范，第一次运行出现 17 个测试环境相关失败（Node24 重跑全部通过），不计入最终通过证据。

- 最终全站 Chromium 82项：81通过、1跳过、0失败、0 flaky（191.26 秒）。有条件跳过项为 `isolated container plot history works on desktop and narrow screens`，需另行启用真实绘图容器。包含真实合成 PPTX/PDF/DOCX/PNG 文件回放。[完整浏览器报告](full-browser-report.json)。

## 视觉证据

- [深色桌面 2048×1174](detail-obsidian-2048.png)
- [浅色桌面 1440×900](detail-emerald-1440.png)
- [深色窄屏 390×844](detail-obsidian-390.png)
- [馆藏管理菜单](detail-menu-obsidian-2048.png)

## 复验边界

合成 API 验证不等价于公网真账号权限与真实馆藏更新。未执行真实文献下架、合并、数据库写入、实体设备多浏览器验证或公网发布。截图与浏览器报告仅记录本机候选 UI。
