# TraceGate 架构说明

## 一句话

TraceGate 是挂在 PR 合并前的**需求可追溯闸门**：为每次改动生成「需求条目 → 代码改动 → 测试覆盖」矩阵，
所有阻断结论都必须绑定一次真实执行过的验证探针，模型只负责对齐候选符号和起草探针测试。

## 分层闸门

| 层级 | 检查 | 结论 | 产生方式 |
| --- | --- | --- | --- |
| L0 确定性 | Python 语法错误、新增凭据、项目测试套件失败 | 阻断 | 纯 AST / 正则 / pytest 退出码 |
| L1 探针差分 | 需求未实现、需求未满足、需求被回归破坏 | 阻断 | 同一探针分别在 base/head worktree 运行 |
| L2 语义/警告 | 无法定位、未知条目、探针无法执行、未测试改动 | 仅警告 | 检索得分、模型输出、覆盖率 |

L2 永远不阻断；模型输出只有经过确定性探针验证后，才可能成为 L1 阻断证据。

## 探针差分判定

同一份探针源码（`ProbeSpec`）分别在 `git worktree` 检出的 base 与 head 上运行：

| base 退出码 | head 退出码 | 结论 | 处理 |
| --- | --- | --- | --- |
| 非 0（含导入失败） | 0 | `verifies` | 需求已验证 |
| 0 | 0 | `no_evidence` | 丢弃，不作为证据（状态回退为 implemented/unverified） |
| 0 | 1 | `regression` | 阻断：`regression_detected` |
| 非 0 | 1 | `unmet` | 阻断：`requirement_unmet` |
| 任意 | 不在 {0, 1}（2 收集错误、3 内部错误、超时等） | `probe_error` | 丢弃，仅 L2 警告 |

## 一次闸门运行（`engine/pipeline.py`）

1. 为 `base_sha` / `head_sha` 各建一个临时 `git worktree`（`--detach --force`），运行结束在 `finally` 中清理并 `prune`。
2. `git diff -U0 --no-renames` 解析改动文件与新增行区间。
3. 对 head 侧 Python 文件建立 AST 符号索引（跳过测试目录、>256KB 文件、超过 3000 个文件）。
4. L0：语法检查、新增行凭据扫描。
5. 在 head worktree 运行项目测试套件（退出码不在 {0,5} 时 L0 阻断）、`coverage.py` 收集行覆盖。
6. 每个目标需求条目：
   - 用符号名、标识符、中文二元分词打分构造候选符号（改动符号与验收标准中出现的函数名加权）；
   - 模型只在候选列表里选一个（`align`）；
   - 无候选时：验收标准引用的符号缺失 → L1 `requirement_not_implemented`，否则仅 L2 `requirement_unmapped`；
   - 有候选时：模型起草探针（`write_probe`）→ 差分执行 → 按上表判定；未验证时用覆盖率或测试引用检查是否覆盖。
7. 汇总矩阵、发现与运行摘要，决策为「任一 block 发现即 blocked」。

## 服务端与数据流

```
GitHub PR webhook ──► FastAPI /api/webhooks/github（HMAC-SHA256 验签）
                         │ 写入 PullRequest + GateRun(status=queued)
                         ▼
                  worker 进程（claim_next_run：Postgres 用 FOR UPDATE SKIP LOCKED）
                         │ GateEngine.run → 持久化 matrix / findings / probes / model_usage
                         ▼
                  GitHub App 回写 PR 评论（回写失败不影响闸门结果）

浏览器（Next.js）──► 同源 /api/* rewrite ──► FastAPI
     登录（dev login 或 GitHub OAuth）→ 登记仓库 → 上传需求文档 → 发起运行 / 立即执行
```

数据表（`backend/tracegate/db.py`）：`orgs`、`users`、`memberships`、`repos`、`requirement_docs`、
`requirement_items`、`pull_requests`、`gate_runs`、`findings`、`probes`、`audit_logs`、`model_usages`。
所有资源按 `org_id` 隔离，跨租户访问返回 404。

## 模型边界与成本

- `ScriptedModel`（默认）：零网络、零成本、确定性；根据验收标准示例生成 pytest 探针，用于本地开发、测试与评测。
- `OpenAIModel`：OpenAI 兼容 `/chat/completions`，`temperature=0`，只返回 JSON；解析失败做一次修复重试；记录 token 与按百万 token 单价折算的成本，写入 `model_usages` 与 `gate_runs.cost_usd`。
- 模型不能直接阻断：任何模型输出都要经过 `parse_acceptance`、AST 语法校验与真实探针执行。

## 安全

- 沙箱：`subprocess` 仅用于受信任的本地仓库/测试；生产使用 `DockerSandbox`——`--network none --read-only --cap-drop ALL --security-opt no-new-privileges --pids-limit 128 --memory 512m --cpus 1 --user 65534:65534`，worktree 只读挂载，探针目录只读挂载，覆盖率输出目录单独可写。
- Webhook：HMAC-SHA256 常量时间比较，签名缺失/错误返回 401。
- 凭据：环境变量读取，不落库、不出现在 API 响应；`.env` 被 gitignore。
- 会话：HttpOnly + SameSite=Lax Cookie，HMAC 签名，HTTPS 公网地址下自动加 Secure。

## 部署拓扑（`deploy/docker-compose.yml`）

```
caddy (80/443, TLS) ──► web (Next.js :3000) ──► api (FastAPI :8000) ──► postgres
                                                    ▲
                                                worker ──► docker sandbox（每个测试/探针一次性容器）
```

本地开发与 CI 使用 SQLite + subprocess 沙箱；生产通过环境变量切换 Postgres 与 Docker 沙箱。
