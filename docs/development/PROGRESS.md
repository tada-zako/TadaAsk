# TadaAsk 上线与分发 · L2 交接

**2026-12-30 · L2.1 已完成本地验证。** 基线 `main@c4df5633`（PR #26），计划提交 `097c5eea`。原计划分支已在本地改名为 `feat/l2-usage-limits`，继续在该分支执行 **[L2.2](PLAN.md#l22)**。尚未部署，输入输出上限、审核和金额预算尚未接入。

## 接手顺序

1. 阅读 [AGENTS.md](../../AGENTS.md) 和本地开发约定，检查 `git status -sb`、`git log -1 --oneline` 及当前计划版本。当前迁移头为 `81def6a7c3bd`。不要切到 L1 分支取代码。
2. 先读 [PLAN.md](PLAN.md) 的范围和配置表，再读当前单元及 [L2.4](PLAN.md#l24) 的错误约定。每次只开放已实现的配置。现有内存限流继续保留，新增额度和审核配置默认关闭，访客入口默认开放。取消接口统一校验来源和归属。
3. 从[访客入口](../../backend/app/api/visitor/endpoints/chat.py)的模型参数和[聊天编排](../../backend/app/services/chat/chat_orchestrator.py)的上下文预算开始。把实际输入与引用快照对齐，覆盖辅助请求。高审核须与 Widget 清理受保护临时回答的逻辑配套交付。
4. 在隔离环境按计划末尾的命令做定向回归。新增自动化用例前先向用户说明覆盖范围和原因并取得确认。本轮确认仅覆盖 L2.1。
5. 每个可验证单元完成后在下表标记状态，追加提交、实际行为、执行命令与结果、尚未覆盖的风险和下一个入口。若实现偏离计划，同步更新原因。仅提交该单元涉及的文件。

## 交付状态

| 单元 | 状态 | 交接时要留下的证据 |
| --- | --- | --- |
| [L2.1 访客准入](PLAN.md#l21) | 已完成 | `bc1a35ba`，见下方迁移和回归记录 |
| [L2.2 输入输出与审核](PLAN.md#l22) | 待执行 | 最终请求参数、实际引用与快照、超限和流末拒答在前后端与后续历史中的表现 |
| [L2.3 金额预算](PLAN.md#l23) | 待执行 | 费率核对日期、第二次迁移、三类调用方的出站计数、并发预留及异常结算对账 |
| [L2.4 交互与回归](PLAN.md#l24) | 部分提前完成 | 已接入取消来源与归属校验、独立短期限流和 L2.1 HTTP 错误。待处理上游等待中断、SSE 终态、Widget 提示及整体验收 |

## L2.1 实现与验证记录

- 默认开放访客且不写日计数。设置 `VISITOR_CHAT_ENABLED=false` 只暂停新提问。设置 `VISITOR_REQUESTS_PER_IP_PER_DAY=20` 可启用示例限额。修改环境变量后需重载服务。关闭内存限流不解除日限额。
- [准入依赖](../../backend/app/api/visitor/endpoints/chat.py)在有效来源、消息、模型、资料及并发检查通过后调用[日计数服务](../../backend/app/services/visitor_quota.py)。取得 SQLite 写锁后再读取北京时间以防等待跨日。独立事务原子增加次数，提交后才进入 SSE。获准后取消不退款。每个进程每天第一次获准后另开短事务清理之前日期的 IP 记录，无流量或关闭日限额期间不主动清理。
- 为避免取消独立限流后仍可凭生成 ID 跨项目操作，提前完成 L2.4 的取消来源与归属检查。取消单独使用分钟窗口，校验项目、Widget、Origin 和生成归属，不依赖新提问所需的模型和资料。已验证暂停和额度用满时取消可达，错误来源、其他项目和管理员生成不受影响。模拟上游恢复吐字后才观察到取消终态，等待首块时立即中断仍属 L2.4。
- [新增集成测试](../../backend/tests/integration/test_visitor_quota.py)与现有测试覆盖空库迁移、从 `9c334119d1f9` 升级保留项目设置、会话和消息、并发争最后一次仅一条获准、重开数据库后调低上限仍拒绝、午夜前半秒返回 `Retry-After: 1`、换日和过期清理。还验证了跨项目共享、IPv4 映射地址和 IPv6 规范化、换 IP、缺失计数表、无有效资料、拒绝后释放租约和无多余调用。临时库另测写锁超时拒绝，解锁后重试只记一笔。隔离配置检查覆盖默认值、8 种非法限额及示例配置。
- 后端在 `backend/` 用 `uv run --offline` 执行 `alembic heads`、仅改动文件的 `ruff format` 和 `ruff check app tests`，均通过。用 Python 在导入应用前将 `Settings.model_config["env_file"]` 设为 `None`，通过 `pytest.main` 执行以下参数，27 项通过。

```text
-q -m "not live" tests/unit/test_rate_limit.py tests/integration/test_database.py tests/integration/test_api.py tests/integration/test_chat_pipeline.py tests/unit/test_chat.py tests/unit/test_request_logging.py tests/integration/test_visitor_quota.py
```

- 在隔离的本地 8000 端口禁用启动流程并提供 OpenAPI，`frontend/` 执行 `pnpm update-api`。生成差异限于访客提问和取消接口。`pnpm typecheck`、计划中 L2.4 的 `pnpm test:run`（5 个文件，16 项）与 `pnpm build:widget` 均通过。构建提示主包压缩前 717.18 kB，gzip 后 242.71 kB。未调用真实模型，未验证公网代理链、进程重启时的在途请求或生产部署。

## 已对齐的边界与待验证假设

- 同一匿名访客以可信客户端 IP 近似。每次获准提问扣一次，全站每次实际 LLM 调用单独预留。管理员聊天计入金额，不占访客次数。本地演练暂按每个 IP 每天 20 次、每次访客模型调用输入 8192 和输出 1024 token、全站每天 5 元、北京时间零点重置。额度按高价估算，不保证与供应商实扣一致。
- 保留完整问答流程，用部署参数组合演示场景。现有项目已能设置访客输出长度，L2 只补服务端上限与实际调用的一致性。峰谷开关留给部署层，用量通过本机记录和供应商账单核对。**不在应用内加时段调度或 Admin Console 用量页。**
- 部署前需复核可信代理链、模型 ID 与费率、预算余量、独立项目和凭据。Compose 信任 X-Forwarded-For，外层代理须覆盖外部传入的头并禁止直连内部端口。启用日限额后无法获得有效 IP 会拒绝新提问。
- L1 在 `codex/l1-docs-site` 并行，允许先发布静态文档，实际 Widget 接入等服务部署之后。本分支没有检查 L1 的改动。两线若修改同名计划文件，合并时按阶段保留各自最新状态和验证记录。L1、L2 完成后再展开 L3 部署选型、L4 接入与公开验证、L5 短视频与分发。

## 历史入口

上阶段后端重构和 Benchmark 单轮优化的完整计划、验证与遗留事项保存在基线提交。评测操作见 [RAG Benchmark README](../../backend/benchmarks/rag/README.md)。独立评测进程的运行预算与本次在线服务日预算分开。需查历史时在仓库根目录执行以下命令。

```powershell
git show c4df5633:docs/development/PLAN.md
git show c4df5633:docs/development/PROGRESS.md
```
