# V2.8.0 开发实施记录

从 `2.7.4` 升至开发版本 `2.8.0`，Python 包、前端包、锁文件和 OpenAPI 已同步。M1 至 M4 的代码开发与本机开发库迁移已完成。功能验收、生产迁移和正式发布均未执行。验收条件见[开发计划第 6 节](../../PROJECT_PLAN_V2.8.md#6-发布验收清单)。

## 本机可用范围

在仓库根目录运行 `./scripts/dev-mac.sh -Action Update` 成功。开发入口为 [127.0.0.1:5173](http://127.0.0.1:5173)。版本更新前已核对计算队列为空。重建 frontend、backend、compute-worker 和 plot-executor，复用 postgres 和 latex-compiler，六个容器均报告健康。运行容器内的前端包、后端源码与已安装 Python 包版本均为 `2.8.0`。

本机已启用[公共图书馆](http://127.0.0.1:5173/library)和[个人文献库](http://127.0.0.1:5173/literature)的私人附件。后端容器以只读方式连接 `astroagent_dev`，按 `GET /api/v1/library/status` 的逻辑核对到 `private=true` 和 `public=true`。尚未使用登录账号执行读写验收。未迁移的其他实例保留原个人文献功能，隐藏附件、投稿、共享馆藏入口和公共图书馆导览。

## 受保护路由与契约

沿用登录、账号审批和写操作 CSRF 校验。公开页面及匿名 API 清单未扩大。以下 API 路径均相对 `/api/v1`，完整字段见[生成快照](../../../frontend/openapi.json)与[前端类型](../../../frontend/src/types/generated.ts)。

| 页面 | API 与行为 |
| --- | --- |
| `/catalogs/:catalogId?` | `POST /catalogs/{catalog_id}/preview?version=…` 与 `POST /catalogs/preview/{sql,region,match,match/multi,position-match}`。单表按条件和排序最多取 51 行，响应最多 50 行。未知总数返回 null。保留原分页、导出、复制及分析接口。 |
| `/library/:editionId?` | `GET /library/editions` 和 `GET /library/editions/{id}` 仅展示已发布版本。目录每页 20 条。按学科、类型、格式或关键词筛选。 |
| 我的投稿 | `POST /library/inspect` 解析原件。`POST /library/submissions` 上传或经 `/from-private/{file_id}` 创建投稿副本。`GET /library/submissions/mine` 查看状态。PATCH 更新书目与授权，POST 到 `/{id}/withdraw?revision=…` 撤回。更换文件需重新投稿。 |
| 管理员审核 | `GET /admin/library/submissions` 查看队列，`POST /admin/library/submissions/{id}/decision` 核对修订、校验值和待审状态后处理。直传复用投稿与审核两步，发布失败时可到队列核对。`PATCH /admin/library/editions/{id}` 更正、合并或下架。 |
| `/literature/:itemId?` | `/literature/files`、`/literature/items/{id}/files` 和 `/literature/items/{id}/classification` 管理个人原件和分类。`/literature/library-links` 按版本关联书目，不复制原件、笔记或项目数据。下架后保留私人书目。合并版本不自动改写用户关联。 |
| 在线阅读和下载 | `GET /library/files/{id}/preview` 和 `/download` 根据 `scope` 核对发布状态、投稿权限或当前账号私有文件。原件支持单个字节区间，响应禁止缓存。PDF 阅读器目前加载整份文件。EPUB 按章获取重排纯文本，插图和原排版保留在下载文件中。 |
| `/settings?section=guides` | 首次提示和回看共用双语步骤与示例动画，支持暂停、重播和减少动效。演示使用本地示例。进度写入[工作区偏好](../../WORKSPACE_PREFERENCES.md)。 |

单表预览跳过精确计数。多表天区查询按当前选中表请求。匹配仍处理原输入，仅截取最终预览。排序、聚合及匹配仍可能扫描大量数据。尚未测量耗时、读块和传输量。

## 数据库启用和回退

2026-12-25 已在授权的 macOS 本机 `astroagent-dev` 项目核对 `astroagent-dev_postgres_data` 卷与 `astroagent_dev` 数据库。迁移前使用 `pg_dump -Fc` 备份到本机受限目录 `.astroagent/dev/backups/`，完整读取归档并核对 SHA-256，未进行恢复演练。应用角色 `astroagent` 执行 `0002_library.sql` 并提交事务。迁移后以只读方式确认 5 张新表、发布视图及私库初始化函数权限。初始已发布馆藏为 0 条。未批量改写私人书目或附件。

### 其他实例的启用条件

1. 先在独立合成数据环境验证[增量 SQL](../../../migrations/0002_library.sql)。检查目标库、应用角色、现有 `public.auth_users`、备份与恢复能力。实际开发库或生产库迁移需分别获得授权。启动与更新脚本不会执行该 SQL。
2. 授权后由应用 schema 所有者在核对过的目标库执行该事务。它创建 `research_library` 下的作品、版本、文件、投稿、事件、发布视图及私有表初始化函数。首次私库写入由调用者在当前账号的 `aa_*` schema 建立附件、分类和版本关联表。既有个人书目不自动公开。
3. 原件以 PostgreSQL BYTEA 保存。单文件上限 32 MiB，EPUB 展开上限 80 MiB，解析结果上限 12 MiB。解析使用限时子进程和本地中英文词表，扫描件可能需要补录。私有附件占用个人容量。每账号未发布投稿上限 512 MiB，含退回与撤回副本。每后端进程最多 8 个并发传输，每账号每小时 512 MiB。多进程间不共享计数。
4. 停用公共馆藏时向后端进程传入 `ASTROAGENT_LIBRARY_ENABLED=0`，保留私人附件、关联、原件和审核事件。前端构建或开发环境可分别设置 `VITE_CATALOG_PREVIEW=0` 退回旧查询接口并继续限制首屏行数，或 `VITE_AUTO_GUIDES=0` 仅保留手动回看。配置变化需使相应进程重新加载。

## 待验收

- 已执行 `python scripts/generate_frontend_types.py`。本轮未执行类型检查、静态检查、前端生产构建、测试或浏览器验收。
- 新增 [预览边界用例](../../../tests/test_v28_preview.py) 和 [分类、身份隔离、投稿与收藏用例](../../../tests/test_v28_library.py)。身份用例只允许使用独立测试库与合成数据。
- D01 至 D04、L01 至 L07（含 L01a、L03a）、G01 至 G03 全部待验收。重点覆盖完整匹配、科学结果与来源、撤回和并发审核、账号注销、分段访问、容量、备份恢复与旧文献流程。
- UI 待验收项包括中英文、明暗主题、窄屏、键盘焦点、读屏标题、减少动效、弹窗避让、顶部通知和格式选择。正式发布前另行归档验收证据。
