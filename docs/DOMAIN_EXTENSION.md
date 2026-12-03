# 多领域扩展说明（v76）

## 1. 架构

本站的数据库功能分为三层：

| 层 | 内容 | 位置 |
|---|---|---|
| 通用数据层 | 分组与成员、数据集、版本、列与单位、导入导出、逐列筛选、任务中心、资源下载、通用图表（散点、直方图、密度、列统计） | `catalog_*` 模块 |
| 领域注册表 | 登记每个领域的标识、schema、接口前缀、导航文字、专用图表、专用权限动作 | `src/astroagent/domains.py`，接口为 `GET /api/v1/domains` |
| 领域模块 | 领域专用的元数据、检索、图表和外部数据源 | 天文：坐标检索、ADQL、交叉匹配、Gaia / VizieR、天区图和色星等图 |

**原则**沿用早期规划：增量扩展、向后兼容、显式版本。新增领域不修改已有领域的数据和行为。

## 2. 存储约定：每个领域一个 schema

- 天文：`astronomy_catalog`，保持不变。
- 新领域：`<key>_catalog`，例如 `ecology_catalog`。
- 每个 schema 都执行 `REVOKE ALL ... FROM PUBLIC`，可以按领域单独授权、备份、停用。
- 通用表结构在各领域之间保持一致；领域专用数据放在附加表或 `domain_meta` 中。

## 3. 新增一个领域的步骤

1. **确定标识**：小写字母开头，2～32 位，例如 `ecology`、`culture`。
2. **复制模板**：`cp -r docs/domain-templates/ecology docs/domain-templates/<key>`，修改其中的名称。
3. **元数据**：在 `meta.py.tmpl` 中定义领域字段。尽量采用该领域的国际标准，例如生态用 Darwin Core，文化遗产用 Dublin Core 或 CIDOC-CRM。
4. **建表**：通用表由参数化后的通用建表语句生成；领域附加表写入 `migrations/` 中的新编号文件。
5. **注册**：把注册项复制为 `src/astroagent/domains_<key>.py`，先保持 `enabled=False`。
6. **权限**：领域专用动作名统一加 `permission_prefix`，例如 `eco_map_query`；通用动作名不加前缀。
7. **专用接口**：实现 `api.py.tmpl` 中的约定，在 `main.py` 中注册路由。
8. **前端**：新增路由页面；导航文字、默认分组名一律从 `/api/v1/domains` 读取，不写死在组件里。
9. **图表**：在注册项的 `plot_kinds` 中声明，绘图弹窗据此显示可用的图表类型。
10. **验收**：通过第 7 节的清单后，把 `enabled` 改为 `True`。

## 4. 元数据约定

- 通用字段（机构、来源、引用、采集日期、覆盖范围、文件、格式、sha256）所有领域共用，不重复定义。
- 领域字段放在 `domain_meta` 中，并带上领域标识和版本号，例如 `{"domain": "ecology", "v": 1, ...}`。
- 天文现有的 `coordinates`、`band` 等字段保持原位置，不迁移，以兼容旧数据和旧接口。

## 5. 各领域需要特别注意的问题

**生态**

- 坐标系固定为 WGS84（EPSG:4326），和天文的天球坐标系完全不同，不能复用天文的锥形检索。
- 地图检索要处理跨 180° 经线的范围。
- 珍稀、濒危物种的精确位置需要模糊化后再公开，模板中用 `sensitive_species` 标记。

**民族文化**

- 以文本、图片、音视频为主，需要媒体资源的存储和预览，而不只是表格。
- 需要多语言字段，包括少数民族语言文字和转写。
- 涉及社区知识时，应记录来源社区、授权范围和使用限制，可参考 CARE 原则（集体利益、控制权、责任、伦理）。默认不公开，按授权逐项开放。

## 6. 接入前需要改造的通用代码

以下清单由脚本自动扫描生成（生成时间见文末）。写死天文 schema 名的地方，需要改为从领域注册表取 schema 名；写死“天文”文字的地方，需要改为从注册表读取或改用中性的说法。

