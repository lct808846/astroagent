# V3.0 人工反馈修复记录

本记录对应《副本V3.0测试Bug1》和后续 Gaia DR4 要求。未发布版本，未执行功能验收。

## 改动与复核路径

| 模块 | 主要文件 | 待验收行为 |
| --- | --- | --- |
| 查询工作台 | `WorkbenchStarters.vue`、`catalog_agent.py` | 天体、检索、分析和绘图使用可读的内置星表及版本，无需附件。交叉匹配按同目标、不同来源优先，在候选中最多试算 8 对，只有 2 角秒内存在实际匹配才生成问题。 |
| Gaia | `gaia.py`、`schemas.py`、`catalog_remote.py`、`mcp_client.py`、`table_service.py`、`ResultPanel.vue` | 新查询及备用服务使用 DR4，保留原始历元、单位和字符串源编号。旧结果保留原发布版，不把旧编号当作新编号。 |
| 数据表 | `table_store.py`、`projects.py`、`ProjectSections.vue`、`TableResultPanel.vue` | 已有同名表时再次保存，核对版本号、项目汇总、资料页和数据表列表。知识库读取失败时仍应显示可用的表。 |
| 巡天目录 | `catalogSurvey.ts`、`CatalogWorkspace.vue`、`CatalogPicker.vue`、`CatalogComparison.vue` | 自动识别来源和发布版，未知或冲突归未分类。核对分类说明和实际总数，单次天区查询仍最多 10 张。保留原管理分组。 |
| 扩展数据库 | `ExtensionWorkspace.vue`、`WorkspaceHeader.vue`、`domains.ts` | 低空、生态、医学仅展示占位，没有导入数据。 |
| 图像 | `api/projects.py`、`image_service.py`、`ImageLibrary.vue`、`ProjectImages.vue` | 筛选后单选或多选保存，项目内按目标、波段、日期、坐标和备注搜索。保存引用及原始摘要，读取时重新核对图像可见性和下载权限。移除引用保留源图。 |
| 文献全文 | `literature_store.py`、`literature_fulltext.py`、`LiteratureImportDialog.vue`、`LiteratureKnowledgePanel.vue` | 本地 PDF 默认关联项目，可取消。DOI 与 Zotero 同步按可用标识获取已授权附件、arXiv 或 Europe PMC 开放全文。无可用原文则保留书目并提示。批量书目导入不拉取附件。 |
| 文献格式与分类 | `library.py`、`library_parser.py`、`LibraryUpload.vue`、`LibraryFilters.vue` | PDF、EPUB、DOCX 上传上限 100 MiB。TXT、MD、TeX、HTML 上限 10 MiB。非 PDF 提供纯文本预览。解析、索引和账号配额独立生效。个人库和公共馆均按天文、大数据、医学、生态、低空、计算机及其他学科筛选。 |
| 文献页面 | `LibraryWorkspace.vue`、`LiteratureWorkspace.vue`、`LibraryOverview.vue`、`api/library.py`、`main.py` | 核对四个总览、双主题、手机布局、纸张阅读区和跨库导航。投稿显示投稿人，待审记录可撤回或由审核人退回。授权依据选填，保留分享确认。已移除前沿订阅与简报入口、接口和调度，保留既有历史数据。 |
| 论文协作 | `chat_paper_execution.py`、`conversation_service.py`、`tool_catalog.py` | 用明确的个人文献全名、DOI 或 bibcode 及协作论文标题写入 BibTeX。验证只读角色、重复记录、同名和冲突时的行为。 |

可在对话中输入“请将个人文献库中的《文献全名》加入论文《论文全名》的参考文献”。默认通过 `\nocite` 列出文献，不替作者编写论述。另可明确追加“，并在引言第二段插入引用”。写入沿用协作服务，书目与正文分步更新，正文定位发生冲突时保留已写入的书目并报告。

Gaia 字段依据 [ESA DR4 文档](https://gea.esac.esa.int/archive/documentation/GDR4/) 和 [Gaia@AIP 主表](https://gaia.aip.de/metadata/gaiadr4/gaia_source/)。新主表为 `gaiadr4.gaia_source`，参考历元为 J2017.5，采用 `astrometric_params` 和 `unreliable_astrometry`。

## 本机状态

- 已按授权核对 macOS 本机 `astroagent-dev_postgres_data` 卷和 `astroagent_dev` 数据库。已创建权限为 0600 的自定义格式备份，读取归档目录并完整解码，未执行恢复演练。
- 已使用表所有者角色执行 [0003_library_formats.sql](../../../migrations/0003_library_formats.sql)，事务提交后核对 `files_format_check` 已验证且包含七种格式。其他实例的结构未改变。
- 已同步 `frontend/openapi.json` 与 `frontend/src/types/generated.ts`。本机开发更新复用了前后端镜像，重建了绘图执行器。六个开发容器均报告健康，入口为 [本机工作台](http://127.0.0.1:5173)。
- 已补充回归用例。按仓库开发规则未运行测试、类型检查、浏览器验收或外部服务联调。未提交、推送或部署。
