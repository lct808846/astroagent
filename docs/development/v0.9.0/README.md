# V0.9.0 开发记录（非验收报告）

开始日期2026-10-30，最后编辑2026-10-31，基线 `4d92db2`。**实现代码、页面、候选文档与待运行材料已写入，未测试、未构建、未发布。**

开始时已有README、路线图及未提交的V0.9契约；副本与diff保存在 [baseline/20261030T121856195434Z](baseline/20261030T121856195434Z/baseline.json)。实现沿用既有科学工具、文档解析与来源规则，不用新关系重写旧科研数据。

| 部分 | 实现代码/材料 |
| --- | --- |
| 契约与存储 | `link_schemas.py` / `project_links.py`：用户引用、两端固定摘要、幂等与修订、失效与总览 |
| API | `api/links.py`：overview、过滤/分页、确认创建、备注更新和解绑 |
| 生命周期 | 项目/会话移动与删除、快照/流程/文档删除时写入失效标记；仍保留原数据删除语义 |
| 来源核对 | 复用知识库文件/位置校验；同一只读事务缓存避免重复读取/散列相同文件，不跨请求缓存有效性 |
| 归档 | `link_archives.py` 与格式4：固定七成员、两端/请求/软引用验证、ID重映射、完整/元数据边界 |
| Vue | `ProjectOverview.vue`及快照/流程/知识库入口，会话精确轮次跳转、确认上下文、分页与失效核对 |
| 维护 | `manage_data.py`：只显式备份或全新目录恢复；[操作稿](../../archive/OPERATIONS_V0.9.md)与[候选兼容契约](../../archive/V1_CANDIDATE_CONTRACT.md) |
| 后续验收材料 | `verify_v09.py --run`与[固定场景](integration_cases.json)，合成进程内集成；真实文献评估及平台实测仍待安排 |

## 本轮执行边界

用户约定开发阶段不主动测试。本轮只有读取/编辑源码文档、保存原始改动、源码格式化、生成OpenAPI/TypeScript和编写待运行材料。

没有运行pytest、Ruff检查、依赖/类型检查、前端测试/构建、评估/验收脚本、浏览器、应用启动、真实HTTP、联网或CI；没有安装依赖、迁移个人库、执行备份恢复、提交、推送、打标签或发布。旧测试源文件仅将最终升级预期适配schema5，未执行它们。

代码生成不运行应用lifespan。个人 `.astroagent/astroagent.sqlite3` 未操作。历史 `docs/test-records/v0.8.0` 及更早证据保持原样，未创建伪造的V0.9通过报告。状态见 [development.json](development.json)，后续见 [待验收清单](ACCEPTANCE.md)。

候选文档中的Windows/Linux/Node/Python/SQLite约束是支持目标，不是本版实测结果。V0.8合成检索成绩也不作为新真实文献评估结果。
