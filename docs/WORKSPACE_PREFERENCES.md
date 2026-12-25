# 科研设置与项目偏好

## 保存与继承

- 个人设置位于 /settings。项目详情的设置页可覆盖科研、星表查询、模型与知识库、绘图和文献等默认值。选择“继承”清除该项覆盖。项目偏好、绘图预设、自定义文本和查询快照保存在浏览器，退出账号会清除这些本机私有数据。
- 在项目的科研参数中可导出 JSON，包含生效值、覆盖字段、模型和研究文本。分享前请检查自定义内容。复制项目设置会创建空项目，不复制对话、数据、协作关系和文档绑定。
- 开启跨设备同步后，通过 GET/PATCH /api/v1/workspace-preferences 读取与合并常用固定选项。首次开启且远端为空时上传本机选项，已有远端记录时优先读取远端值。写入时按字段合并。项目覆盖、文件与检索授权、通知权限、模型选择及自由文本不参与同步。
- 论文偏好在论文编辑器内单独管理，保留实时协作保存，定时快照可选。编译器仍为 XeLaTeX。快捷键逐项录入，有冲突时提示，只有修改过的项显示恢复图标。

## 操作指引和功能导览

登录后在 `/settings?section=guides` 搜索和回看模块指引。智能体、星表、公共图书馆、个人文献库、论文、图像库和项目分别使用 `guideAgent`、`guideCatalogs`、`guideLibrary`、`guideLiterature`、`guidePapers`、`guideImages` 和 `guideProjects`。公共图书馆启用后才显示对应指引。

导览进度按账号独立保存，不依赖常用选项的同步开关。未读时没有对应键。完成写入 `completed`，跳过或按 Esc 写入 `skipped`。服务端通过 `PATCH /api/v1/workspace-preferences` 合并单键，保留已经完成的进度。读取失败时暂停自动弹出，保存失败时进度仅在本次会话生效。

## 功能边界

| 入口 | 作用 |
| --- | --- |
| 工作台 | Ctrl+K 默认检索会话与项目。停止生成在单进程服务的下一次流式回调生效，已启动的计算任务需单独管理。 |
| 对话 | 自定义回答要求、默认数据源、Gaia 版本、误差展示、绘图工具、期刊、导出偏好及项目复现要求通过 response_preferences 传给模型。实际工具、版本、随机种子和单位以运行记录为准。 |
| 科研表格 | 预览按可识别的列名与单位换算，显示原单位与目标单位，保留原始数据。JD 与 MJD 按固定偏移换算。UTC 日期仅对显式标明 UTC 的列使用浏览器毫秒时间显示，不处理闰秒。 |
| 星表查询 | 交互预览最多 50 行，旧每页行数偏好不扩大预览。可选择保存最近一次手动查询条件和允许下载的单星表首屏结果，包含版本、校验值及时间。跨表 SQL 不保存结果页。导出沿用原查询和取数上限。 |
| 直接绘图 | Python 生成 PNG 与 PDF。图幅单位为英寸，PNG 最长边限制为 2400 像素。绘图弹窗显示实际 DPI。 |
| 通知 | GET/PUT /api/v1/workspace-preferences/alerts 管理模拟完成、失败、邀请和批注汇总。登录页面每分钟检查已订阅动态，免打扰按设备时间执行。邮件需配置邮件服务，独立按 1、6 或 24 小时扫描，最多回看七天。前沿简报沿用独立订阅。 |
| 隐私 | 文件与外部服务确认在工作台发送前执行，未覆盖所有第三方调用。可选本机记录最近 100 次回答的使用统计。自动归档在进入工作台时处理符合条件的独立会话。 |

## 开发环境

偏好首次写入时在账号 schema 创建 workspace_defaults，首次保存邮件订阅时创建 public.workspace_alerts。生产环境启用前需另行审批数据库变更。禁止把开发实例数据复制到生产环境。

前端入口为 WorkspacePreferences.vue、ResearchPrivacy.vue、ResearchAlerts.vue、PaperSettingsDialog.vue、ProjectOverview.vue，状态与格式化逻辑见 workspacePreferences.ts、researchProfile.ts、scientificDisplay.ts 和 workbenchShortcuts.ts。后端入口为 api/workspace_preferences.py、workspace_alerts.py、auth_mail.py、api/conversations.py。API 快照及前端类型由 scripts/generate_frontend_types.py 生成。