| 层 | 文件 | 内容 | 次数 |
|---|---|---|---|
| 后端 | `src/astroagent/api/catalogs.py` | astronomy_catalog | 4 |
| 后端 | `src/astroagent/catalog_advanced.py` | astronomy_catalog | 2 |
| 后端 | `src/astroagent/catalog_agent.py` | astronomy_catalog | 1 |
| 后端 | `src/astroagent/catalog_analysis.py` | astronomy_catalog | 1 |
| 后端 | `src/astroagent/catalog_remote.py` | astronomy_catalog | 1 |
| 后端 | `src/astroagent/catalog_service.py` | astronomy_catalog | 1 |
| 后端 | `src/astroagent/catalog_store.py` | astronomy_catalog | 92 |
| 后端 | `src/astroagent/catalog_tasks.py` | astronomy_catalog | 15 |
| 前端 | `frontend/src/components/AppearanceSettings.vue` | “天文”文字 | 2 |
| 前端 | `frontend/src/components/AttachmentButton.vue` | “天文”文字 | 1 |
| 前端 | `frontend/src/components/CatalogComparison.vue` | “天文”文字 | 1 |
| 前端 | `frontend/src/components/CatalogImageViewer.vue` | “天文”文字 | 1 |
| 前端 | `frontend/src/components/CatalogPicker.vue` | “天文”文字 | 1 |
| 前端 | `frontend/src/components/CatalogPolicyActions.vue` | “天文”文字 | 4 |
| 前端 | `frontend/src/components/CatalogSqlWorkbench.vue` | “天文”文字 | 1 |
| 前端 | `frontend/src/components/ChatCatalogCard.vue` | “天文”文字 | 7 |
| 前端 | `frontend/src/components/ChatTableAnalysisCard.vue` | “天文”文字 | 2 |
| 前端 | `frontend/src/components/ProjectManageDrawer.vue` | “天文”文字 | 2 |
| 前端 | `frontend/src/components/ResultPanel.vue` | “天文”文字 | 1 |
| 前端 | `frontend/src/components/TableResultPanel.vue` | “天文”文字 | 3 |
| 前端 | `frontend/src/components/TurnTracePanel.vue` | “天文”文字 | 1 |
| 前端 | `frontend/src/views/AdminWorkspace.vue` | “天文”文字 | 2 |
| 前端 | `frontend/src/views/App.vue` | “天文”文字 | 9 |
| 前端 | `frontend/src/views/CatalogWorkspace.vue` | “天文”文字 | 14 |
| 前端 | `frontend/src/views/LiteratureWorkspace.vue` | “天文”文字 | 5 |
| 前端 | `frontend/src/views/ProfileWorkspace.vue` | “天文”文字 | 1 |
| 前端 | `frontend/src/views/SettingsWorkspace.vue` | “天文”文字 | 8 |
| 前端 | `frontend/src/api/catalogs.ts` | “天文”文字 | 1 |
| 前端 | `frontend/src/api/tables.ts` | “天文”文字 | 2 |
| 前端 | `frontend/src/stores/appearance.ts` | “天文”文字 | 3 |
| 前端 | `frontend/src/stores/attachments.ts` | “天文”文字 | 1 |
| 前端 | `frontend/src/types/generated.ts` | “天文”文字 | 1 |

建议的改造顺序：

1. `catalog_store.py` 的建表语句和 SQL 改为以 schema 名为参数，其他模块通过它访问数据，不直接写 schema 名。
2. 通用接口增加领域参数，或按领域挂载同一套路由。
3. 前端文案逐个替换。纯天文功能（如锥形检索、色星等图）中的“天文”字样可以保留。

## 7. 新领域上线前的验收清单

- [ ] 注册通过校验：标识、schema、接口前缀、路由不与已有领域冲突，并设置了权限前缀
- [ ] 天文领域的全部功能回归测试通过，行为不变
- [ ] 新 schema 已回收 PUBLIC 权限，跨领域无法互相读取数据
- [ ] 默认分组名、导航文字均来自注册表
- [ ] 敏感数据（濒危物种位置、社区授权内容）的公开范围符合要求
- [ ] 备份与恢复可以按领域单独执行


---

扫描生成时间：2026-12-02 17:27


## 8. 农业演示领域（v77）

为验证扩展能力，系统登记了农业领域（`agriculture`）：

- 数据存放在独立的 `agriculture_catalog` schema，由管理员在“农业数据库”页面点击安装生成。建表语句与天文完全相同，由连接层映射（`catalog_domain.py`）改写 schema 名。
- 通用接口挂载到 `/api/v1/agriculture` 与 `/api/v1/admin/agriculture`；天文专用接口和后台任务返回“暂不支持”。
- 演示数据 `docs/demo-data/agriculture_field_trial.csv` 由固定随机种子生成，**是模拟数据**，仅用于演示，不代表真实田间观测。
- 停用：把 `domains.py` 中农业注册项的 `enabled` 改为 `False` 并重启后端。数据保留在独立 schema 中，不影响天文。
- 注意：后端启动时只对天文执行结构升级；将来通用表结构变化时，农业需要重新点一次安装（语句均为 IF NOT EXISTS，可重复执行）。
