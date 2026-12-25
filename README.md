# TraceGate

**挂在 PR 合并前的需求可追溯闸门**：为每次改动生成「需求条目 → 代码改动 → 测试覆盖」矩阵，
所有阻断结论都必须绑定一次真实执行过的验证探针；模型只负责对齐候选符号和起草探针测试，不直接下结论。

- 文档：[需求文档格式](docs/requirements-format.md) · [架构说明](docs/architecture.md) · [评测报告](docs/eval-report.json) · [部署说明](deploy/README.md)

## 为什么需要它

AI 写代码越来越快，Code Review 的瓶颈变成了「怎么确认 PR 真的交付了需求、且没有破坏旧行为」。
传统覆盖率只说明代码被执行过，不说明需求被满足。TraceGate 用**差分探针**补上这一层：

| 层级 | 检查内容 | 结论 |
| --- | --- | --- |
| L0 确定性 | Python 语法、新增凭据、项目测试套件 | 阻断 |
| L1 探针差分 | 需求未实现 / 未满足 / 回归破坏（同一探针跑 base 与 head） | 阻断 |
| L2 语义/警告 | 无法定位、未知条目、探针无法执行、未测试改动 | 仅警告 |

探针差分判定：base 失败 / head 通过 = 验证通过；base 通过 / head 失败 = 回归（阻断）；
两边都失败 = 未满足（阻断）；两边都通过 = 无差异证据（丢弃）；head 退出码不在 `{0,1}` = 探针异常（丢弃，仅警告）。

## 技术栈

- **后端**：Python 3.11、FastAPI、SQLAlchemy 2.0（本地 SQLite / 生产 Postgres）、Pydantic v2、httpx、PyJWT、git worktree、AST 符号索引、coverage.py、pytest
- **执行隔离**：`SubprocessSandbox`（开发/测试，受信任仓库）与 `DockerSandbox`（生产：无网络、只读根文件系统、非 root、限制 pids/内存/CPU）
- **前端**：Next.js 15 App Router、TypeScript、Tailwind CSS、Vitest + Testing Library、Playwright
- **部署**：Docker Compose（postgres + api + worker + web + caddy）、GitHub Actions CI

## 目录结构

```
tracegate/
├── backend/
│   ├── tracegate/
│   │   ├── engine/          # 确定性核心：requirements / changes / symbols / sandbox / matrix / probes / gate / pipeline / llm
│   │   ├── api.py           # FastAPI：登录、仓库、需求文档、闸门运行、GitHub webhook
│   │   ├── service.py       # 运行编排与持久化
│   │   ├── worker.py        # 队列 worker（Postgres 行锁 / SKIP LOCKED）
│   │   ├── cli.py           # tracegate gate / serve / worker / eval / demo
│   │   ├── evaluate.py      # 50 例合成评测（8 类缺陷 × 30 + 20 净对照）
│   │   ├── github.py        # Webhook 验签、GitHub App JWT、PR 评论
│   │   ├── auth.py / db.py / config.py
│   │   └── demo.py          # 一键演示仓库
│   └── tests/               # 23 个 pytest（引擎核心 + API/鉴权/webhook/worker/租户隔离）
├── frontend/
│   ├── src/app/             # /、/login、/repos/[id]、/runs/[id]、/settings
│   ├── src/components/      # MatrixTable、EvidenceDrawer、Badge 等
│   ├── tests/               # 5 个 Vitest 组件测试
│   └── e2e/                 # Playwright 冒烟（登录→登记仓库→上传需求→运行闸门）
├── deploy/                  # Dockerfile.backend / Dockerfile.web / sandbox.Dockerfile / docker-compose.yml / Caddyfile
├── docs/                    # 需求格式、架构、评测报告
├── AGENTS.md                # 面向 AI 编码 Agent 的仓库约定
└── .github/workflows/ci.yml
```

## 快速开始

环境要求：Python 3.11+、Node 20+、Git。生产沙箱与 Compose 需要 Docker。

