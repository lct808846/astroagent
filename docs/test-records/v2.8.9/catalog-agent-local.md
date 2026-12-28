# 共享星表 Agent 本机回归

基线 3c080f4 加未提交工作区。Mac Docker Desktop，缓存后端镜像 cb4c68f9e89b6863e892、pgvector 0dd3149a06e4，临时 PostgreSQL，独立合成账号。没有操作生产环境或开发数据库。工作区同时有 PDF、文献库和版本更新，不属于本次修复。

## 权限与迁移

管理员新建天文星表时表单同时勾选摘要和样本。发布 API 在新数据集 INSERT 且完全省略 policy 时开启两项，远端导入也走此路径。显式策略（含部分字段）仍按原有保守默认校验，摘要关闭时不可开放样本。下载和复制沿用各入口原值。新版本保留原策略。列表占位数据无权作为授权依据。数据库 policy 是非空 JSONB，无列默认值。未对旧记录或其他数据域执行更新。

旧表如 M35 的 false 缺少来源证据，继续拒绝。建议管理员先按库导出公开星表 ID、版本、当前策略和历史审计，仅对确认允许的清单通过现有管理页保存。批量迁移需另行授权，备份且按 ID、原版本和原策略比对，跳过并发变更、归档、私有和来源不明记录，逐项记录前后值，回滚也需核对当前值。不得全库反转 false。

## 本机结果

- 后端 20 项通过，96.69 秒为整组测试耗时。pytest 覆盖 test_system_capabilities、test_catalogs_postgres、test_catalog_chat_plot、test_catalog_plot_selection，以及 test_identity_postgres 的双账号隔离、test_profile_postgres 的已知用量与续跑、test_agent_efficiency 的累计用量与重复回执。anyio 有 pytest 弃用提示。
- 使用登录、发布、会话 runs 入口和脚本模型，上传 meridian_a.csv，普通读者通过 system_load 加载 catalog_browse 后调用一次 system_catalog_directory(random_sample=3)，真实 PostgreSQL 返回三行。取消样本权限后返回 no_authorized_catalog_on_page。相同目录请求只回上次调用 ID。随机抽取限本页首个授权非空星表，最多 12 条，未声称全库均匀抽样。ORDER BY random() 对大表有扫描成本，尚无大表压测。
- 19 项 Vitest 通过，覆盖 markdown-answer、catalog-*、chat-catalog-cards。Chromium 的 catalog-entry-order 和 source-run-details 通过（新构建 5.1 秒）。首次启动旧 fixture 未就绪，预热后通过原测试。新增历史链接断言在旧 dist 复现外部域名，新构建通过。使用独立 outputs/aa-cat-FCiJgj 构建，前端 18942、fixture 18941。Ruff、vue-tsc、相关 ESLint 和 git diff --check 通过。
- 工具源码提供相对路径，未发现运行时代码包含假域名。旧渲染器接受模型提供的绝对链接。新目录返回 /catalogs/{UUID}，历史显式版本保留。Markdown 中符合详情路径的绝对链接按本站资源解析，不从请求 Host 拼接域名。仅验证了本地浏览器，不能从截图确定原模型响应或 ID 的真实性。

## 计量范围

公网报告为 31.88 秒、界面 222,379 Token、11 次共享星表调用（10 成功、1 失败）。本机没有该次逐请求 provider usage、原始 trace 或账本，不能判断该次是否重复计费。界面 TurnTracePanel 使用 trace.usage，RunDetailInspector 使用 run.usage。trace 按模型 span_id 去重，真实多轮输入会分别累计。合成流重复快照 112 只计一次，失败与成功两次恢复后合计 224。账本按 event_key 取累计最大值，历史 10 加续跑 20 更新为 27 后总数从 30 变为 37。没有改动计费逻辑。

脚本模型指定调用序列，不验证真实模型的自主选路或速度。浏览器验证与登录 API 验证分开执行。未连接真实供应商、未读取公网 M35、未验证公网和研究院部署，无法给出可比的实际 Token 或延迟降幅。后续应在授权环境用同模型、同可读表和同问题复测，按请求核对输入、缓存、输出、调用 ID、trace 与账本增量。未执行开发栈 Update，避免作用于同时修改的其他功能及持久库。
