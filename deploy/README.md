# 部署说明（生产拓扑）

> 状态：已准备好 Compose / Dockerfile / Caddy 配置，**尚未在外部服务器实际部署**。
> 本地验证通过后再执行以下步骤。

## 1. 构建沙箱镜像

```bash
docker build -f deploy/sandbox.Dockerfile -t tracegate-sandbox:0.1.0 .
```

沙箱镜像内置 `pytest` 与 `coverage`。如果被检项目有第三方依赖，编写项目专用镜像
（`FROM tracegate-sandbox:0.1.0` 后安装依赖）并通过 `TRACEGATE_SANDBOX_IMAGE` 指定。

## 2. 注册 GitHub App

在 GitHub → Settings → Developer settings → GitHub Apps 新建 App：

- Webhook URL：`https://<域名>/api/webhooks/github`
- Webhook secret：随机字符串，写入 `TRACEGATE_GITHUB_WEBHOOK_SECRET`
- Repository permissions：`Contents: Read-only`、`Pull requests: Read & write`、`Metadata: Read-only`
- Subscribe to events：`Pull request`
- 生成 Private key（PEM），写入 `TRACEGATE_GITHUB_PRIVATE_KEY`（支持 `\n` 转义）
- 记录 App ID → `TRACEGATE_GITHUB_APP_ID`

登录用的 OAuth App（或同一 App 的 OAuth 凭据）写入 `TRACEGATE_GITHUB_CLIENT_ID/SECRET`，
回调地址为 `https://<域名>/api/auth/github/callback`，并设置 `TRACEGATE_PUBLIC_URL=https://<域名>`。
配置 GitHub 登录后建议把 `TRACEGATE_DEV_AUTH` 设为 `false`。

## 3. 准备仓库目录

API 与 worker 共享 `repos` 卷（容器内 `/repos`）。将待检查仓库克隆到该目录，例如：

```bash
git clone --bare https://github.com/org/repo.git /var/lib/tracegate/repos/repo.git
```

在 TraceGate 中登记仓库时，`clone_path` 填容器内路径 `/repos/repo.git`，`full_name` 填 `org/repo`（与 webhook 里的 `repository.full_name` 一致）。

## 4. 启动

```bash
cd deploy
export TRACEGATE_SESSION_SECRET=$(openssl rand -hex 32)
export TRACEGATE_DOMAIN=tracegate.example.com
# 其余变量见仓库根 .env.example 或 compose 文件
docker compose up -d --build
```

检查：

```bash
curl -fsS https://<域名>/api/health
```

worker 需要挂载 `/var/run/docker.sock` 才能为每次测试/探针启动一次性沙箱容器（`--network none --read-only --user 65534:65534` 等限制已在 `DockerSandbox` 中硬编码）。

## 5. 回滚与运维

- 数据在 `db-data` 卷（Postgres）。备份：`docker compose exec db pg_dump -U tracegate tracegate > backup.sql`。
- 查看 worker 日志：`docker compose logs -f worker`。
- 模型费用：使用 `TRACEGATE_MODEL_PROVIDER=openai` 时，每次运行的 token 与按单价折算的成本记录在 `gate_runs` 与 `model_usages`。