### 1. 后端（本地，零网络零费用）

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
pytest
ruff check tracegate tests
```

> 如果访问 PyPI 超时，可加国内镜像并清掉代理：`env -u HTTP_PROXY -u HTTPS_PROXY pip install -e ".[dev]" -i https://pypi.tuna.tsinghua.edu.cn/simple`

一键演示（构造一个「手机号脱敏写错」的 PR，输出阻断原因与复现命令）：

```bash
tracegate demo --workdir .tracegate-demo
```

CLI 直接对一个本地仓库跑闸门：

```bash
tracegate gate --repo <git仓库路径> --base <base sha> --head <head sha> \
  --requirements <需求文档.md> --keys R1,R2
```

启动 API 与 worker：

```bash
tracegate serve --host 127.0.0.1 --port 8000
# 另开一个终端
tracegate worker
```

默认使用 SQLite（`backend/tracegate.db`）+ `scripted` 模型 + `subprocess` 沙箱；
`GET /api/docs` 可查看 OpenAPI 文档。环境变量说明见根目录 [.env.example](.env.example)。

### 2. 前端

```bash
cd frontend
npm install
npm run dev        # http://127.0.0.1:3000 ，/api/* 自动代理到 BACKEND_URL（默认 http://127.0.0.1:8000）
npm test           # Vitest 组件测试
npm run typecheck
npm run build
```

Playwright 浏览器冒烟（需先启动后端与前端，并准备一个至少有 2 个提交、含缺陷的本地 Git 仓库）：

```bash
E2E_REPO_PATH=<仓库路径> E2E_REPO_NAME=e2e/shop npx playwright test
```

### 3. 一键演示流程（网页）

1. 打开 `/login`，用任意用户名本地登录（或配置 GitHub OAuth 后走 GitHub 登录）。
2. 工作台登记仓库：填仓库名（如 `demo/shop`）与本地 Git 仓库绝对路径。
3. 进入仓库页：保存默认需求模板（含 `mask_phone` / `export_rows` 验收示例），选择 base / head 提交，创建并排队。
4. 在运行详情页点击「立即执行」：看到需求矩阵、阻断发现（L1 `requirement_unmet`）、探针差分（base=2 / head=1 / unmet），点击发现可展开证据抽屉查看探针源码与输出。

### 4. 生产部署（Compose）

见 [deploy/README.md](deploy/README.md)。**当前尚未在外部服务器实际部署**，本地检查通过后再执行。

## 验证状态（本机实测）

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 后端测试 | `pytest`（backend） | **23 passed**（约 73s，scripted 模型 + subprocess 沙箱） |
| 后端静态检查 | `ruff check tracegate tests` | **All checks passed** |
| CLI 演示 | `tracegate demo --workdir .tracegate-demo` | 正确阻断：R1 `requirement_unmet`（探针 base=2 / head=1 / unmet），R2 `implemented` |
| 合成评测 | `tracegate eval --output eval-report.json` | **50 例全部达标**（详见下表，[docs/eval-report.json](docs/eval-report.json)） |
| 前端单测 | `npm test` | **5 passed**（MatrixTable 2 + EvidenceDrawer 3） |
| 前端类型/构建 | `npm run typecheck` / `npm run build` | 通过，Next.js 15.5 生产构建成功 |
| 浏览器 E2E | `E2E_REPO_PATH=... npx playwright test` | **1 passed**（Chromium，登录→登记仓库→上传需求→创建并执行运行→矩阵渲染） |

### 合成评测结果（backend `tracegate eval`，scripted 模型，零 token 零成本）

50 个真实 Git 仓库用例 = 30 个缺陷用例（8 类）+ 20 个净对照；本机（Windows）耗时 381.7s。

| 指标 | 实测 | 阈值 | 结论 |
| --- | --- | --- | --- |
| 召回率（阻断且证据匹配） | **100.00%**（30/30） | ≥ 70% | PASS |
| 误报率/PR（净对照被阻断） | **0.00%**（0/20） | ≤ 0.5 | PASS |
| 证据正确率（阻断中发现类型/符号/文件匹配） | **100.00%**（30/30） | ≥ 90% | PASS |
| 探针有效率（非 probe_error） | **100.00%**（50/50） | ≥ 95% | PASS |
| tokens / 成本 | 0 / $0.0000 | — | — |
| 延迟 | mean 6423ms，p95 9053ms | — | — |

