# TadaAsk 后端架构升级计划

**下一步由执行会话实施 [P4 建立 RAGRuntime](#p4-与-p5)。** P1 至 P3.6 已合入 `main`，规划基线为 `f8ddaf83`（PR #23）。P4 的职责边界和新增少量离线测试已确认，代码尚未实施。P5 单独规划。

新会话先读 [AGENTS.md](../../AGENTS.md)、本地约定和 [PROGRESS.md 的交接](PROGRESS.md#下一会话从这里开始)。阅读下方关键决策和会话规范，按 [P4 实施与验收](#p4-实施与验收)执行。P3.6 最终行为和合并前的验证记录见 [PROGRESS.md](PROGRESS.md#p36-最终复审)。

| 阶段          | 当前源码证据                                                                                                                                                                                                                                                                                                                                                                                                                 | 交付边界                                                              |
| ------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------- |
| P1 配置与资源 | [open_resources](../../backend/app/resources.py) 用 `AsyncExitStack` 管理数据库与向量库，Web 和评测分别传入配置                                                                                                                                                                                                                                                                                                              | 已合入 `2e1f5dff`                                                     |
| P2 混合检索   | [HybridSearch.search](../../backend/app/rag/search/hybrid.py) 已由 [Chat 检索服务](../../backend/app/services/search/retrieval.py) 和评测调用                                                                                                                                                                                                                                                                                | 已合入 `d28beb24`                                                     |
| P3 索引构建   | [DocumentIndexer.index](../../backend/app/rag/indexing/indexer.py) 接收解析文档和目标，输出阶段与批次进度                                                                                                                                                                                                                                                                                                                    | 已合入 `ff08291c`                                                     |
| P3.5 业务事务 | [正文准备](../../backend/app/services/indexing/content.py)、[领取与状态转换](../../backend/app/services/indexing/lifecycle.py)、[索引编排](../../backend/app/services/indexing/source_item_indexing.py) 已分离。本地文件与网页共用[正文编解码](../../backend/app/services/document_codec.py)。[API](../../backend/app/api/deps.py) 和 [SQLiteIndexStore](../../backend/app/rag/storage/sqlite_index.py) 已分开管理会话和事务 | 已合入 `ff08291c`，含 `6865b142`、`7295c2c2`                          |
| P3.6 缺陷修复 | [任务管理器](../../backend/app/services/jobs/rag_job_manager.py)按条目分配任务，独立关闭慢订阅。[删除服务](../../backend/app/services/sources/deletion.py)由手动和网页清理共用                                                                                                                                                                                                                                               | A、B 已合入 `d960de72`（PR #22），C 及收尾已合入 `f8ddaf83`（PR #23） |
| P4、P5        | [Web 初始化](../../backend/app/main.py) 和 [TadaAskRuntime._build](../../backend/benchmarks/rag/runner/tadaask.py) 仍各自创建 `HybridSearch` 与 `DocumentIndexer`                                                                                                                                                                                                                                                            | P4 新增统一装配并独立验收，P5 再迁移两个调用方                        |

## 关键决策及理由

目标是在独立 Python 进程打开指定工作区，索引已解析文档、按指定范围检索并释放资源。Web、Benchmark 和未来工具共用核心算法。保留模块化单体、SQLite、Chroma 和现有 ORM。暂不引入 Agent、MCP、插件系统、微服务或独立发行包。

依赖方向保持为入口组装资源，上层服务调用 `app/rag/`。核心算法可依赖显式传入的存储和模型，不反向导入 API、聊天、任务管理或评测。查询扩展影响召回，放在 RAG。多轮改写依赖会话，留在 Chat。

- **资源归入口管理。** 每个工作区显式传入配置和依赖。借用方不关闭外部资源。Web 停止时先等待后台 Job 退出，再关闭向量库和数据库。
- **RAG 负责索引与检索。** [检索模型](../../backend/app/rag/search/models.py)区分授权范围、执行参数与结果。上层[筛选来源](../../backend/app/crud/rag_search.py)，保留管理员与访客的权限差异。空范围短路，[SQLiteSearchReader](../../backend/app/rag/storage/sqlite_search.py) 按范围映射候选，回读详情时复核 `COMPLETED`。保留 RRF 排名、权重、实际执行模式与按次隔离的调试信息。
- **业务层控制发布。** 本地上传仅存原件，首次索引按需解析，网页抓取直接保存正文。缺失和空正文含义不同。重建时先按旧映射清向量再清片段，空文档也清旧。写入先提交 SQL 映射再写向量，失败可按映射清理。恢复复用正文并重建索引。业务层负责暂停检查点、进度、终态提交与 SSE，Chat 负责会话改写和引用快照。
- **评测按文档验收。** `TadaAskRuntime._materialize_index` 仍经上传和索引 Service 建库。`SYNC_COMPLETE` 仅表示流程结束，完成数须等于预期且失败、暂停、跳过都为零才写 `index.json`。保留清单复用、文档映射、模型预算、断点续跑和计分口径。

## 异步会话与事务规范

**自行创建写会话时，外层管理会话，内层管理事务。** 适用于 API、Service、RAG 存储和评测。沿用 [get_db](../../backend/app/api/deps.py) 和 [SQLiteIndexStore](../../backend/app/rag/storage/sqlite_index.py) 的写法，等价的两层嵌套也可以。

```python
async with self.session_factory() as session, session.begin():
    ...  # 短事务内执行数据库写入
```

- 避免 `async with self.session_factory.begin() as session`，包括 `factory.begin()` 等别名。[锁定版本](../../backend/uv.lock) SQLAlchemy 2.0.49 的 [`_AsyncSessionContextManager.__aexit__`](https://github.com/sqlalchemy/sqlalchemy/blob/rel_2_0_49/lib/sqlalchemy/ext/asyncio/session.py#L1784-L1804) 依次等待事务和会话退出。若前者在提交或回滚时抛错，后者会被跳过。分开管理可确保外层仍执行退出。不能据此断言每次都泄漏连接。
- 只读用 `async with factory() as session`。借用调用方的会话时保留原事务归属。已有 `session.begin()` 和 `engine.begin()` 不在禁用范围内。等待 worker、解析、嵌入和外部存储操作均放在业务事务外。
- 后端交付前在仓库根目录运行 `rg -n '\.begin\(\) as session\b' backend/app backend/benchmarks backend/tests`，逐项检查是否为会话工厂。改动会话边界时，用隔离数据库验证正常、事务体出错和提交失败三条路径，检查会话退出、连接归还、异常传播与下一阶段副作用。P3.5 的历史验证见[评审收尾结果](PROGRESS.md#p35-评审收尾结果)。

## P4 与 P5

**P4 交付一个可以独立使用的装配入口。** 指定工作区后，调用方能取得配套的索引器和检索器，写入已解析文档，再在给定范围内检索。自行打开的工作区随上下文退出，借来的资源仍由原调用方管理。P4 只新增 `backend/app/rag/runtime.py` 和 `backend/tests/integration/test_rag_runtime.py`，完成后更新进度。以下路径相对 `backend/`。

### P4 职责与现状

| 当前实现                                                                                                                                                                                                                                                          | P4 如何处理                                                                                                                    |
| ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| [open_resources](../../backend/app/resources.py) 根据 [Settings](../../backend/app/core/config.py) 派生的数据库和存储配置打开工作区。[Database](../../backend/app/db/config.py) 管理迁移、FTS 和会话工厂                                                          | Runtime 可以借用已就绪的 `AppResources`，也可以通过 `open_resources` 自行打开工作区                                            |
| [Web](../../backend/app/main.py) 和 [评测](../../backend/benchmarks/rag/runner/tadaask.py) 各自构建切分器、全文分词、嵌入、重排、查询扩展和两条读写链路                                                                                                           | 在新模块写一份可独立运行的装配。两个旧入口暂时保留，P5 对照迁移后再清除重复。Web 的 TokenCounter 还需要同一个嵌入分词器        |
| [DocumentIndexer](../../backend/app/rag/indexing/indexer.py) 接受已提交的目标和 [ParsedDocument](../../backend/app/ingestion/models.py)，异步迭代时才执行写入。[业务服务](../../backend/app/services/indexing/source_item_indexing.py) 控制领取、暂停、发布和事件 | 直接提供索引器。调用方独占目标，保证写入期间不可检索。索引器只处理片段与向量。来源创建、原件与正文保存、业务状态转换均留在上层 |
| [HybridSearch](../../backend/app/rag/search/hybrid.py) 接受[授权范围和单次参数](../../backend/app/rag/search/models.py)。[读取器](../../backend/app/rag/storage/sqlite_search.py) 在回读详情时限定条目并复核 `COMPLETED`                                          | 直接提供检索器。权限筛选、多轮改写、引用、模型调用预算都留在原调用方。查询扩展用的 `completer` 仍按次传入                      |

**调用方在写入前准备目标，在写入后决定能否发布。** 把以下约定写入 Runtime 的使用说明。

- 入口供可信的进程内调用方使用。新工作区只有表和存储，尚无来源、条目或向量集合。[Chroma](../../backend/app/rag/chromadb.py) 写入时只打开已有集合。首次建源时由调用方创建集合，同一来源后续索引复用它。已有工作区使用该来源原来的集合名，不能因缺失而静默新建空集合。
- [IndexTarget](../../backend/app/rag/indexing/models.py) 的条目 ID、集合名必须来自同一工作区中相互关联的条目和来源。调用方独占已提交、不可检索的条目。索引器按条目 ID 清旧映射，按集合名写向量，无法据此校验权限或判断当前执行者是否仍有发布权。
- [SQLiteIndexStore](../../backend/app/rag/storage/sqlite_index.py) 先提交片段映射，再由索引器写向量。看到最后一批进度也要等迭代正常结束。异常、提前关闭或取消时不发布。独立演练只操作自己新建的临时条目，完成时使用已有条件更新。Web 和评测仍走[业务索引服务](../../backend/app/services/indexing/source_item_indexing.py)及[生命周期服务](../../backend/app/services/indexing/lifecycle.py)，保留领取、暂停、删除和失败处理。

### P4 最小接口与资源归属

统一使用 `from app.rag.runtime import RAGRuntime`。[app.resources](../../backend/app/resources.py) 已经从 [app.rag](../../backend/app/rag/__init__.py) 导入向量库工厂。在包初始化时反向导入 Runtime 会使其中一种导入顺序遇到尚未初始化的模块。保留子模块入口，避免改动现有包导出。

| 调用方式                                                                      | 工作区从哪里来                                                                                         | 资源由谁关闭                                                                                                                             |
| ----------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------- |
| `async with RAGRuntime.open(settings=settings, migrate=True) as runtime`      | 显式传入配置和必填的迁移开关。新库用 `True`，结构兼容的现有库可用 `False`                           | 在 `open_resources` 内完成装配并交给调用方。正常退出、装配失败或使用方抛错时，沿用已登记的清理动作，先关闭向量库再关闭数据库 |
| `runtime = RAGRuntime.from_resources(settings=settings, resources=resources)` | 调用方已经打开并初始化资源。直接使用传入实例的会话工厂和向量库。配置只决定模型、缓存和切分参数         | 同步组装组件，不另开工作区、不迁移或初始化 FTS。无论装配成功还是失败，都由外层所有者关闭                                                 |

公开字段只保留 `resources`、`indexer`、`searcher`。自行打开时，独立调用方通过 `resources` 准备目标和提交发布。两条路径共用 `from_resources` 组装读写组件，不保存完整 Settings，不长期持有会话，不引入所有权标志、第二套退出栈或 Runtime 的 `close()`。

- **工作区须可写。** `migrate` 只决定是否调用 [Alembic upgrade head](../../backend/app/db/config.py)。两种取值都会设置 SQLite 连接参数、执行 [FTS 建表和触发器 DDL](../../backend/app/db/fts.py)，也可能创建存储目录。`False` 不提供只读或旧结构兼容保证。初始化失败时传播错误，不自动换模式重试。释放资源不会回滚已经提交的变更。
- **迁移复核。** 在 `f8ddaf83` 的空内存库直接初始化 FTS，触发器因缺少 `document_chunks` 报错。另一内存库迁移到 `9c334119d1f9` 并初始化 FTS 后，重复执行这两步，Alembic 版本和 SQLite 的 `schema_version` 均未变化。该结果只覆盖当前版本的这条路径。
- **在启动阶段构建一次。** 两个入口都会同步加载[分词器](../../backend/app/utils/tokenizer.py)、[嵌入](../../backend/app/rag/embedding.py)和[重排](../../backend/app/rag/rerank.py)，冷启动可能下载文件并阻塞当前事件循环。异步上下文负责资源生命周期。P4 面向独立脚本和启动期装配，避免逐请求初始化。当前适配器没有显式关闭接口，按实例复用，退出后调用方释放引用，不承诺立即回收模型内存。
- **先结束使用再释放资源。** Runtime 不接管调用方另起的任务。退出前应等待任务收尾，提前停止索引时关闭异步生成器。索引中的向量增删已用 [wait_for_storage](../../backend/app/utils/async_tasks.py) 等待在途操作后传播取消。现有向量查询没有同等保证，见[查询取消的独立修复](#查询取消的独立修复)。

下面的伪代码固定公开字段、参数和依赖关系。实现时沿用项目类型标注和中文注释。

```python
@dataclass(frozen=True, kw_only=True)
class RAGRuntime:
    resources: AppResources
    indexer: DocumentIndexer
    searcher: HybridSearch

    @classmethod
    @asynccontextmanager
    async def open(
        cls, *, settings: Settings, migrate: bool
    ) -> AsyncIterator[Self]:
        async with open_resources(
            settings.database_config(), settings.storage_config(), migrate=migrate
        ) as resources:
            yield cls.from_resources(settings=settings, resources=resources)

    @classmethod
    def from_resources(cls, *, settings: Settings, resources: AppResources) -> Self:
        sessions = resources.database.session_factory
        tokenizer = embedding_tokenizer_factory(
            embedding_mode=settings.embedding_backend,
            model_name=settings.embedding_model_name,
            cache_dir=settings.hf_hub_cache_dir,
        )
        splitter = TokenAwareTextSplitter(
            tokenizer=tokenizer,
            chunk_tokens=settings.chunk_size_tokens,
            overlap_tokens=settings.chunk_overlap_tokens,
            window_tokens=settings.chunk_window_tokens,
            splitter_strategy="ast",
        )
        fts = SQLiteFTSProvider(tokenizer=JiebaFTSTokenizer())
        embedding = embedding_provider_factory(settings)
        rerank = rerank_provider_factory(settings)
        return cls(
            resources=resources,
            indexer=DocumentIndexer(
                store=SQLiteIndexStore(session_factory=sessions),
                vector_db=resources.vector_db,
                text_splitter=splitter,
                embedding=embedding,
                tokenize_for_index=fts.tokenize_for_index,
            ),
            searcher=HybridSearch(
                reader=SQLiteSearchReader(session_factory=sessions, fts_provider=fts),
                vector_db=resources.vector_db,
                query_expander=QueryExpander(),
                embedding=embedding,
                rerank_provider=rerank,
            ),
        )
```

**与现有入口对照。** 已核对 `f8ddaf83` 的 [Web](../../backend/app/main.py) 和 [Benchmark](../../backend/benchmarks/rag/runner/tadaask.py)。以下是装配规则，具体数值取调用方已解析的配置。

- 两端都使用 `ast` 和同样的三个切分参数。Web 读取 [Settings](../../backend/app/core/config.py)，评测把 [AppConfig](../../backend/benchmarks/rag/runner/schemas.py) 的参数显式传给 Settings。默认情况下 Web 把重叠量 0 换算成块长的 15%，评测默认显式给 150。默认块长 1000 时二者一致，换块长或覆盖配置时允许不同。
- [嵌入分词器工厂](../../backend/app/utils/__init__.py) 使用 Hugging Face 缓存路径，嵌入和重排使用[现有工厂](../../backend/app/rag/__init__.py)读取 FastEmbed 缓存路径。读写共享嵌入实例和全文分词配置。分词器只作为切分器的输入，P4 不公开这个字段，也不预设 Chat 所需的计数接口。
- [JiebaFTSTokenizer](../../backend/app/rag/utils/fts_tokenizer.py) 的默认值与两端的显式参数一致。[QueryExpander](../../backend/app/rag/query_expand.py) 的默认值与 Web 显式传入的 `prompt_v1`、启用缓存、512 条、3600 秒一致，评测直接用默认值。每个 Runtime 单独创建扩展缓存。
- 复用现有 `indexer.index(...)` 和 `searcher.search(...)`。保留索引检查点、进度、异常、检索选项、实际执行模式及调试结果，不追加同名转发方法。Runtime 不实例化 `Settings()`，不修改进程环境，不导入 Web、业务服务或评测，不新增配置模型或通用依赖容器。

### P4 实施与验收

1. **核对基线。** 在仓库根目录执行 `git status -sb --untracked-files=all` 和 `git log -8 --oneline --decorate`。保留工作区已有的约定、文档和其他改动。核对上表两个入口、`open_resources` 和读写构造参数。若已有部分实施，先按下面的验收条件找缺口。
2. **实现统一入口。** 新建 `app/rag/runtime.py`，按上节实现两种构造方式。在类和入口的说明中写清资源有效期、已提交目标和发布责任。只需组装现有组件，不改 P1 的资源工厂、P2/P3 核心、Service、API、数据库、Web、评测或前端。
3. **补三项离线测试。** 用户已授权执行会话在 `tests/integration/test_rag_runtime.py` 新增下表范围的用例。按 [pytest 配置](../../backend/pyproject.toml)标记 integration。复用第一项的读写流程做独立进程演练，避免维护另一份示例或修改 [runtime_overrides](../../backend/tests/conftest.py)。
4. **执行定向验证并交接。** 记录实际结果、未覆盖项和差异。P4 交付到此为止，不提前迁移调用方。未经明确授权不提交、不推送、不运行 Live 或真实模型。

#### 离线组件与用例

使用临时目录下的 SQLite 文件、上传目录和向量目录。显式传 `Settings(_env_file=None, ...)`，把 `sqlite_database_path`、`upload_folder_path`、`chromadb_path` 指向临时目录下的绝对路径。固定 `file_storage_backend="local"`、`vector_store_perf="chromadb"`、两个模型后端为 `fastembed`，使用非默认的切分参数，如 64、8、16。使用真实迁移、FTS5 触发器、Jieba、切分器、SQLite 读写和混合检索。

**保留四个真实工厂，替换它们在函数内导入的构造器。** 这样能核对配置传递，且不依赖 Runtime 如何导入工厂。先核对 [app.utils](../../backend/app/utils/__init__.py) 和 [app.rag](../../backend/app/rag/__init__.py) 仍在工厂内部执行这些导入。用 `unittest.mock.patch` 的默认 `create=False`，在打开任何工作区之前建立全部替换。若导入位置已变，先调整替换点，禁止回退到真实模型。复用 [tests.helpers](../../backend/tests/helpers.py)，每个工作区使用自己的模拟对象。

| 替换目标 | 返回对象 |
| --- | --- |
| `app.utils.tokenizer.HuggingFaceTokenizer` | 测试内以字符码实现可逆的 `tokenize` 和 `detokenize` |
| `app.rag.embedding.FastEmbeddingAdapter` | `FakeEmbeddingProvider` |
| `app.rag.rerank.FastRerankAdapter` | `FakeRerankProvider`，装配失败用例改为抛出指定异常 |
| `app.rag.chromadb.ChromaDB` | `FakeVectorDatabase` |

不替换 `open_resources`、索引器或检索器。给 Hugging Face 和 FastEmbed 指定临时目录下两个不同的缓存路径，避免传错时两边都为 `None`。首项用例核对四个构造器各调用一次，模型名、缓存目录、向量目录及实际切分参数与传入配置一致。

| 用例               | 操作与通过条件                                                                                                                                                                                                                                                            |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 自行打开、独立读写 | 用 `open(..., migrate=True)` 跑通下方流程。检查读写使用同一个向量库和嵌入实例。退出后向量库、数据库依次各关闭一次                                                                                                                                                         |
| 借用已打开的资源   | 外层用 `open_resources` 打开临时工作区并创建一个向量集合，内层调用 `from_resources`，确认 `runtime.resources is resources`。借用期间不重复创建、迁移、初始化 FTS 或关闭。再让一次借用装配抛错并在外层作用域内捕获，原向量集合仍在，仍能用新会话查询。外层退出才各关闭一次 |
| 自行打开后装配失败 | 资源已创建后让重排构造器抛出指定异常。确认未进入使用方代码、原异常传播、向量库先关闭、数据库后关闭且各一次。不在 Runtime 另写补偿清理                                                                                                                                       |

观察关闭时，在打开前给 `Database.close` 和模拟向量库的 `close` 加记录，仍调用原实现。仅凭能再开 SQL 会话不能证明资源没被关闭，数据库引擎释放连接池后仍可能重新连接。

#### 独立读写流程

将第一项测试的主体放在同一测试文件的 `async def run_round_trip(root: Path)` 中，由测试传入 `tmp_path`。该函数自行准备配置和模拟组件，不依赖 pytest 夹具。独立脚本也调用它。只使用临时数据，无需创建管理员、聊天会话、上传文件或启动 Job。

1. 通过 `runtime.resources` 取得会话工厂和向量库。在事务外显式创建向量集合。模拟库的写入方法会隐式建集合，因此在索引前检查目标集合已经存在，在索引后检查向量只写到该集合。
2. 用短写事务创建 [Source 和 SourceItem](../../backend/app/db/models.py)。来源填名称、上一步的集合名和本地文件类型，条目填来源 ID、唯一键、标题、文件名、固定测试版本值 `item_hash` 和 `PROCESSING`。仅在独占的新建临时条目上直接设置初始状态。flush 后保存原条目 UID 和版本值，提交后再开始索引。用该条目 ID、集合名和文件名构造 `IndexTarget`，用来源 ID、UID、集合名和仅含该条目的 ID 列表构造 `SearchSourceRef`。无需写 `DocumentContent`。
3. 传入一篇可切成单片的短文，例如正文 `orbitguide deployment`，带章节或页码。完整消费索引进度。用新会话核对 SQL 片段与模拟向量库中的 ID 一致。用相同范围、相同查询做两次 Fast 检索，第一次保持处理中，第二次在调用方提交完成状态后进行。

```python
# 仅在演练脚本中使用 CRUD，Runtime 不依赖上层的状态转换逻辑
from app.core.constants import SourceItemProcessStatus as Status
from app.crud import SourceCRUD

assert target.collection_name in fake_vectors.collections
progress = [p async for p in runtime.indexer.index(target=target, document=document)]
assert [p.stage for p in progress] == [
    IndexStage.SPLITTING, IndexStage.PREPARING, IndexStage.BATCH_WRITTEN
]
options = HybridSearchOptions(mode=SearchMode.FAST, top_k=1)

async def search():
    return await runtime.searcher.search(
        query="orbitguide", sources=[scope], options=options, enable_debug=True
    )

assert (await search()).hits == []
# 用同一条条件更新确认条目身份、内容版本和当前状态
async with sessions() as session, session.begin():
    published = await SourceCRUD(session).try_transition_item(
        source_item_id=target.source_item_id,
        source_item_uid=item_uid,
        item_hash=item_hash,
        allowed=(Status.PROCESSING,),
        status=Status.COMPLETED,
    )
    if not published:
        raise RuntimeError("Index target changed before publication")

result = await search()
assert result.execution_mode == SearchMode.FAST
assert [hit.source_item_id for hit in result.hits] == [target.source_item_id]
assert result.debug is not None
assert result.debug.candidate_counts["raw_fts"] == 1
assert result.debug.candidate_counts["raw_vector"] == 1
```

[条件更新](../../backend/app/crud/source.py)未命中时停止，不能强制覆盖当前状态。该演练不处理多执行者竞争，也不替代 Web 的暂停检查点。核对命中正文、章节或页码。只看最终命中会漏掉向量接错的情况，[混合检索](../../backend/app/rag/search/hybrid.py)在向量查询失败时仍可能通过全文命中。另以空范围调用，确认无命中、执行模式为空且无新增查询嵌入。选择 Fast 是为了固定路径，全程无需结构化生成模型。

#### 验证命令与交接

以下命令在 `backend/` 执行。仅格式化本次新增的两个 Python 文件。现有测试分别覆盖索引替换与暂停、检索与引用、数据库迁移、原服务链路。它们手工组装组件，不能替代新入口的检查。

```powershell
uv run --no-sync ruff format app/rag/runtime.py tests/integration/test_rag_runtime.py
uv run --no-sync ruff check app tests
uv run --no-sync pytest -q -m "not live" tests/integration/test_rag_runtime.py
uv run --no-sync pytest -q -m "not live" tests/unit/test_indexing.py tests/unit/test_search.py tests/integration/test_database.py tests/integration/test_source_pipeline.py
```

[conftest.py](../../backend/tests/conftest.py) 导入 `app.main` 时会创建 FastAPI 应用对象。因此再从两个全新进程验证两种导入顺序，第二个进程实际执行读写。命令从 `backend/` 运行，已核对本地 Python 3.13 可解析 `tests.integration` 下的模块，无需增加 `__init__.py` 或导入 conftest。只检查项目模块的依赖方向。

```powershell
uv run --no-sync python -c "import app.resources; from app.rag.runtime import RAGRuntime"
@'
import asyncio
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from app.rag.runtime import RAGRuntime
from tests.integration.test_rag_runtime import run_round_trip

with TemporaryDirectory() as root:
    asyncio.run(run_round_trip(Path(root)))
assert not ({"app.main", "app.api", "app.services", "benchmarks.rag"} & sys.modules.keys())
'@ | uv run --no-sync python -
```

在仓库根目录复核 `rg -n '\.begin\(\) as session\b' backend/app backend/benchmarks backend/tests`、`git diff --check HEAD` 和 `git status -sb --untracked-files=all`。扫描预期无匹配，未跟踪的新文件单独检查。在 [PROGRESS.md](PROGRESS.md) 记录基线、实施文件、测试与独立进程结果、发布前后命中、两路候选、资源关闭顺序和仍未验证的项目。P4 无 API 契约变化，无需重新生成前端类型。模拟向量和模型结果不代表持久化 Chroma、模型质量或性能验证。

### 查询取消的独立修复

**建议 P5 迁移前单独修复，P4 执行会话不改检索核心。** 在此之前，P4 的独立读写只验收正常完成的检索，不能据此宣称取消查询后可立即安全关闭工作区。

在 `f8ddaf83` 用现有 [HybridSearch](../../backend/app/rag/search/hybrid.py) 和 [open_resources](../../backend/app/resources.py) 做内存演练，阻塞模拟的 `query_collection` 后取消 Fast 检索。观察到向量库关闭、数据库关闭、调用方收到取消、查询线程最后退出。索引清旧对照中，向量删除线程先退出，调用方才收到取消。此次确认的是先后顺序，未用真实 Chroma 验证后果。

修复点在检索层。每个来源对已提交到线程的向量查询复用 `wait_for_storage`，并确保同组所有已启动的查询都收尾后才向上层传播取消。可以用 `asyncio.TaskGroup` 管理各来源任务，再按原来源顺序取结果。保留信号量、单个集合查询失败时的降级和原始取消语义。这样会延长取消等待时间，应单独验证其对 Web 的影响。不要在 Runtime 中追踪所有线程或关闭进程共享的线程池。

独立修复时用事件阻塞模拟查询，分别核对主动取消和并行全文检索报错，包含多来源及等待并发名额的情况。验证在途查询先退出、资源后关闭，原错误或取消仍传出，正常结果顺序和单集合降级不变。新增专项用例另行确认。

### P5 迁移边界

P4 验收后另行确定迁移步骤、对照语料、模型、参数与容差。保留以下边界供下一次规划。

- Web 可在原 [lifespan](../../backend/app/main.py) 内借用资源。接入时由 Web 创建与嵌入模型匹配的分词器，供 [TokenCounter](../../backend/app/utils/token_counter.py) 和切分器共用。届时给 `from_resources` 增加一个可选的分词器输入，未提供时沿用 P4 工厂。不重复加载，不从索引器内部取值。核对依赖注入、管理员与访客范围、引用、暂停恢复、删除等待和 Job 先于资源退出。一个应用内仍共用同一索引服务及其等待回调。
- [Benchmark](../../backend/benchmarks/rag/runner/tadaask.py) 仍负责工作区、文档映射、清单、调用预算和计分。迁移前明确如何处理现有上传、解析和发布流程，核对完整计数、断点续跑、候选顺序和评分。工作区与结果目录隔离。目前 `_materialize_index` 在同一数据库事务内调用[来源创建](../../backend/app/services/sources/source.py)和[文件上传](../../backend/app/services/sources/file_upload.py)，期间会创建向量集合并保存文件。P5 需复核这段事务边界，P4 独立读写演练直接在事务外创建集合。
- 改动核心索引或评测装配时补跑 `uv run --no-sync pytest -q -m "not live" tests/unit/test_ingestion.py benchmarks/tests` 与 `uv run --no-sync python -m benchmarks.rag validate`。Smoke 只检查数据包。

## 验证与交付

**本节保留 P3.6 的历史命令。P4 只执行上方[验证命令与交接](#验证命令与交接)。** P3.6 的完整步骤可在根目录用 `git show f8ddaf83:docs/development/PLAN.md` 查看。

在 `backend/` 使用隔离配置、临时数据和模拟组件。首版 A 用第一、二组，B 用第一组，C 用第三组。收尾跑第三组并加 `tests/unit/test_rag_jobs.py`。修改索引器的向量操作时补跑 [P5 迁移边界](#p5-迁移边界)中的索引和评测检查。

```powershell
uv run --no-sync pytest -q -m "not live" tests/unit/test_rag_jobs.py tests/integration/test_api.py
uv run --no-sync pytest -q -m "not live" tests/unit/test_indexing.py tests/unit/test_search.py tests/integration/test_database.py tests/integration/test_source_pipeline.py
uv run --no-sync pytest -q -m "not live" tests/unit/test_source_services.py tests/unit/test_indexing.py tests/unit/test_search.py tests/integration/test_database.py tests/integration/test_source_pipeline.py tests/integration/test_api.py
```

实施前后分别导出排序后的 `app.openapi()` 比较，基线按当前提交保存并复用，避免覆盖历史证据。Python 只格式化本次改动文件，再执行 `uv run --no-sync ruff check app tests`。契约有变时，按仓库约定对更新后的本地 API（端口 8000）在 `frontend/` 运行 `pnpm update-api`，审查[生成类型](../../frontend/src/shared/api/generated/schema.ts)的差异。前端验证如下。

```powershell
pnpm test:run tests/unit/console/source-store.test.ts tests/unit/console/source-services.test.ts tests/integration/console/source-flow.test.ts tests/unit/shared/sse.test.ts
pnpm typecheck
```

在根目录执行 `git diff --check HEAD`、`git status -sb --untracked-files=all`。每项实施完成后在 [PROGRESS.md](PROGRESS.md) 记录实际基线、行为变化、命令与结果、未验证项和下一步。未经明确授权不提交、不推送，不运行 Live 测试、真实模型或付费服务。

## 保留的后续事项

- 进程强杀可能留下 PROCESSING、PAUSE_REQUESTED。快照哈希无法区分同一内容的不同执行者。租约、崩溃接管、多进程调度、整源跨存储恢复另行设计。
- `DocumentContent` 的 `uselist=False` 没有对应唯一约束。继续对重复正文报错并回滚，增加唯一约束前先查重并决定冲突处理方式。
- 暂留 `SearchHit` 的引用元数据。若改为 Chat 按 Top K 补查，先评估权限、版本一致性和成本。调试信息对外开放前需独立响应模型、权限与脱敏设计。
