# 学院独立部署

学院服务器主动检查本公开仓库的 main 分支。无需向 GitHub 提供服务器密码，也无需开放 SSH 入站。只允许受信任人员合并到 main。合并后的应用能访问学院实例的数据。

## 首次安装

需要 Linux amd64、Docker、Compose v2.24.4 以上、Python 3.10 以上、wget、systemd。用 docker load 导入 compose.yml 引用的固定离线镜像。使用 containers/frontend/Dockerfile 的 development 阶段和本次提交的锁文件构建 firmament-node:jsdom27。前端镜像提供锁定的 Node 依赖，后端镜像提供 Python 运行环境。后端可用本仓库 containers/application/Dockerfile 的 backend 阶段按新版锁文件构建为 firmament-backend:pdf720。数据库镜像 firmament-pg:0dd3149a 为 compose.dev.yaml 指定的 pgvector 镜像。firmament-caddy:003a9780 对应 containers/gcp/docker-compose.yml 固定的 Caddy 镜像。

仅在新服务器、空库且获得初始化授权后，从源码根目录将 containers/college 复制到 college，执行 sudo bash college/init.sh。脚本在 /opt/firmament 创建独立的私有配置、首个版本和数据卷。保留 site.env、proxy_token 和数据卷。默认仅在回环地址提供网页，关闭注册，不带模型、邮件或 ADS 凭据。通过 SSH 将客户端 127.0.0.1 的 5173 转发到服务器 127.0.0.1 的 15173。先在受信任终端用项目的 dev_identity.py 建立本地预览账号。

## 自动更新

首次运行成功后执行 sudo bash college/enable-updates.sh。systemd 每五分钟检查一次 main 最新提交。只有同一 SHA 的 Tests 和 College deployment gate 两个 push 工作流都成功才下载源码。仅使用 src 和 frontend，服务端脚本、配置和数据库迁移由管理员单独维护。依赖清单发生变化时更新停止，先审核和刷新离线镜像。构建在断网容器内进行。新服务启动或探测失败会尝试切回之前的版本。服务器端结果见 sudo journalctl -u firmament-update.service 和 sudo cat /opt/firmament/current。GitHub 通过仅表示候选版本合格。历史版本保留在 releases，按磁盘容量安排清理。

暂停更新可执行 sudo systemctl stop firmament-update.timer。需要回退时由管理员在 /opt/firmament 执行 bash apply.sh 加已保留的提交 SHA。脚本不回滚数据库。

## 公网 HTTPS

先由网管确认固定公网 IPv4 的 TCP 80 和 443 独占转发到本机相同端口，确认账号和数据允许上线。默认不开放公网。使用项目的 IP 证书流程，保留 80 用于 ACME 验证和续期。暂停自动更新并备份 site.env。以管理员身份在 /opt/firmament 将 SITE 改成 https:// 加获批的公网 IP，设置 PUBLIC_HOST 为同一 IP，设置 LOCAL_HTTP=false。创建空文件 public.enabled，执行 bash apply.sh "$(cat current)"。从校外确认 HTTPS 证书、登录页和会话接口后恢复定时器。若证书失败，移走 public.enabled，恢复原 site.env 并重新应用当前版本。数据库不对外发布。不要把生产配置提交到仓库。
