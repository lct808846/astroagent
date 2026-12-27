# 旧版 Compose 部署归档（V1.5–V2.0）

本目录保留旧 Windows/Docker Desktop 和旧版容器数据的兼容启动及维护资料，**不用于当前 Mac 日常开发、GCP 正式发布或研究院服务器部署**。当前入口在仓库根 [compose.dev.yaml](../../compose.dev.yaml)，现行流程见 [开发与发布手册](../../docs/DEVELOPMENT_AND_RELEASE.md)。GCP 和研究院分别使用 [GCP 配置](../gcp/README.md) 与 [研究院配置](../college/README.md)。

## 文件

| 历史配置 | 原用途 |
|---|---|
| `compose.yaml` | v1.5 基础服务与数据卷 |
| `compose.plotting.yaml` | 旧内部绘图 broker |
| `compose.identity.yaml` | v1.6 认证覆盖 |
| `compose.compute.yaml` | v1.7 可选计算 Worker |
| `compose.mcp.yaml` | v1.8 MCP 传输选项 |
| `compose.v19.yaml` / `compose.v20.yaml` | 旧版本镜像覆盖 |
| `compose.gpu.yaml` | Windows/Linux NVIDIA Ollama 的可选 GPU 资源 |

归档配置内容保持原样，旧调用工具现在显式使用 **仓库根目录** 作为 `--project-directory`，避免构建上下文、密钥和 bind mount 相对位置随目录移动而改变。不要直接在旧目录内用默认 Compose 启动；从项目根目录调用对应归档工具，并确认既有旧版实例及私有配置匹配后按历史文档执行。不得把旧 Compose 用来维护现在的日常库或生产服务器。

- 旧启动：[containers.ps1](containers.ps1)（仍是 Windows 专用，仅兼容历史环境）。
- 旧容器备份/恢复：[container_database.py](container_database.py)。
- 旧配置准备：[prepare_container_deployment.py](prepare_container_deployment.py)、[lock_container_images.py](lock_container_images.py)。
- 旧身份备份的受保护脚本路径 [scripts/identity_backup.py](../../scripts/identity_backup.py) 保留，内部引用已指向此目录；不另改 GCP 受信发布白名单。

历史操作说明从 [历史文档索引](../../docs/archive/README.md) 查阅。历史版本 Git 标签保留原路径，当前检出版本的新路径见本页。对真实旧数据的备份、停止、恢复或迁移均不因本次归档而被执行或授权。

## 归档验收（2026-12-27）

- 使用独立合成 env 和仓库根 `--project-directory`，比较归档前后的 `docker compose config --format json`：默认 profile 6 服务/4 卷、全 profile 9 服务/4 卷，解析后的 JSON 完全一致。
- PowerShell 脚本语法解析通过；迁移的 Python 工具语法通过；隔离容器 `tests/test_plot_desktop_boundary.py` 10/10 通过（1 个既有 pytest/AnyIO 兼容警告）。首次测试缺少挂载合成脚本，补挂后通过。
- 当前 `compose.dev.yaml`、Mac 启动脚本、GCP 和研究院配置保持原样；没有启动旧环境、执行真实备份或修改业务数据。Windows 实机旧环境未重新启动。
