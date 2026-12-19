# TadaAsk 后端架构升级进度

**P2 已通过人工评审并合入主线，P3 已完成设计，尚未实施。** 下次从 [P3.7 第 1 步](PLAN.md#p37-实施步骤)固定实施基线开始。接手前请看[交接步骤](#下一会话从这里开始)。

## 当前状态

| 阶段 | 状态 | 交接说明 |
| --- | --- | --- |
| P1 配置与资源实例化 | 已合并 | PR #19，合并提交 `2e1f5dff` |
| P2 抽离混合检索 | 已合并 | PR #20，合并提交 `d28beb24` |
| P3 抽离索引构建 | 方案就绪，待实施 | 从已解析文档构建索引，业务状态与 SSE 留在 Service |
| P4 建立 RAGRuntime | 未开始 | 基于 P2、P3 的接口统一组装 |
| P5 迁移调用方与回归 | 未开始 | 完成 Web 与 Benchmark 的统一接入 |

### Git 交接

- P3 设计时本地 `main` 与本地记录的 `origin/main` 共同指向 `d28beb24`，包含 P2 的三次实现提交。尚未创建 P3 实施分支。
- 已跟踪文件无未提交改动。两份本地文档 `docs/development/PLAN.md` 和 `docs/development/PROGRESS.md` 沿用未跟踪状态，其他克隆或新 worktree 不会自动携带它们。

## P1 已交付

- [配置](../../backend/app/core/config.py) 按入口实例化，保留原环境变量与路径解析规则。配置校验不再创建数据目录。
- [Database](../../backend/app/db/config.py) 管理引擎、会话工厂、迁移、FTS 初始化和释放。[Alembic](../../backend/alembic/env.py) 在应用内复用实例连接，独立 CLI 自行读取配置。
- [AppResources](../../backend/app/resources.py) 统一管理数据库、文件和向量存储。[Web 入口](../../backend/app/main.py) 与 [Benchmark 适配器](../../backend/benchmarks/rag/runner/tadaask.py) 复用资源入口。Benchmark 不再覆盖进程环境变量。
- `99302990` 已将向量库关闭移到线程中，测试装配移入 [conftest.py](../../backend/tests/conftest.py)。当前 `create_app()` 仅接受可选 `app_settings`，不再提供旧的 `initialize_runtime`、`session_factory` 和 `state_overrides` 参数。

### 已有验证记录

以下是 `eda1749a` 的历史验证记录，不能视为合并后完整复测结果。

| 检查 | 结果 |
| --- | --- |
| Ruff、后端与 Benchmark 非 Live 测试 | Ruff 通过，65 个测试通过，应用覆盖率 61.02% |
| 临时工作区隔离 | 两个 SQLite、Chroma 和文件存储实例独立读写，关闭其一后另一实例仍可使用 |
| 启动与清理 | 独立 Alembic 迁移、Web 与 Benchmark 同进程共存、异常时逆序释放均通过 |

共存验证使用模拟模型和临时存储，未执行真实模型召回对照。首次日志测试因临时路径包含花括号失败，改用普通临时目录后通过，断言未放宽。

## P2 已交付

| 提交 | 内容 |
| --- | --- |
| `ac2fa9a2` | 拆分[内部检索模型](../../backend/app/rag/search/models.py)与 Web 请求，独立问题改写开关留在聊天层。简化排名和置信度。 |
| `27a6defe` | 提取 [SearchReader](../../backend/app/rag/search/reader.py) 和 [SQLiteSearchReader](../../backend/app/rag/storage/sqlite_search.py)，向量映射和详情按范围读取，详情复核完成状态。[RAGSearchCRUD](../../backend/app/crud/rag_search.py) 保留来源筛选。 |
| `a7f15710` | 迁移 [HybridSearch](../../backend/app/rag/search/hybrid.py) 和计时工具，统一初检与扩展的并行召回及任务清理。[Chat](../../backend/app/services/search/retrieval.py) 与 [Benchmark](../../backend/benchmarks/rag/runner/tadaask.py) 读取 `SearchResult.hits`。 |

### 离线回归

修改前在 `2e1f5dff` 保存完整 OpenAPI 至 `backend/.pytest_cache/p2-openapi.json`。各阶段与最终复核均逐字一致。该文件是本地缓存，请勿用迁移后代码覆盖。

- 基线及三阶段收尾均通过 20 项定向非 Live 测试、10 条 Smoke 数据包校验和 Ruff。已按阶段格式化改动的 Python 文件。最后一次回归 20 项通过。迁移时修正了空范围用例的旧列表预期，现比较完整返回对象。仅适配已有测试与夹具。
- 包入口独立导入成功。公开请求 9 项，内部选项 15 项，命中含 14 个回读字段与 2 个分数。淘汰类型和字段、算法反向依赖扫描均无匹配。`git diff --check 2e1f5dff HEAD` 通过。

### 临时数据与受控调用核对

以下为本次命令行人工核对，未新增测试文件或用例。

| 场景 | 观察 |
| --- | --- |
| 旧版对照 | 从 `2e1f5dff` 临时加载旧检索器，模拟读取与模型，两个非空来源中一个向量查询失败。Fast、Adaptive 达标均返回片段 [2, 3]，RRF 分约为 0.032002、0.015873。Adaptive 转 Full 和显式 Full 顺序相同，分数约为 0.056196、0.054437。新旧两版重排分均为 1.0，四次累计扩展调用数依次为 0、0、1、2。 |
| 判断和融合 | 原始候选统计为 3、3、2，置信度为 2、1、1。三项恰好达标时直接返回，逐项提高下限时均转 Full。占位与重复样例得分 0.583333，同分保序 [8, 3]。 |
| 授权和回读 | 空范围下四项读取和模型、向量调用均为零，调试为空。有范围且无命中时 Fast 仍返回 FAST。向量各用 [11, 12] 和 [21]，四项读取均用 [11, 12, 21]。内存 SQLite 中空范围、越界均无映射或详情，[2, 999, 1] 回读为 [2, 1]，状态改为 PENDING 后详情为空。 |
| 聊天入口 | 内存 SQLite 下访客绑定私有来源时返回 400，改为公开后可检索已完成条目。无结构化能力时两个入口均关闭改写，Adaptive 降为 Fast，Full 返回 400。 |
| 调试和异常 | 修改扩展副本和诊断字典不影响下一次调用，关闭调试后命中和分数一致。缺少扩展模型时抛出 ValueError。模拟 SQL 超时和取消均向上传播，结束时仅余主协程。 |
| 消费者 | 同输入下聊天与评测均返回 [2, 3] 且两项分数逐条一致。核对引用编号、标识、标题、空文件名、URL、章节、页码、锚点和摘录。评测保留原文空白及文档映射，排名从 1 开始。预算设为 1 时首次尝试 1 次，缓存命中 0 次，新问题触发 RetrievalLimitReached。 |

未运行真实模型、付费服务、全量回归或真实语料召回评测。访客启用 RAG 仅核对到插件与来源筛选，未做完整访客 HTTP/SSE 端到端验证。未单独构造仅改变前两名分差的对照，代码中已删除分差判断。

## P3 设计与基线

- 已核对 [Web 装配](../../backend/app/main.py)、[业务索引服务](../../backend/app/services/indexing/source_item_indexing.py)、[Benchmark](../../backend/benchmarks/rag/runner/tadaask.py) 和测试夹具。当前仍在使用旧 `DocumentChunkIndexWriter`，目标实现及迁移边界见 [P3 实施计划](PLAN.md#p3-实施计划)。
- 在 `d28beb24` 运行 [P3.8](PLAN.md#p38-验收与验证) 的现有定向非 Live 测试，32 项通过。Smoke 数据包 10 条通过，Ruff 检查通过。此为改动前基线，未执行真实模型、真实召回评测或新旧索引对照。
- 尚未保存 `backend/.pytest_cache/p3-openapi.json`。P2 的快照独立保留。仅设计了暂停与完成竞态、失败重试、跨库清理和取消的验收标准，尚无 P3 实现结果。

## 下一会话从这里开始

1. 读取 [AGENTS.md](../../AGENTS.md)、适用的本地规则和 [P3 实施计划](PLAN.md#p3-实施计划)。核对 Git 状态与设计基线，保留本地文档和无关改动。
2. 收到实施指令后按 [P3.7](PLAN.md#p37-实施步骤) 创建或接续 `codex/refactor-rag-indexing`，先采集 P3 OpenAPI 快照并复核基线。第一批实现 `DocumentIndexer`、`IndexStore` 与 `SQLiteIndexStore`，保留旧实现用于隔离对照。
3. 接入 Service 与三处装配后清除旧写入路径，按 [P3.8](PLAN.md#p38-验收与验证) 记录验证及覆盖缺口。P4 的统一装配和 P5 的调用方迁移留待后续。

长期目标、架构决策及接口在 [PLAN.md](PLAN.md) 维护。
