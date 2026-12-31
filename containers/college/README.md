# 研究院独立部署

## 当前正式镜像部署（单实例）

研究院当前使用独立的 `/opt/firmament-live` 和 Compose 项目 `firmament-live`，两个 HTTPS 入口共享同一应用、数据库及账号。维护现有 root 管理的 `site.env`、`release.env`、`compose.yml`、`live.yml`、`research.json`、数据卷和证书。原有 `/opt/firmament` 主分支源码部署属于历史兼容，不应在当前服务器再次初始化或启用。

`firmament-live-update.timer` 每次更新服务结束后五分钟检查一次正式 GitHub Release。候选必须是比已安装版本更新的稳定版本、已安装提交的后继提交，正式 Release CI 和研究院部署门禁均通过，并对应 `release.json` 中实际的 GHCR 摘要。自动更新仅使用已测试镜像；依赖变更不要求在服务器重建源码，Docker 会复用已有镜像层。新增数据库迁移、LaTeX 基础设施或宿主机运行时改变仍需管理员另行审核。不要从 Release 下载并执行宿主机脚本。

### 发布镜像预下载与断线重试

[辅助脚本 live_image_stage.py](live_image_stage.py) 仅接收现有受信更新器已完成 Release、提交后继、CI、摘要及数据库/LaTeX 文件一致性核验的 GHCR 固定摘要。它支持当前应用与三类独立科研 worker 镜像；PostgreSQL、LaTeX 和 ingress 不纳入常规预下载。逐个镜像下载，单次最长 45 分钟、最多三次尝试、整批最长 90 分钟，并按退避重试临时错误。已在本机引擎中核验过完整摘要的镜像直接复用；Docker 复用已下载完成的层，未完成的层可能仍需重新下载，不承诺从任意字节续传。鉴权失败、摘要或磁盘错误停止并等待管理员处理，不删除镜像、容器或卷。

待下一次批准的维护窗口，在确认当前服务器的私有 `update-release.py` 实现和 systemd 服务总超时后，管理员审核并安装该辅助脚本为 root 所有的受信宿主文件。保持现有互斥锁、版本和迁移校验，先预下载经核验清单的镜像（以下变量必须由更新器从同一已核验的 `release.json` 取得，不是可变标签或用户输入）：

```bash
/usr/bin/python3 -I /opt/firmament-live/live_image_stage.py \
  "$backend_ref" "$frontend_ref" "$broker_ref" "$sandbox_ref" "$python_ref" "$gnuplot_ref"
```

辅助脚本在所有参数通过镜像组件及 `@sha256` 白名单校验后，逐个执行固定 rootful daemon 上的 `docker image inspect` 精确摘要预检查；仅缺失该完整摘要时才执行 `docker pull`，成功后再次核验。全部镜像完整后，更新器才进入原有任务排空、备份、独立引擎镜像导入、切换和回滚流程。常规容器启动不应重新拉取已核验的镜像。预下载失败时旧服务继续运行，不写部署版本、不关闭任务入口；定时器下一次检查时复用完整镜像和已落盘层。systemd 服务应留足预下载预算、原有任务排空、备份和探测时间，不应以缩短安全门禁代替网络重试。这个辅助工具不自行下载或运行宿主脚本，也不替代已安装的私有更新器；仓库 CI 仅验证其离线行为，未接入服务器前不能认为生产更新已修复。

### 独立科研执行器与更新门禁

六个服务（postgres/backend/frontend/ingress/latex-compiler/plot-executor）均需存在。研究院采用专用不登录账号的 rootless Docker、私有 socket 目录 `/var/lib/firmament-socket` 和仅后端与执行器共享的内部网络；Python、Gnuplot、通用科研沙箱使用固定镜像 ID 或摘要。只有 broker 接触专用 daemon，后端不可挂载宿主 Docker socket。ADS 凭据位于服务端私有配置，键名 `ADS_API_TOKEN`；发布不可重写此值或将它放入 Release。

