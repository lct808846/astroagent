# AstroAgent 开发与发布手册

## 1. 开发、测试及生产环境

| 环境 | 运行位置 | 数据与入口 | 更新方式 |
| --- | --- | --- | --- |
| Development | macOS（主要）或 Windows（备选）Docker Desktop 的 Linux 引擎，Compose 项目 `astroagent-dev` | 每台机器独立的 `astroagent_dev`，[唯一默认预览入口](http://127.0.0.1:5173) | Vite HMR、Uvicorn 自动重载，按需构建受影响的镜像 |
| Testing | GitHub Actions 托管 Linux Runner | 临时 PostgreSQL／pgvector、合成身份和科研数据、独立绘图环境。Runner 结束后销毁 | 分支推送和批准版本的标签发布检查 |
| Production | GCP Linux 虚拟机，Compose 项目 `astroagent-gcp` | 通过固定 HTTPS 地址正式使用，保留独立的用户和科研数据及 PostgreSQL／pgvector 持久卷 | 经 CI 核对的版本和镜像摘要、现有 SSH 部署入口 |

学院服务器独立于 GCP，使用已测试的 main 更新流程，参见[学院部署手册](../containers/college/README.md)。不能用 GCP 发布成功或 CI 通过代替学院实际部署验收。

本机站点经同源代理访问 FastAPI。认证、CSRF、按账号数据边界沿用应用实现。SIMBAD、Gaia、ADS、LangChain 模型客户端、RAG、脚本绘图及计算队列继续使用仓库现有组件。涉及数据库试验或正式业务验收时，使用独立环境与专用数据。

## 2. 本机启动、更新和预览

### 启动 5173 开发预览

macOS 使用安装在 /Applications 的 Docker Desktop 和 PowerShell 7。打开 Docker Desktop，等待引擎就绪。在仓库根目录执行以下命令。脚本优先使用本机项目目录下的 `.astroagent/tools/powershell/pwsh`，也可使用 PATH 中的 pwsh。Apple Silicon 通过 Docker Desktop 运行项目锁定的 linux/amd64 镜像。

```sh
./scripts/dev-mac.sh -Action Start
./scripts/dev-mac.sh -Action Update
./scripts/dev-mac.sh -Action Status
./scripts/dev-mac.sh -Action Logs -Service backend
./scripts/dev-mac.sh -Action Stop
```

各机器独立保存开发卷和密钥。首次启动新库前确认已获初始化授权。全新实例可用 `./scripts/dev-mac.sh -Action Account` 创建独立预览账号，妥善保存终端输出的密码。日常更新复用原账号。

Windows 仅作为备选：打开 Docker Desktop，使用 Linux 容器和 WSL2 后端。在仓库根目录用 PowerShell 启动 `astroagent-dev`。

```powershell
.\scripts\dev.ps1 -Action Start
.\scripts\dev.ps1 -Action Update
.\scripts\dev.ps1 -Action Status
.\scripts\dev.ps1 -Action Logs -Service backend
```

Vite 端口只映射到宿主机环回地址。FastAPI 和 PostgreSQL 通过开发网络访问。各机器开发数据彼此独立，日常使用已初始化的本机账号与密码。`.astroagent/dev/runtime.env` 与持久卷配套保存。全新隔离实例才需要初始化身份表或用 `.\scripts\dev.ps1 -Action Account` 创建合成账号。开发默认关闭邮件注册和外部模型凭据。邮箱注册、找回密码及实际送达使用专用测试环境验证。[打开 5173 预览](http://127.0.0.1:5173)

开发脚本先检查 5173 的占用。若已核对的 `astroagent-v16` 入口仍占用端口，脚本在开发镜像就绪后只暂停该入口容器。开发启动失败时会尝试恢复旧入口。若遇到其他端口占用，脚本报出冲突并停止。迁移后的本机业务数据由 `astroagent_dev` 持久卷保存，涉及数据库试验时使用专用测试实例。

每轮应用代码或开发配置修改完成后，Agent 在 Mac 执行 `./scripts/dev-mac.sh -Action Update` 检查预览和认证接口。若服务已经停止，该命令也可启动开发环境。已挂载的源码由 Vite 或 Uvicorn 检测。打开的页面通常随 HMR 更新。后端重载结束后可刷新页面或重试请求。

| 改动 | 容器处理 |
| --- | --- |
| Vue、CSS、TypeScript、HTML、Vite 配置 | 只读挂载，Vite 使用轮询处理 Windows 文件事件。HMR 无法保留的页面状态由 Vite 全页刷新 |
| FastAPI 的 Python 源码 | 只读挂载，Uvicorn 在开发容器重载。身份表和计算任务由独立卷保留 |
| Python、Node 依赖或 Dockerfile | 按锁文件、构建配置及镜像目标识别受影响服务，复用 Docker 层。可用 `-Rebuild frontend` 或 `-Rebuild backend` 重建指定服务 |
| 开发 Compose | 根据有效的服务配置更新容器。镜像构建参数发生变化时才按对应目标重建 |
| REBOUND、PeTar Worker | 启用时检查对应代码和依赖，发现活动任务则等它们结束后再更新。现有调度租约与尝试标识继续由应用管理 |
| Python、Gnuplot 绘图镜像或隔离执行器 | 增加命令 `./scripts/dev-mac.sh -Action BuildPlot -PlotImage python`，按改动可改为 `gnuplot`、`executor` 或传入多个明确目标 |
| PostgreSQL 架构 | 核对版本和目标数据。开发启动只做空库身份初始化，架构更新及恢复单独处理 |

模型和计算按需启用。复制 [.env.dev.example](../.env.dev.example) 为 `.env.dev`，填入已有模型目录及摘要。Embedding 和 Ollama 模型以只读方式共享，选用自己的模型时检查当前模型配置及协议兼容性。脚本不移动模型文件。启用计算前先启动基础服务，再设置 `ASTRO_DEV_COMPUTE=1`，执行 `./scripts/dev-mac.sh -Action InitCompute` 和 `./scripts/dev-mac.sh -Action Update`。隔离绘图的开发镜像可以单独构建。连接运行中的绘图代理需要独立可信边界，默认开发容器不上挂日常 Docker Socket。OCI 镜像与业务验收分别记录。

用 `Status`、`Logs` 或 `Stop` 查看、排查及暂停开发服务。停止保留开发卷、私有配置和模型。单独停一个服务可指定 `-Service`。更新失败时报告当前实际可用地址和影响范围。

## 3. Agent 规则加载与交接

根目录 [AGENTS.md](../AGENTS.md) 是唯一完整规则。客户端内置提示或规则读取依赖版本及打开的工作区。使用仓库根目录启动 Agent。只有能访问目标开发电脑的 Agent 才能执行本机容器操作，云端 Agent 须由本地会话执行相同脚本。

| 工具 | 规则入口与检查 |
| --- | --- |
| Codex | 直接读取根 `AGENTS.md`。[Codex 项目说明](https://developers.openai.com/codex/guides/agents-md) |
| Claude Code | `CLAUDE.md` 通过 `@AGENTS.md` 导入。可在 `/memory` 确认。[Claude Code 规则加载](https://code.claude.com/docs/en/memory) |
| Gemini CLI | 默认 `GEMINI.md` 导入同目录文件。可在 `/memory show` 查看。若个人设置覆盖了上下文文件名，应保留 `GEMINI.md` 或直接加入 `AGENTS.md`。[Gemini CLI 项目上下文](https://google-gemini.github.io/gemini-cli/docs/cli/gemini-md.html) |
| Google Antigravity | 当前项目规则支持根 `AGENTS.md`，可在 Agent 侧栏的 Rules 查看工作区规则。[Antigravity 规则](https://antigravity.google/docs/rules/) |
| Cursor | Agent 原生支持项目根 `AGENTS.md`，选用打开本机仓库的 Agent 会话。[Cursor 项目规则](https://cursor.com/docs/rules) |
| GitHub Copilot | 支持 Agent 指令的入口会读取 `AGENTS.md`。另提供 `.github/copilot-instructions.md` 指向共享规范，覆盖读取仓库通用指令的客户端。可在响应引用或相应诊断里检查实际加载文件。[Copilot 仓库指令](https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/add-custom-instructions/add-repository-instructions) |

每轮交付记录改动文件、受影响服务、实际采用的热更新或重建方式、服务状态、5173 入口、是否需刷新及待验证内容。GitHub 保护规则、服务器权限和本机脚本的目标核对负责实际操作边界。

## 4. 一次授权的正式发布

源码仓库为 `lct808846/astroagent`；GHCR 继续使用 `ghcr.io/lct808846/siderfolio-*`，以兼容现有镜像与发布清单。产品名和公网域名不随仓库名变动。

日常开发可保留未提交修改。发布前由用户明确批准版本和改动范围。核对文件范围，更新 Python、前端、锁文件和 OpenAPI 快照中的版本，按保护规则将提交推送或合并到 main。核对 GitHub 上该提交的完整 SHA 和 CI 结果，再创建并推送正式版本标签。每个新版本必须提交实际测试报告（版本、完整 SHA、环境、命令、通过/失败/跳过范围及风险），README 截图须标明实测版本；Release 标题统一为 `AstroAgent vX.Y.Z`。现有 GCP 直连 SSH 路径使用普通附注标签。

```bash
release_version='vX.Y.Z'
release_commit='填写已批准的完整提交 SHA'
git tag --annotate --no-sign "$release_version" "$release_commit" -m "Release AstroAgent $release_version"
git push origin "refs/tags/$release_version"
```

发布工作流核对标签指向 main 中的提交以及源码版本号。用户批准一次覆盖该版本的 CI、镜像发布和常规生产更新。修改已打标签的发布源码须重新批准一个版本。部署入口为受限 IAP 时，创建 SSH 签名标签并使用该路径的发布凭据。

`test.yml` 由分支推送触发，发布工作流也对正式版本标签的提交调用同一套 CI。必要检查包含 Ruff、离线 Python 测试、PostgreSQL 真实身份、RAG、N 体队列及隔离绘图、前端类型／Lint／Vitest／构建、OpenAPI 和现有 Playwright 用例，以及 Python 和 npm 依赖审计与容器镜像构建。PostgreSQL JUnit 门槛要求关键测试模块实际执行且无跳过项。仅适用于真实上游、Windows 或额外数据的用例按条件保留状态。科学 CI 使用两颗各 0.5 太阳质量、分离 1 AU 的孤立圆轨道双体，以 1 yr 为周期分别运行实际 REBOUND 和 PeTar，可执行误差阈值见脚本。全部必要门槛通过后才构建正式镜像。

`release.yml` 将前端、后端、Caddy、PostgreSQL 初始化镜像、计算 Worker、LaTeX 编译器和三种绘图相关镜像发布到 GHCR。用 `vX.Y.Z` 与 `sha-<完整提交>` 标记，每个版本报告列出实际 `@sha256:…` 摘要。镜像按构建输入和服务使用独立缓存，未变化的镜像可复用。PeTar 编译层与后端安装层可共享。源文件依赖确有变化时才需新的对应构建输入。版本标签冲突直接失败。无 `latest` 生产依赖。部署报告中的版本表示发布提交，复用镜像的 `org.opencontainers.image.revision` 对应其首次构建提交。

生产更新通过后，`publish-release` 作业通过 `scripts/release_assets.py notes` 自动生成 GitHub Release 更新日志，并附带 `release.json` 与 `deployment-report.log`。正文按以下优先级解析，且默认追加 `Full Changelog` 对比链接：

1. 该发布提交内已提交的专用说明文件 `docs/releases/vX.Y.Z.md`（推荐用于撰写结构化中文版本说明）；
2. 附注标签本身的正文（跳过首行 `Release AstroAgent vX.Y.Z` 或旧版 `Release Siderfolio vX.Y.Z` 模板标题和签名块）；
3. 若以上均未提供，则自动列出上一个稳定版本标签至当前提交之间的所有非合并提交记录，避免直推 `main` 时因缺少 PR 导致 Release 更新日志为空。

## 5. GitHub 与 GCP 的一次性启用

### GitHub

1. 为 `main` 配置保护，包含必要 CI 状态、禁止强推，保护工作流及部署脚本改动的审查。为正式 `v*.*.*` 标签设置规则集，限制创建、更新、删除，仅受控发布身份可创建。普通 Agent 凭据排除在绕过名单外。发布后保持原标签与摘要，修复使用新版本。
2. 现有 GCP 生产环境设置 `PRODUCTION_DEPLOY_MODE=ssh`。在生产 Environment 配置部署主机、账号、目录、SSH 登录密钥和已核验的主机公钥。受限 IAP 路径另设 `RELEASE_SIGNING_PUBLIC_KEY`，填当前发布身份的 OpenSSH 公钥类型及值，去掉结尾备注。使用 `ssh-ed25519` 或 `sk-ssh-ed25519@openssh.com`。受限 IAP 启用前保持 `PRODUCTION_DEPLOY_ENABLED=false`。
3. 创建 GitHub Environment `release-registry` 和 `production`，均只允许 `v*.*.*` 的标签，取消分支通配和额外人工 Review。按下表设置变量与 Secrets。受限 IAP 的 GCP 端独立校验签名标签和带来源证明的清单。
4. 为 GHCR 包关闭从仓库继承的权限，使用包的独立权限管理。把写权限留给受限的镜像发布身份，普通分支的 `GITHUB_TOKEN` 在包上最多有读权限。这样用于复用的输入标签和缓存只能由正式发布更新。镜像通过自定义标签记录源码，保留包的独立权限。生产拉取私有镜像只需读取权限。[GHCR 包权限](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility)

| 类型 | 名称 | 值 |
| --- | --- | --- |
| `release-registry` 变量 | `GHCR_PUBLISH_USER` | 具备目标包推送权限的 GitHub 账号 |
| `release-registry` Secret | `GHCR_PUBLISH_TOKEN` | 仅用于目标 GHCR 包的经典个人访问令牌，权限 `write:packages`，避免授予 `repo` 或删除权限 |
| `production` Secrets | `GCP_SSH_HOST`、`GCP_SSH_USER`、`GCP_DEPLOY_PATH` | 直连 SSH 目标和现有生产目录 |
| `production` Secrets | `GCP_SSH_PRIVATE_KEY`、`GCP_SSH_KNOWN_HOST`、`GCP_SSH_PORT` | 直连 SSH 登录、主机身份和可选端口 |
| Environment 变量 | `GCP_PROJECT_ID`、`GCP_ZONE`、`GCP_VM` | 唯一目标的 GCP Project ID、可用区和虚拟机实例名称 |
| Environment 变量 | `GCP_WORKLOAD_IDENTITY_PROVIDER`、`GCP_DEPLOY_SERVICE_ACCOUNT` | WIF Provider 完整资源名、部署服务账号邮箱 |
| Environment Secret | `GCP_DEPLOY_SSH_KEY` | 限定只执行部署命令的 SSH 私钥，与 Git 签名密钥分开 |
| Environment Secret | `GCP_DEPLOY_KNOWN_HOST` | `astroagent-production ssh-ed25519 <主机公钥>`，从 GCP 管理终端核对后填写 |

启用受限 IAP 前可用签名版本验证 CI、镜像和清单。确认当前 GitHub 方案支持仓库的标签规则、Environment 和 artifact attestations。在受限 IAP 路径缺少可靠的标签或证明保护时，保持自动部署关闭，在受控环境使用已批准源码和经核对的摘要安排人工部署。避免把普通仓库写权限当作发布批准。[GitHub 标签规则](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets) · [GitHub 部署环境](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments) · [来源证明可用性](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/use-artifact-attestations)

### 受限 IAP 的 GCP 虚拟机

1. 按 [GCP 手册](../containers/gcp/README.md) 让经授权的维护者准备 Docker Compose、HTTPS、Gemini／邮件、私有 `.env`、业务卷和备份。完成已批准的首装或迁移，确认运行基线的标签、SHA 及数据兼容性。常规自动更新从这个健康基线开始，不执行首装、迁移或恢复。
2. 为 GitHub Actions 配置独立 WIF Provider。以 GitHub 不变的仓库 ID、`assertion.ref_type == 'tag'`、`assertion.environment == 'production'` 和指向本仓库 `.github/workflows/release.yml@refs/tags/` 的 `assertion.workflow_ref` 前缀限制令牌。仅允许模拟上述部署服务账号。给它 IAP 到指定实例、端口 22 的权限，以及 `compute.instances.get` 和 `compute.instances.list`。虚拟机的 22 端口仅放行 IAP 所需范围，80／443 继续提供网页。IAP 的传输权限和 SSH 的公钥认证分别配置，无需公开 SSH 或上传 GCP 服务账号私钥。[Google WIF Action](https://github.com/google-github-actions/auth) · [GitHub OIDC 声明](https://docs.github.com/en/actions/reference/security/oidc) · [GCP IAP 权限与防火墙](https://docs.cloud.google.com/iap/docs/using-tcp-forwarding)
3. 安装支持 `gh attestation verify` 的 GitHub CLI，使用可读取本仓库证明的凭据登录。私有仓库的 Git、GitHub 证明和 GHCR 读取凭据分别配在服务器 root 的受控配置中。脚本使用 `/etc/astroagent/gitconfig`、`/etc/astroagent/gh` 和 `/etc/astroagent/docker`。公开源码和公开镜像无需提供仓库写凭据。
4. 从已审阅的仓库副本安装下列文件。部署账户无 Docker 组权限。用 `ssh-keygen` 从系统的真实主机公钥核对指纹，避免接受 runner 运行时临时扫描的主机密钥。服务器的发布公钥与 GitHub 签名公钥一致。

```bash
# 已批准设置生产服务器时，在已审阅的源码目录执行
sudo install -d -m 0755 /usr/local/lib/astroagent /etc/ssh/authorized_keys /var/empty
sudo install -d -m 0700 /etc/astroagent /var/lib/astroagent-release
sudo install -m 0644 scripts/release_assets.py containers/gcp/release_apply.py /usr/local/lib/astroagent/
sudo install -m 0755 containers/gcp/release-ssh.sh /usr/local/sbin/astroagent-release-ssh
# 仅首次安装设置文件，后续保留站点原配置
sudo install -m 0600 containers/gcp/release-settings.example.json /etc/astroagent/release.json
sudo useradd --system --no-create-home --home-dir /var/empty --shell /bin/sh astroagent-release
sudoedit /etc/ssh/authorized_keys/astroagent-release
sudoedit /etc/astroagent/release-signers
sudo visudo -cf containers/gcp/release.sudoers
sudo install -m 0440 containers/gcp/release.sudoers /etc/sudoers.d/astroagent-release
sudo install -m 0644 containers/gcp/release.sshd.conf /etc/ssh/sshd_config.d/90-astroagent-release.conf
sudo sshd -t
sudo systemctl reload ssh
```

`authorized_keys` 放 IAP 部署用的公钥，文件由 root 管理且允许 SSH 进程读取。`release-signers` 使用 `astroagent-release namespaces="git" <正式发布签名公钥>`。安装测试时保持既有 SSH 会话，核对目标机的 SSH 服务和部署账户条件。系统环境已启用 OS Login 时，先核对本地受限账户及 `AuthorizedKeysFile` 能否被系统策略使用。

将 `/etc/astroagent/release.json` 指向真实的 root 管理 Compose 目录，`compute` 和 `rag` 必须匹配现有站点。Compose 文件、启动验证脚本与 `.env` 一起固定为当前经审阅的部署契约。目录祖先及文件应由 root 控制，`.env` 权限为 `0600`。首次登记运行基线时，用实际已经部署并核对的版本标签和 SHA 替换命令参数。

```bash
sudo /usr/bin/python3 -I /usr/local/lib/astroagent/release_apply.py adopt vX.Y.Z '填写已部署的完整提交SHA'
sudo /usr/bin/python3 -I /usr/local/lib/astroagent/release_apply.py status
```

确认隔离环境下的部署和恢复演练后，将服务器设置 `enabled` 改为 `true`，再设置仓库变量 `PRODUCTION_DEPLOY_ENABLED=true`。签名版本的 CI、GHCR 清单和证明完成后，工作流通过 IAP 调用服务器。服务器再次核对签名标签、版本与 SHA、生产 Compose、已运行镜像及清单的 GitHub 证明，按摘要拉取镜像。它只更新镜像实际变化的应用服务，保留数据库服务和持久卷。PostgreSQL 及隔离绘图的部署配置有变更时走维护流程。生产配置保持 HTTPS、无源码挂载和无开发重载。整个流程按发布串行，服务器额外持互斥锁。

## 6. 失败、停止、回退与核对

- 版本更新前先核实服务器已安装支持[任务排空](DEPLOYMENT_DRAIN.md)的受信部署脚本和运行基线。停止接受新任务，活动任务、流式会话及计算/编译等结束后才切换；未排空时延期（退出码 75），不杀进程、不删除科研数据。旧镜像不支持门禁时停止常规自动更新，首次受控维护另行批准。
- v2.8.4 新增 `migrations/0003_library_formats.sql`，用于扩展馆藏文件格式约束。发布前必须核对目标数据库架构、备份并获批增量迁移；本地迁移成功不等于 GCP 或学院已迁移，获批的 v2.8.4 GCP SSH 发布在任务排空后校验库所有权与原格式约束、备份并完整解码，再增量执行迁移。学院受信更新器与数据库迁移仍须独立维护。

- v2.8.5 新增 `migrations/0004_retire_authenticator.sql`：已批准、排空并验证全库私有备份后，先启动并核验新后端，再校验无已绑定账号和恢复记录，最后事务移除废弃认证字段及专用表；已退役跳过，部分结构或有绑定／恢复记录则停止。学院运行版本及数据库结构独立核对。迁移完成后回退旧代码必须先获批恢复兼容空结构，不得覆盖新数据。

- CI 失败时，在 Actions 查看真实失败及跳过报告。标签推送前的修改继续走开发流程。修正已打标签的源码使用新版本。遇到可恢复网络问题、队列忙或 GitHub 服务故障，可对同一受权标签重跑失败的作业。
- 生产目标、签名、SHA、提出的镜像摘要或生产文件不匹配时，在更新前停止。检测到架构、认证边界、生产 Compose 变化或新增架构语句时安排单独审查。数据库兼容性还需以项目约定及验收证据确认。
- 服务更新后检查 Docker 健康、HTTPS 登录页、认证预检、匿名业务拦截和探针隔离。失败记录包含目标、原镜像及改动服务。`pending.json` 保留于部署状态目录，未核对状态前不继续其它版本。操作员先查现状、之前的镜像和备份，再决定恢复方案。
- 代码提供上一组已验证应用摘要的回退路径，`auto_rollback` 默认关闭，待独立环境证明同库兼容、原镜像可用及恢复后的健康检查后再启用。数据库恢复、清理及涉及真实数据的回滚由用户另行批准。保持备份、账户、模型、队列及科研产物所在卷。
- 临停自动部署时将仓库变量 `PRODUCTION_DEPLOY_ENABLED` 和服务器 `enabled` 关闭。已开始的更新先查看 Actions 与服务器状态，核对是否存在待处理记录。必要时通过撤下部署专用 SSH 公钥或 GCP IAP 授权暂停新连接。
- 使用服务器的 `status` 核对实际运行的容器、当前版本及完整提交。Actions 归档 CI 结果、`release.json` 和部署日志。进入服务更新阶段后，服务器另存 JSON 报告于 `/var/lib/astroagent-release`。同目录的 `images.json` 保留 Compose 使用的镜像摘要覆盖，手工维护时以已记录并核对的摘要为准。成功后 GitHub Release 附清单与报告。启用前的镜像产出记录显示生产作业跳过。

## 7. 当前交付状态

主要开发环境为 Mac 的 `~/Developer/astroagent`，Compose 项目 `astroagent-dev`，预览端口 5173。v2.8.5 发布以实际验收记录为准；学院实际运行版本另行验证。每轮新测试以该版记录为准，不沿用旧版本通过结论。

## 8. 常用文件清单

| 范围 | 文件 |
| --- | --- |
| 本机及隔离开发 | [containers.ps1](../scripts/containers.ps1)、[compose.dev.yaml](../compose.dev.yaml)、[.env.dev.example](../.env.dev.example)、[.gitignore](../.gitignore)、[dev-mac.sh](../scripts/dev-mac.sh)、[dev.ps1](../scripts/dev.ps1)、[dev_identity.py](../scripts/dev_identity.py)、[开发数据库 SQL](../containers/dev/10-database.sql) |
| 服务与构建 | [Vite 配置](../frontend/vite.config.ts)、[前端 Dockerfile](../containers/frontend/Dockerfile)、[Python 绘图 Dockerfile](../containers/plotting/python.Dockerfile)、[Gnuplot Dockerfile](../containers/plotting/gnuplot.Dockerfile)、[Bake 镜像定义](../containers/release/docker-bake.hcl) |
| Agent | [AGENTS.md](../AGENTS.md)、[CLAUDE.md](../CLAUDE.md)、[GEMINI.md](../GEMINI.md)、[Copilot 指令](../.github/copilot-instructions.md) |
| CI 与发布 | [test.yml](../.github/workflows/test.yml)、[release.yml](../.github/workflows/release.yml)、[CI 核对脚本](../scripts/ci_verify.py)、[镜像清单脚本](../scripts/release_assets.py) |
| GCP | [服务器更新脚本](../containers/gcp/release_apply.py)、[服务器配置模板](../containers/gcp/release-settings.example.json)、[SSH 入口](../containers/gcp/release-ssh.sh)、[sshd 配置](../containers/gcp/release.sshd.conf)、[sudoers 规则](../containers/gcp/release.sudoers) |
| 文档 | 本手册、[README](../README.md)、[V2.0 开发文档](PROJECT_PLAN_V2.0.md) |

- 新版身份结构移除可选身份验证器，邮箱激活、密码及会话管理不变。后续发布先核对每个目标库的历史绑定数量，备份并获批；停止旧身份服务后执行 `migrations/0004_retire_authenticator.sql`。迁移发现仍已绑定账号或恢复码记录会事务回滚，绝不绕过或静默解绑。
