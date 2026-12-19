# TadaAsk 后端架构升级进度

**P3 索引构建已在独立分支完成实施和离线验证，待评审。** 详见 [P3 交付与验证](#p3-交付与验证) 和 [交接步骤](#下一会话从这里开始)。

## 当前状态

| 阶段 | 状态 | 交接说明 |
| --- | --- | --- |
| P1 配置与资源实例化 | 已合并 | PR #19，合并提交 `2e1f5dff` |
| P2 抽离混合检索 | 已合并 | PR #20，合并提交 `d28beb24` |
| P3 抽离索引构建 | 已实施，待评审 | 从已解析文档构建索引，业务状态与 SSE 留在 Service |
| P4 建立 RAGRuntime | 未开始 | 基于 P2、P3 的接口统一组装 |
| P5 迁移调用方与回归 | 未开始 | 完成 Web 与 Benchmark 的统一接入 |

### Git 交接

- 开发分支为 `codex/refactor-rag-indexing`，从包含 PR #20 的 `main@d28beb24` 创建。未合并、未推送。
- `03ed13cf` 在实现前单独提交了 [PLAN.md](PLAN.md) 和本进度文件。P3 的设计及验收约定见 [P3 实施计划](PLAN.md#p3-实施计划)。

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

## P3 交付与验证

| 提交 | 交付 |
| --- | --- |
| `4d12e158` | 新增 [DocumentIndexer](../../backend/app/rag/indexing/indexer.py)、进度与片段模型、IndexStore 和 [SQLiteIndexStore](../../backend/app/rag/storage/sqlite_index.py)。迁移原写入用例，直接消费索引器并用新会话回读。 |
| `55969b1e` | [Service](../../backend/app/services/indexing/source_item_indexing.py) 负责业务状态、暂停、百分比与事件。[SourceCRUD](../../backend/app/crud/source.py) 按状态条件更新。Web、测试夹具和 [Benchmark](../../backend/benchmarks/rag/runner/tadaask.py) 注入索引器，评测新建清单前检查最终计数。 |
| `a468dd67` | 移除旧写入器、专用批量插入与删除方法、内部写入模型。来源项删除和网页清理仍用原来的向量 ID 查询。 |

### 离线回归

以 `d28beb24` 的代码在文档提交后采集 `backend/.pytest_cache/p3-openapi.json`。该快照仅在本地保留，勿用迁移后代码覆盖。P2 快照未改动。

- [P3.8](PLAN.md#p38-验收与验证) 基线与收尾均通过 32 项定向非 Live 测试、10 条 Smoke 数据包校验和 Ruff。独立索引阶段通过 4 项索引测试，接入阶段通过 16 项定向测试。仅格式化改动的 Python 文件，适配已有测试与夹具，未新增用例。
- 收尾 OpenAPI 逐字一致，包入口独立导入通过。旧符号及核心反向依赖扫描均无匹配。已复核 API、SSE、Job、清理调用方和 P2 详情的完成状态过滤。
- 现有集成测试覆盖管理员上传与索引 Job、SSE 断点回放，以及服务层上传、索引、Fast 检索与删除。以下为临时工作区和命令行人工核对，使用可控组件。

### 独立索引与 P2 检索

在两个临时文件 SQLite 中分别运行旧写入器与新索引器，开启 FTS5 触发器，使用相同条目 ID 和 Fake 组件。新链路直接消费 `DocumentIndexer.index`，未启动 Web 或实例化业务索引服务。

| 场景 | 观察 |
| --- | --- |
| 连续重建 | 依次写入 50、51、2、1 段。排除行 ID 和时间后，片段各列、FTS 命中数、向量 ID、向量值、元数据、嵌入输入及切分器文件名一致。嵌入批长依次为 50、50、1、2、1。缩短后旧词命中为 0，集合只剩目标首段和同来源对照向量，对照词始终命中 1 条。 |
| 批次与 Web 进度 | 51 段依次报告 `(0, None) → (0, 2) → (1, 2) → (2, 2)`。缓存文档的 Web 进度为 0.01、0.3、0.5、0.7、0.9、1.0，提交完成后才有 1.0。 |
| 发布边界 | `abcdefghi` 按 6 字符切分，新会话读到目标两行，FTS 命中 `abcdef` 一次。限定目标 ID 的 Fast 检索在 PROCESSING 时返回空。调用方提交 COMPLETED 后命中 `abcdef`，文件为 `a.md`，第 1 页、First、锚点 `#first`、层级 1。迁移用例也核对了第 2 页 Second。 |

### 中断、重试与业务接入

| 场景 | 观察 |
| --- | --- |
| 安全检查点 | 空文档清理前中断，原 2 行及向量、FTS 命中保留。正常清空只检查一次，准备阶段总批数 0，无批次事件。第二批前中断保留 50 行及对应向量。末批嵌入阻塞期间另一会话成功请求暂停，写完后只计暂停，恢复使用缓存重建成功。 |
| 状态与并发 | 两个工作区并发，各完成 2 篇、跳过 1 次重复领取。完成先提交时后续暂停更新无效。完成前抢先请求暂停只计暂停，抢先改成 COMPLETED 或 PAUSED 只计跳过并携带实际状态。缺失条目及失败更新未命中均只计失败，状态为空且有 error_id。 |
| 跨库失败 | 向量删除报错保留原映射。临时触发器中断 SQL 删除后保留 2 行和 2 条 FTS 命中，向量为 0。中断第二批插入后 SQL、FTS、向量各 50 条。模拟第二批向量部分写入时 SQL 52 行、向量 51 条。各场景重试为 2 段后恢复一致。嵌入数量不足抛出 ValueError。 |
| 向量与取消 | Chroma 1.5.9 内存客户端允许跨请求重复删除及混合缺失 ID，同批重复 ID 和缺失集合分别抛出 DuplicateIDError 和 NotFoundError。阻塞向量删除、添加并各取消两次，均仅调用一次，释放后才传播取消。删除取消保留 SQL，添加同时失败保留 50 行和错误日志。 |
| Job 与订阅 | 关闭订阅后订阅数为 0，Job 仍运行。向量添加阻塞期间 shutdown 等待，释放后 Job 为 CANCELLED，只有开始及进度事件，随后关闭向量库。 |
| Benchmark | 临时工作区通过 `prepare_corpus` 上传并索引两份 Markdown，核对文档映射。复用清单时嵌入调用数保持 2。分别模拟缺少终态、完成数不足、失败、暂停和跳过，均抛 RuntimeError 且不生成清单。 |

### 覆盖边界

未运行全量回归、真实模型、付费服务、真实语料召回或完整聊天引用端到端对照。订阅中断在 Job 管理器层核对，未模拟浏览器网络断开。未做持久化 Chroma 故障恢复或进程强杀实验。强制退出后可能遗留 PROCESSING 或 PAUSE_REQUESTED，仍需人工判断写入归属。正常恢复复用解析缓存并从头重建。

## 下一会话从这里开始

1. 阅读 [AGENTS.md](../../AGENTS.md) 和适用本地规则，核对当前分支、工作区及以上提交。评审 P3 时重点检查状态竞争、取消收尾和重试清理顺序。
2. P3 评审通过后再设计 P4 的 RAGRuntime，先明确自建与借用资源的生命周期。P5 的 Web 和 Benchmark 统一接入仍待后续。

长期目标、架构决策及接口在 [PLAN.md](PLAN.md) 维护。