Ubuntu rootless Docker 不支持每个容器的 AppArmor 配置（[官方限制](https://docs.docker.com/engine/security/rootless/troubleshoot/)）。研究院曾因 Docker 29.1.3 读取 AppArmor profile 失败，使用独立 29.10.2 runtime 后恢复；宿主机 AppArmor 仍开启，禁止通过切换 rootful daemon 或关闭宿主防护绕过失败。实际任务容器限制为非 root、只读根、无网络、Seccomp、零附加 capability、禁止提权、CPU/内存/PID 限额；另在专用用户的 systemd slice 设置 deny-all IP 策略。现有 runtime、socket、用户及控制组由管理员保留，常规更新不得替换或重新安装它们。

仓库新增 [live_preflight.py](live_preflight.py)，供受信研究院更新器在已排空任务的维护流程内使用。它比较实际生效的 Compose 配置指纹，只允许 backend/frontend/broker 和三个 worker 镜像引用变化；若凭据、网络、卷、权限或其他部署设置发生变化则停止，并检查 rootless 内核资源控制、专用 socket 与实际后端 broker 和 sandbox 就绪端点。CLI 不输出凭据、不修改应用状态。无服务器实际验证前，不宣称该工具已安装或下一版本自动升级已通过。

在下次获批维护窗口，先由管理员审核并将该工具作为 root 所有的受信宿主文件安装到 `/opt/firmament-live/live_preflight.py`，不要覆盖现有 `update-release.py` 或私有配置。以现有更新器的互斥锁与任务 admission gate 为前提接入三段检查：

1. 原站点排空并保留备份后，取得基线指纹：`/usr/bin/python3 -I /opt/firmament-live/live_preflight.py --version v<当前版本>`。执行器忙、缺少服务、rootless 安全资源不齐或镜像不可用时停止；不强杀科研任务。
2. 更新器仅写候选应用/执行器镜像覆盖，导入经摘要核验的三个 worker 到原独立引擎。候选覆盖写入后、替换任何容器前执行 `--contract-only --expect-contract <基线指纹>`；失败恢复原覆盖文件，保留数据和旧运行服务。
3. 候选服务通过 Compose 健康检查及现有双 HTTPS 探针后执行 `--expect-contract <基线指纹> --version v<目标版本>`，确保实际运行版和 ADS 配置存在性、Python/Gnuplot 及沙箱就绪；通过后才写已部署版本、释放任务门禁。失败恢复旧覆盖和旧镜像，并复验旧站点及旧沙箱后释放门禁；回退验证失败则停止自动更新、保留备份与门禁，等待人工恢复。

以上不替代新版本真实公网 ADS 检索、文件创建及下载验收。状态查看 `systemctl status firmament-live-update.timer`、`journalctl -u firmament-live-update.service` 和实际网站版本；CI 通过不等于已切换。

## 历史兼容：源码预览实例（/opt/firmament）

以下脚本仅为已存在的历史源码预览环境保留，不适用于当前正式镜像部署。研究院历史服务器主动检查本公开仓库的 main 分支。无需向 GitHub 提供服务器密码，也无需开放 SSH 入站。只允许受信任人员合并到 main。合并后的应用能访问研究院实例的数据。

## 首次安装

需要 Linux amd64、Docker、Compose v2.24.4 以上、Python 3.10 以上、wget、systemd。用 docker load 导入 compose.yml 引用的固定离线镜像。使用 containers/frontend/Dockerfile 的 development 阶段和本次提交的锁文件构建 firmament-node:jsdom27。前端镜像提供锁定的 Node 依赖，后端镜像提供 Python 运行环境。后端可用本仓库 containers/application/Dockerfile 的 backend 阶段按新版锁文件构建为 firmament-backend:pdf720。数据库镜像 firmament-pg:0dd3149a 为 compose.dev.yaml 指定的 pgvector 镜像。firmament-caddy:003a9780 对应 containers/gcp/docker-compose.yml 固定的 Caddy 镜像。

仅在新服务器、空库且获得初始化授权后，从源码根目录将 containers/college 复制到 college，执行 sudo bash college/init.sh。脚本在 /opt/firmament 创建独立的私有配置、首个版本和数据卷。保留 site.env、proxy_token 和数据卷。默认仅在回环地址提供网页，关闭注册，不带模型、邮件或 ADS 凭据。通过 SSH 将客户端 127.0.0.1 的 5173 转发到服务器 127.0.0.1 的 15173。先在受信任终端用项目的 dev_identity.py 建立本地预览账号。

## 自动更新

首次运行成功后执行 sudo bash college/enable-updates.sh。systemd 每五分钟检查一次 main 最新提交。只有同一 SHA 的 Tests 和 College deployment gate 两个 push 工作流都成功才下载源码。仅使用 src 和 frontend，服务端脚本、配置和数据库迁移由管理员单独维护。依赖清单发生变化时更新停止，先审核和刷新离线镜像。构建在断网容器内进行。新服务启动或探测失败会尝试切回之前的版本。服务器端结果见 sudo journalctl -u firmament-update.service 和 sudo cat /opt/firmament/current。GitHub 通过仅表示候选版本合格。历史版本保留在 releases，按磁盘容量安排清理。

暂停更新可执行 sudo systemctl stop firmament-update.timer。需要回退时由管理员在 /opt/firmament 执行 bash apply.sh 加已保留的提交 SHA。脚本不回滚数据库。

## 公网 HTTPS

先由网管确认固定公网 IPv4 的 TCP 80 和 443 独占转发到本机相同端口，确认账号和数据允许上线。默认不开放公网。使用项目的 IP 证书流程，保留 80 用于 ACME 验证和续期。暂停自动更新并备份 site.env。以管理员身份在 /opt/firmament 将 SITE 改成 https:// 加获批的公网 IP，设置 PUBLIC_HOST 为同一 IP，设置 LOCAL_HTTP=false。创建空文件 public.enabled，执行 bash apply.sh "$(cat current)"。从校外确认 HTTPS 证书、登录页和会话接口后恢复定时器。若证书失败，移走 public.enabled，恢复原 site.env 并重新应用当前版本。数据库不对外发布。不要把生产配置提交到仓库。

## 研究院内网和版本更新

保持服务器现有的 lan.yml、lan.Caddyfile、lan-ca.crt、site.env 和证书卷。未启用 public.enabled 时，存在 lan.yml 的实例保留内网入口，只更新后端和网页。构建期间原版本继续服务。切换时应用连接可能短暂中断，脚本按原站点地址校验证书、登录页和认证接口，失败时尝试恢复上一版。不要把内网证书或配置上传到仓库。

仅部署 main 当前提交。同一提交的 Tests 和研究院检查通过后自动更新，已部署版本再次打标签不重启。若该提交完全没有 main 推送记录，允许同一正式版本标签上的 Formal release 和研究院检查均成功后更新。失败或未完成的 main 检查不能用标签替代。只改版本号无需重新准备依赖，变更依赖、镜像、数据库或部署脚本仍需管理员审核。

## 同一研究院实例的双 HTTPS 入口

保留 LAN 主 origin 和证书以及原 PostgreSQL/身份数据；不要初始化第二个数据库或重新生成密钥。管理员可在现有 `lan.yml` 的 backend 环境增加 `ASTROAGENT_AUTH_ADDITIONAL_ORIGINS`（仅包含已批准的固定 HTTPS origins 的 JSON 数组），同时令 `ASTROAGENT_ALLOWED_ORIGINS` 为主 origin 与附加 origins 的完整 JSON 数组。frontend 环境设置同样的附加数组 `ASTROAGENT_SITE_ADDITIONAL_ORIGINS`。额外主机须通过受控反代并仅向同一 frontend 转发；不改 LAN 证书或公开管理、数据库端口。租户、Cookie、CSRF 校验仍生效；邮件和绝对链接继续使用原主 origin。先验证两种 Host/Origin 对、拒绝第三方与交叉来源、匿名 API 拒绝、同一账号登录退出，再切换外部隧道。先备份本机配置并保留回退；不要修改 GCP 正式部署配置。
