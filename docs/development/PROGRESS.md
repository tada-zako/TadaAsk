# TadaAsk 上线与分发 · L2 交接

**2026-12-31 · L2.1 架构整理与取消回归已完成，暂停在 L2.2 之前。** 基线 `main@c4df5633`（PR #26），计划提交 `097c5eea`，本地分支 `feat/l2-usage-limits`。下次从 **[L2.2](PLAN.md#l22)** 开始。尚未部署，输入输出上限、审核和金额预算尚未接入。

## 接手顺序

1. 阅读 [AGENTS.md](../../AGENTS.md) 和本地开发约定，检查 `git status -sb`、`git log -1 --oneline` 及当前计划版本。当前迁移头为 `81def6a7c3bd`。不要切到 L1 分支取代码。
2. 先读 [PLAN.md](PLAN.md) 的范围和配置表，再读当前单元及 [L2.4](PLAN.md#l24) 的错误约定。每次只开放已实现的配置。现有内存限流继续保留，新增额度和审核配置默认关闭，访客入口默认开放。取消接口统一校验来源和归属。
3. 从[访客入口](../../backend/app/api/visitor/endpoints/chat.py)的模型参数和[聊天编排](../../backend/app/services/chat/chat_orchestrator.py)的上下文预算开始。把实际输入与引用快照对齐，覆盖辅助请求。高审核须与 Widget 清理受保护临时回答的逻辑配套交付。
4. 在隔离环境按计划末尾的命令做定向回归。新增自动化用例前先向用户说明覆盖范围和原因并取得确认。已确认的用例范围包括 L2.1 及本轮取消回归。
5. 每个可验证单元完成后在下表标记状态，追加提交、实际行为、执行命令与结果、尚未覆盖的风险和下一个入口。若实现偏离计划，同步更新原因。仅提交该单元涉及的文件。

## 交付状态

| 单元 | 状态 | 交接时要留下的证据 |
| --- | --- | --- |
| [L2.1 访客准入](PLAN.md#l21) | 已完成 | `bc1a35ba` 准入与迁移，`0ba223ad` 数据访问分层 |
| [L2.2 输入输出与审核](PLAN.md#l22) | 待执行 | 最终请求参数、实际引用与快照、超限和流末拒答在前后端与后续历史中的表现 |
| [L2.3 金额预算](PLAN.md#l23) | 待执行 | 费率核对日期、第二次迁移、三类调用方的出站计数、并发预留及异常结算对账 |
| [L2.4 交互与回归](PLAN.md#l24) | 部分提前完成 | `ea1810e9` 只使用活跃快照并隔离迟到响应。上游建连、逐块读取与取消监听已提取至 [ProviderStreamManager](../../backend/app/services/chat/provider_stream_manager.py)。待完成审核及预算的 SSE 终态、Widget 提示及整体验收 |

## L2.1 架构整理与取消回归

- `0ba223ad` 将部署归属与启用状态查询移入 [ProjectCRUD](../../backend/app/crud/project.py)。[日计数服务](../../backend/app/services/visitor_quota.py) 持有会话和短事务，[VisitorQuotaCRUD](../../backend/app/crud/visitor_quota.py) 负责 SQLite 写锁、条件递增与过期清理。临时库监听确认先取得写锁再读取时钟，单次 UPSERT 后提交才放行，超限回滚，首笔成功后另开事务清理。迁移头未变。根目录 [AGENTS.md](../../AGENTS.md) 补入一条分层原则。
- `ea1810e9` 简化 `c77ba766`。提问由 [Widget 中间件](../../backend/app/api/visitor/widget_cors.py) 读取一次当前部署配置，取消和预检只看活跃快照，实际请求通过 `request.state` 复用验证结果。限流等待后[注册表](../../backend/app/services/chat/generation_registry.py) 复核任务和归属。注销后不再缓存来源。限流期间注销仍可跨域读到 `cancelled=false`，请求到达前就已注销则无允许跨域的响应头。[Widget](../../frontend/src/widget/composables/use-widget-chat.ts) 忽略已完成或已切换会话的取消异常。
- `83219d45` 将 `5f1ed73b` 的上游流管理改为组合退出栈，进入清理范围后再建连。曾用本地 OpenAI SDK 模拟传输复现 ASGI 断连时二次取消打断关流，因此回收和关流仍需 AnyIO 清理保护。主动停止与断连测试均只关闭一次并释放注册项和租约。另用隔离上下文核对主动停止、断连及普通异常均传到退出回调，未遗留等待任务。
- 后续将流管理器从[聊天编排](../../backend/app/services/chat/chat_orchestrator.py)提取到 [provider_stream_manager.py](../../backend/app/services/chat/provider_stream_manager.py)。`open()` 返回原始响应流，`iter_text()` 封装逐块读取和读取前后的取消检查，建连与读取共用一个停止监听。已发送字符计数、关流后的取消检查、部分回答写回与 SSE 终态仍由编排负责。未进入 L2.2。

### 本轮验证

后端按下文的隔离方式运行非 live 测试。每次仅格式化改动的 Python 文件，`ruff check app tests` 和 `git diff --check` 通过。以下各批有重叠。

| 改动 | 定向检查 | 结果 |
| --- | --- | --- |
| 持久化分层 | [L2.1 测试命令](PLAN.md#执行与验收清单) | 18 项通过 |
| 取消及来源 | L2.4 后端清单中的访客准入、聊天管线、限流、请求日志和聊天单测 | 29 项通过，SQLAlchemy 监听确认取消 POST 与 OPTIONS 均为零 SQL |
| 上游流封装 | L2.4 后端清单加 `tests/integration/test_database.py` | 8 个文件，39 项通过 |
| 提取流管理器 | `tests/unit/test_chat.py`、`tests/integration/test_chat_pipeline.py`、`tests/integration/test_visitor_quota.py`、`tests/integration/test_provider_contracts.py` | 26 项通过，覆盖建连、首块与块间取消、断连关流、部分回答写回及正常完成 |
| Widget | `pnpm test:run tests/unit/widget tests/integration/widget tests/unit/shared/sse.test.ts` | 4 个文件，14 项通过，含回答完成及切换会话后的迟到取消异常 |

在 `frontend/` 执行 `pnpm typecheck` 和 `pnpm build:widget` 均通过。构建仍提示主包 717.29 kB，gzip 后 242.74 kB。隔离的本地 API 只提供 OpenAPI，执行 `pnpm update-api` 后生成文件无差异。未调用真实模型，未验证公网代理、真实浏览器部署或供应商停止计费的时点。

### 后续衔接

L2.2 从已验证的请求范围和已加载的配置组装策略。普通模式保留已发送的部分回答，高审核模式须在取消、断连和失败时丢弃未获准内容。L2.3 由 Provider 上报实际调用状态，服务协调独立账本事务，CRUD 或 Store 封装写锁和条件更新。即使在建连阶段取消也要按是否发出、是否有回执决定结算，未知用量保留预留。取消接口不访问账本。L2.4 仍需联调 HTTP、SSE 与浏览器端的完整演示流程。

## L2.1 首版实现与验证记录

- 默认开放访客且不写日计数。设置 `VISITOR_CHAT_ENABLED=false` 只暂停新提问。设置 `VISITOR_REQUESTS_PER_IP_PER_DAY=20` 可启用示例限额。修改环境变量后需重载服务。关闭内存限流不解除日限额。
- [准入依赖](../../backend/app/api/visitor/endpoints/chat.py)在有效来源、消息、模型、资料及并发检查通过后调用[日计数服务](../../backend/app/services/visitor_quota.py)。取得 SQLite 写锁后再读取北京时间以防等待跨日。独立事务原子增加次数，提交后才进入 SSE。获准后取消不退款。每个进程每天第一次获准后另开短事务清理之前日期的 IP 记录，无流量或关闭日限额期间不主动清理。
- 首版提前完成 L2.4 的取消来源与归属检查。取消单独使用分钟窗口，不依赖新提问所需的模型和资料。已验证暂停和额度用满时取消可达。`c77ba766` 消除了两次数据库查询，`5f1ed73b` 解决了停止时仍需等待上游下一块的问题。后续调整见上方架构整理记录。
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