| 缺陷类别 | 检出 | 净对照类别 | 误报 |
| --- | --- | --- | --- |
| missing_implementation（未实现 / 删除符号） | 4/4 | clean_new_impl（新增函数正确实现） | 0/12 |
| unmet_acceptance（行为错误） | 4/4 | clean_unchanged（需求已满足，仅文档改动） | 0/4 |
| regression（破坏已有验收行为） | 4/4 | clean_multi_requirement（多需求全部实现） | 0/4 |
| failed_suite（破坏项目测试套件） | 4/4 | | |
| secret_added（新增凭据） | 4/4 | | |
| syntax_error（语法错误） | 4/4 | | |
| raises_contract（异常契约未满足） | 3/3 | | |
| boundary_error（边界条件错误） | 3/3 | | |

> 说明：评测报告在最后两处 lint 清理（删除未使用的 import 与局部变量，无行为变化）之前生成；
> 引擎逻辑未改动。Windows 上每个用例都要启动多次 pytest/coverage 子进程，耗时明显高于 Linux。

## 设计边界与已知限制

- **ScriptedModel 评测的是确定性管线，不是 LLM 质量**：验收示例由规则解析，适合零成本回归测试；
  `OpenAIModel`（OpenAI 兼容接口，JSON 修复重试、token/成本统计）已实现但按零花费原则未对真实 API 实测。
- **探针依赖显式验收示例**：`fn(args) == expected` / `fn(args) raises Exc`；没有示例的条目
  会落到 `requirement_unmapped`（L2 警告），不会误阻断。
- **符号索引仅支持 Python**（AST 顶层函数/类/方法）；其他语言只做语法/凭据/测试套件与 diff 级检查。
- **subprocess 沙箱只适合受信任的本地仓库与测试**；不可信代码必须切 `TRACEGATE_SANDBOX=docker`。
- **DockerSandbox 路径未在本机实测**：本机 Docker daemon 未运行，Compile 配置已就绪，待有 Docker 的环境验证。
- **GitHub App 真实回写未实测**：webhook 验签、排队、worker 执行、PR 记录已有测试覆盖；真实 GitHub 评论需配置 App 凭据后联调。
- **外部部署未执行**：按约定先完成本地检查，再由你确认部署。
- 队列基于数据库轮询（Postgres `FOR UPDATE SKIP LOCKED`），适合中小规模；高并发可替换为外部队列。

## 面试可讲的工程点（与 AI Agent 工程栈对应）

- **编排**：`GateEngine` 流水线 + API/worker 异步队列 + worktree 隔离 + 运行审计日志。
- **工具调用**：模型只有 `align` 与 `write_probe` 两个受约束动作，输出必须通过 AST 校验与真实子进程执行。
- **结构化输出与修复循环**：`OpenAIModel` 要求纯 JSON，解析失败自动带错误原因重试一次；非法候选索引/非源码输出安全降级为“无探针”。
- **护栏分层**：L0/L1 阻断、L2 仅警告；`no_evidence` 与 `probe_error` 丢弃，防止模型幻觉变成误报。
- **可观测与成本**：每次运行记录模型、tokens、`cost_usd`、耗时、矩阵状态分布；运行详情页展示证据链。
- **评测**：缺陷注入器 8 类 30 例 + 20 净对照，指标与阈值可复现（`tracegate eval`）。
- **MCP / 集成**：GitHub webhook HMAC 验签、GitHub App JWT、OAuth、PR 评论 markdown 摘要。
- **AI 协作工作流**：本项目由 AI 编码 Agent 按「策划案 → 引擎核心与测试 → API/队列 → 评测 → 前端 → 浏览器 E2E → 部署配置」分阶段推进；
  仓库内 `AGENTS.md` 固定了不变量（模型不得直接阻断、L2 不阻断、测试零网络零费用），使后续 Agent 迭代不破坏护栏。

## License

内部作品集项目，未附开源许可证。
