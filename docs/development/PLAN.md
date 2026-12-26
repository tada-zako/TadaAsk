# TadaAsk 后端架构升级计划

**下一执行会话按 [P5 迁移边界](#p5-迁移边界)接入 Web 与评测。** P1 至 P4 及查询取消修复已合入 `main@56f488b2`。P5 方案和三项新增离线测试已确认，代码尚未迁移。先读 [AGENTS.md](../../AGENTS.md)、本地约定和 [PROGRESS.md 的交接](PROGRESS.md#下一会话从这里开始)。

| 阶段 | 已交付的能力 | 合并记录 |
| --- | --- | --- |
| P1 配置与资源 | [open_resources](../../backend/app/resources.py) 统一管理数据库、文件和向量存储 | `2e1f5dff` |
| P2 混合检索 | [HybridSearch](../../backend/app/rag/search/hybrid.py) 供 Chat 与评测共用 | `d28beb24` |
| P3 索引构建 | [DocumentIndexer](../../backend/app/rag/indexing/indexer.py) 接收解析文档和目标，输出阶段与批次进度 | `ff08291c` |
| P3.5 业务事务 | [正文准备](../../backend/app/services/indexing/content.py)、[领取与状态转换](../../backend/app/services/indexing/lifecycle.py)、[索引编排](../../backend/app/services/indexing/source_item_indexing.py) 分离 | `ff08291c` |
| P3.6 缺陷修复 | [任务管理器](../../backend/app/services/jobs/rag_job_manager.py)按条目分配任务，独立关闭慢订阅。手动删除与网页清理共用[删除服务](../../backend/app/services/sources/deletion.py) | `d960de72`、`f8ddaf83` |
| P4 与查询取消修复 | [RAGRuntime](../../backend/app/rag/runtime.py) 已通过独立读写和资源归属验收。[混合检索](../../backend/app/rag/search/hybrid.py)在取消或全文召回失败时等待在途向量查询退出 | `56f488b2`（PR #24） |

## 关键决策及理由

目标是在独立 Python 进程打开指定工作区，索引已解析文档、按指定范围检索并释放资源。Web、Benchmark 和未来工具共用核心算法。保留模块化单体、SQLite、Chroma 和现有 ORM。暂不引入 Agent、MCP、插件系统、微服务或独立发行包。

依赖方向保持为入口组装资源，上层服务调用 `app/rag/`。核心算法可依赖显式传入的存储和模型，不反向导入 API、聊天、任务管理或评测。查询扩展影响召回，放在 RAG。多轮改写依赖会话，留在 Chat。

- **资源归入口管理。** 每个工作区显式传入配置和依赖。借用方不关闭外部资源。Web 停止时先等待后台 Job 退出，再关闭向量库和数据库。
- **RAG 负责索引与检索。** [检索模型](../../backend/app/rag/search/models.py)区分授权范围、执行参数与结果。上层[筛选来源](../../backend/app/crud/rag_search.py)，保留管理员与访客的权限差异。空范围短路，[SQLiteSearchReader](../../backend/app/rag/storage/sqlite_search.py) 按范围映射候选，回读详情时复核 `COMPLETED`。保留 RRF 排名、权重、实际执行模式与按次隔离的调试信息。
- **业务层控制发布。** 本地上传仅存原件，首次索引按需解析，网页抓取直接保存正文。缺失和空正文含义不同。重建时先按旧映射清向量再清片段，空文档也清旧。写入先提交 SQL 映射再写向量，失败可按映射清理。恢复复用正文并重建索引。业务层负责暂停检查点、进度、终态提交与 SSE，Chat 负责会话改写和引用快照。
- **评测按文档验收。** 评测负责准备语料与清单，业务索引服务负责解析和发布。`SYNC_COMPLETE` 仅表示流程结束，完成数须等于预期且失败、暂停、跳过都为零才写 `index.json`。保留清单复用、文档映射、模型预算、断点续跑和计分口径。

## 异步会话与事务规范

**自行创建写会话时，外层管理会话，内层管理事务。** 适用于 API、Service、RAG 存储和评测。沿用 [get_db](../../backend/app/api/deps.py) 和 [SQLiteIndexStore](../../backend/app/rag/storage/sqlite_index.py) 的写法，等价的两层嵌套也可以。

```python
async with self.session_factory() as session, session.begin():
    ...  # 短事务内执行数据库写入
```

- 避免 `async with self.session_factory.begin() as session`，包括 `factory.begin()` 等别名。[锁定版本](../../backend/uv.lock) SQLAlchemy 2.0.49 的 [`_AsyncSessionContextManager.__aexit__`](https://github.com/sqlalchemy/sqlalchemy/blob/rel_2_0_49/lib/sqlalchemy/ext/asyncio/session.py#L1784-L1804) 依次等待事务和会话退出。若前者在提交或回滚时抛错，后者会被跳过。分开管理可确保外层仍执行退出。不能据此断言每次都泄漏连接。
- 只读用 `async with factory() as session`。借用调用方的会话时保留原事务归属。已有 `session.begin()` 和 `engine.begin()` 不在禁用范围内。等待 worker、解析、嵌入和外部存储操作均放在业务事务外。
- 后端交付前在仓库根目录运行 `rg -n '\.begin\(\) as session\b' backend/app backend/benchmarks backend/tests`，逐项检查是否为会话工厂。改动会话边界时，用隔离数据库验证正常、事务体出错和提交失败三条路径，检查会话退出、连接归还、异常传播与下一阶段副作用。P3.5 的历史验证见[评审收尾结果](PROGRESS.md#p35-评审收尾结果)。

## 已交付的 Runtime 契约

从 `app.rag.runtime` 导入 [RAGRuntime](../../backend/app/rag/runtime.py)。保留子模块入口，避免 `app.resources` 与 `app.rag` 包初始化时循环导入。P4 基线的公开字段为 `resources`、`indexer`、`searcher`。启动时同步加载模型和分词器，读写共享同一工作区、嵌入实例和全文分词配置。

- `async with RAGRuntime.open(settings=..., migrate=...) as runtime` 自行打开可写工作区。迁移开关只控制 Alembic，两种取值都会初始化 FTS。正常退出或装配失败时由 [open_resources](../../backend/app/resources.py) 先关闭向量库，再关闭数据库。
- `RAGRuntime.from_resources(settings=..., resources=...)` 同步借用已初始化的资源，外层负责关闭。Runtime 不接管调用方创建的任务。
- 首次建源时由调用方创建集合，后续使用原集合。索引目标须已提交、由调用方独占且暂不可检索。条目和集合来自同一工作区的同一来源。正常消费完索引进度后才可按身份、版本和状态发布。提前退出应关闭异步生成器，取消或异常时不发布。
- 取消检索后仍须等待任务退出再释放资源。并行查询取消排队任务，用 [wait_for_storage](../../backend/app/utils/async_tasks.py) 等待已启动的向量操作，按来源顺序收集结果。等待耗时取决于底层存储。

[独立验收](PROGRESS.md#p4-独立运行与验收)和[查询取消修复](PROGRESS.md#查询取消的独立修复)已有交付记录。原实施步骤可用 `git show 56f488b2:docs/development/PLAN.md` 查阅。

## P5 迁移边界

**目标是让 Web 和 Benchmark 共用 P4 的装配入口。** 两端仍分别管理配置和工作区。保留业务索引服务，它已经负责原件解析、正文复用、条目领取、条件发布和逐篇完成计数。让评测直接消费底层索引进度会把这些判断再实现一遍，尤其容易把末批写入当作发布成功。

按下表顺序实施。路径相对 `backend/`。先保留旧入口的离线对照结果，再分步修改和验证。用户已授权新增[三项离线集成测试](#三项离线集成测试)，其余专项检查用临时演练。无需为每步另开分支或提交。

| 顺序 | 修改范围 | 本步完成条件 |
| --- | --- | --- |
| [准备基线](#准备基线) | 只读核对，临时目录留证 | 旧 Web 的 OpenAPI、旧评测的新建索引和检索结果可供比较 |
| [P5.1 Web](#p51-web) | Runtime 借用入口、Web 初始化、依赖注入及测试 | 一套分词器与读写组件，原权限、业务服务和退出顺序不变 |
| [P5.2 评测](#p52-评测) | 评测适配器的工作区及组件装配、测试 | 用原建库流程隔离验证新装配，检索结果与基线一致 |
| [P5.3 评测建库](#p53-评测建库) | 评测建库、Web 与评测共享的原件保存函数 | 外部存储操作移出评测写事务，失败后阻止继续在残缺工作区建库 |
| [P5.4 复用校验](#p54-复用校验) | 评测清单、检查点、运行器和使用说明 | 校验建库输入，拒绝旧清单和跨索引续跑，保持计分方式不变 |

不改表、迁移、向量格式、分块策略、检索算法与阈值、模型选择、HTTP/SSE、前端、评测配置与评分。保留 [P4 独立用法](#已交付的-runtime-契约)和查询取消修复。无需新增生产依赖、通用容器、第二套关闭逻辑或跨存储恢复机制。

### 准备基线

1. 根目录运行 `git status -sb --untracked-files=all`、`git log -8 --oneline --decorate`。本计划核对的是 `56f488b2`。若 HEAD 已变化，先核对两个入口及相关工作区差异，保留已有改动。已有部分迁移时按完成条件补缺，不能把已迁移的输出当成旧版证据。
2. 改代码前，在 `backend/` 用独立进程导出排序后的 OpenAPI。下方目录仅作示例，使用本次新建的隔离目录，记录位置，不覆盖已有结果。P5.1 后及最终复核时在新进程比较。导入应用不进入 lifespan。
3. 在旧版按[离线对照](#离线对照)实际运行评测，保留临时脚本、参数、新建索引的逻辑内容和逐题结果。另存一份旧版清单与检查点，用于 P5.4 验证拒绝旧格式。各版独立建库，不跨版本搬运模拟向量。

```powershell
$evidence = Join-Path ([System.IO.Path]::GetTempPath()) ("tadaask-p5-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $evidence
uv run --no-sync python -c "import json,sys,pathlib; from app.main import app; pathlib.Path(sys.argv[1]).write_text(json.dumps(app.openapi(),sort_keys=True),encoding='utf-8')" "$evidence/openapi.json"
# 迁移后执行
uv run --no-sync python -c "import json,sys,pathlib; from app.main import app; assert json.dumps(app.openapi(),sort_keys=True)==pathlib.Path(sys.argv[1]).read_text(encoding='utf-8')" "$evidence/openapi.json"
```

### P5.1 Web

[Web 生命周期](../../backend/app/main.py) 已用 `AsyncExitStack` 管理日志和 `open_resources`，继续传入 `database_auto_migrate`。保留管理员同步、模型目录同步、限流、解析器、爬虫、密钥和 Chat 初始化顺序。在 `_initialize_services` 原有 RAG 初始化位置借用工作区，每次应用启动只组装一次。

**分词器由 Runtime 创建并共享。** [RAGRuntime.from_resources](../../backend/app/rag/runtime.py) 已按同一个 Settings 创建嵌入分词器和嵌入模型。[EmbeddingTokenizer](../../backend/app/utils/tokenizer.py) 协议只有分词、还原两个方法，无法可靠核验外部传入的分词器是否与模型匹配。保留现有工厂调用，在冻结的 Runtime 上增加 `embedding_tokenizer: EmbeddingTokenizer` 字段，类型从 `app.utils` 导入，`return cls(..., embedding_tokenizer=tokenizer)`。切分器仍用这个实例。两个工厂入口签名不变，仓库内没有直接调用数据类构造器的地方。Web 移除分词器工厂导入和调用，只负责构造 [TokenCounter](../../backend/app/utils/token_counter.py)。无需从切分器反查或给 Runtime 增加 Chat 依赖。

```python
# app/main.py，省略与本次迁移无关的挂载
rag = RAGRuntime.from_resources(settings=app_settings, resources=resources)
token_counter = TokenCounter(tokenizer=rag.embedding_tokenizer)
app.state.token_counter = token_counter
app.state.hybrid_search_service = rag.searcher
app.state.rag_retrieval_service = RAGRetrievalService(
    hybrid_search_service=rag.searcher, token_counter=token_counter
)
indexing_service = SourceItemIndexingService(
    lifecycle=SourceItemLifecycle(session_factory=session_factory),
    contents=DocumentContentService(
        session_factory=session_factory, file_storage=file_storage,
        file_parser_factory=file_parser_factory,
    ),
    indexer=rag.indexer,
)
app.state.source_item_indexing_service = indexing_service
```

- 保留 `resources`、`session_factory`、`vector_db`、`file_storage` 等已有业务挂载。ContextBuilder、CompactionService 和检索服务继续用同一个计数器。保留 `hybrid_search_service` 及其原依赖接口，直接引用 `rag.searcher`。无需加 `app.state.rag_runtime` 或逐请求构造 Runtime。
- [删除服务](../../backend/app/services/sources/deletion.py)继续绑定上面同一个 `indexing_service.wait_for_item`，手动删除和 [Web 抓取](../../backend/app/services/sources/web_crawl.py)共用该删除实例。否则删除可能等不到真正写入的 worker。同一应用各 Job 共享原有 5 个索引名额。正常停机由 [Job 管理器](../../backend/app/services/jobs/rag_job_manager.py)先取消并等待后台任务，随后关闭向量库、数据库，最后完成日志。装配失败沿用外层清理。
- **只清理五组无消费者的内部依赖。** 先全仓复查下表的 getter、别名及状态键。基线的业务路由只经上层服务使用这些组件。删除 `main.py` 中五个挂载、[deps.py](../../backend/app/api/deps.py) 中对应定义和多余导入，移除 [runtime_overrides](../../backend/tests/conftest.py) 中对应五个返回键。保留夹具手动组装、Fake 切分与计数、禁用扩展缓存及 [来源流水线](../../backend/tests/integration/test_source_pipeline.py)读取的 `hybrid_search_service`。删除前后全仓搜索表中名称、`runtime_overrides` 的下标与 `.get()`、`app.state` 属性和字符串访问。若出现消费者，优先改用已注入的上层服务。确需兼容时仅保留该组，引用同一 Runtime 或夹具中已有的实例，绝不重新构造组件。保留测试断言，记录未清理项及原因。

| 状态键 | getter | 依赖别名 |
| --- | --- | --- |
| `text_splitter` | `get_text_splitter` | `TextSplitterDeps` |
| `fts_search_provider` | `get_fts_provider` | `FTSProviderDeps` |
| `embedding` | `get_embedding_provider` | `EmbeddingProviderDeps` |
| `query_expander` | `get_query_expander` | `QueryExpanderDeps` |
| `rerank` | `get_rerank_provider` | `RerankProviderDeps` |

**Web 验收分工。** 持久测试只新增[第一项正式启动与退出](#三项离线集成测试)，覆盖共享实例和关闭顺序。暂停恢复由现有单测覆盖。下列权限、引用和删除等待只用临时 SQLite 与模拟组件演练。现有 [Chat 集成测试](../../backend/tests/integration/test_chat_pipeline.py) 的管理员请求未指定来源，访客用例覆盖了 RAG 依赖，不能单独证明权限和引用正确。

- 在同一项目准备公开、私有来源和未完成条目，另建一个项目外来源。分别通过[管理员](../../backend/app/api/admin/endpoints/chat_stream.py)与[访客](../../backend/app/api/visitor/endpoints/chat.py)的真实范围解析及注入的检索服务做 Fast 检索。项目管理员可见项目内公私来源及显式追加的有效来源，按来源去重。全局管理员只用显式来源。访客只见项目内公开来源。均只取已完成条目。保留管理员无来源时普通聊天、无效显式 UID 返回 400、访客启用 RAG 却无可用来源时返回 400 的区别。
- 用可命中的文本，核对[引用快照](../../backend/app/services/search/retrieval.py)的顺序、条目、片段、摘录与上下文标号一致。多轮改写和模型能力降级仍在上层。暂停恢复跑已有单测，删除等待用同一应用的模拟向量写入阻塞一条索引，确认提交 DELETING 后删除等待，放行后才清理且条目不重新发布。用事件同步，退出前放行并等待任务。

### P5.2 评测

修改 [TadaAskRuntime](../../backend/benchmarks/rag/runner/tadaask.py)。它继续作为 [RecallRunner](../../backend/benchmarks/rag/runner/recall.py) 的适配器。保留现有 `open(config)`、`prepare_corpus`、`retrieve` 和 `model_call_attempts` 的外部契约。P5.4 再为适配器内部构造补充指纹所需的有效参数。延续方法内导入与 `TYPE_CHECKING`，使数据包校验无需提前装配应用。

```python
# TadaAskRuntime.open 内保留工作区重建限制、Settings 构造和 run_dir 创建
from app.rag.runtime import RAGRuntime

async with RAGRuntime.open(settings=settings, migrate=True) as rag:
    yield cls._build(config, rag)

# _build(cls, config, rag) 内
resources = rag.resources
sessions = resources.database.session_factory
indexing_service = SourceItemIndexingService(
    lifecycle=SourceItemLifecycle(session_factory=sessions),
    contents=DocumentContentService(
        session_factory=sessions, file_storage=resources.file_storage,
        file_parser_factory=create_default_file_parser_factory(),
    ),
    indexer=rag.indexer,
)
# 保留原模型预算和 completer 分支
return cls(
    workspace_dir=config.workspace_dir, mode=config.mode, search=config.search,
    session_factory=sessions, vector_db=resources.vector_db,
    file_storage=resources.file_storage, indexing_service=indexing_service,
    search_service=rag.searcher, completer=completer, model_calls=model_calls,
)
```

- 删除本地重复的分词、切分、FTS、嵌入、重排、查询扩展和读写装配。不要再嵌套 `open_resources`。装配失败和使用结束均由 Runtime 的上下文释放资源。工作区路径仍为 `database/sqlite.db`、`storage`、`vector`，按原 [AppConfig](../../backend/benchmarks/rag/runner/schemas.py) 传切分参数。评测省略重叠量时 AppConfig 默认 150。Web 和评测显式传 `0` 都会经 [Settings.compute_chunk_defaults](../../backend/app/core/config.py) 换算为 `int(chunk_size_tokens * 0.15)`。例如块长 128 时得到 19。装配和指纹都用换算后的值。
- Fast 仍不创建生成模型与预算控制器。Adaptive、Full 仍按次传入 `_ControlledCompleter`，保留缓存命中不计次、预算耗尽的异常转换以及按请求模式计分。每个 Runtime 独享查询扩展缓存。保留 `retrieve` 的六个检索参数及按条目 UID 转换文档 ID 的逻辑。
- 本步不改 `_materialize_index` 及清单格式。先跑新测试第二、三项和离线对照，验证新建、同版复用和评分，再进入 P5.3。P5.4 会有意收紧旧数据复用条件。

### P5.3 评测建库

基线的 `_materialize_index` 在写事务中调用 [SourceService.create_source](../../backend/app/services/sources/source.py) 和 [SourceItemUploadService.upload_file](../../backend/app/services/sources/file_upload.py)，创建集合、读文件、保存全部原件时占用业务会话。只把循环拆成逐篇事务仍会把外部 I/O 留在事务内。本步把工作区准备和数据库写入分开，保留原有的一次性来源与条目提交。

**共享单个原件的保存逻辑。** 新建 `app/services/source_file.py`，与 [document_codec.py](../../backend/app/services/document_codec.py) 同层。只提供 `async def store_source_file(*, file_storage: FileStorage, filename: str, content: bytes) -> SourceItemInternal`。两个调用方直接导入它。[sources 包初始化](../../backend/app/services/sources/__init__.py) 会加载 Web 上传模块，把函数放在该包下面仍会引入上传依赖。这个函数组装业务条目，放在业务层即可，不改存储协议。

| 调用位置 | 职责 |
| --- | --- |
| [Web 上传](../../backend/app/services/sources/file_upload.py) | 读取 `UploadFile`，用 `file.filename or "uploaded_file"` 处理缺名，保留字节统计、批量写库、响应及原有取消与会话归属 |
| 评测 | 按数据包相对路径读取，文件名沿用文档 ID 加原路径的小写后缀，保留解析器选择。由评测调用方用 `wait_for_storage` 等待建集合及保存操作退出后传播取消 |
| 共享函数 | 只接收确定的文件名和字节。用 `calculate_file_hash` 计算一次内容版本，按 `Path(filename).suffix.lower()` 生成 `{hash[:2]}/{hash}_{uuid4.hex}{ext}`，保存成功后返回 PENDING 条目。标题与文件名相同，`item_key == storage_key`，`item_hash` 复用该内容版本。同名同内容仍独立存储 |

共享函数不导入 FastAPI、不碰会话、不吞异常、不自行删除文件。评测继续消费业务索引服务的同步事件。本次只调整评测事务，Web 的上传、建源与整源删除事务另行评估。

**无正式清单时先查是否有未完成的构建。** 评测独占工作区。沿用固定的本地文件来源，用 [SourceInternal](../../backend/app/db/schemas.py) 生成集合名。保留同名源检查，结束只读会话后，在创建向量集合之前独占创建空的 `index.json.tmp`。它既是构建中的标记，也是最终发布使用的临时文件。即使 SQL 还没有写入，下一次也能识别失败残留。

```python
source_data = SourceInternal(
    source_name="TadaAsk RAG benchmark", source_type=SourceType.LOCAL_FILE
)
if len({doc.id for doc in documents}) != len(documents):
    raise ValueError("Duplicate benchmark document id")
async with self._session_factory() as session:
    if await SourceCRUD(session).get_source_by_name(source_data.source_name):
        raise RuntimeError("Incomplete benchmark index. Rebuild the workspace before retrying")

# 旧工作区可能只有原件，没有 SQL 行或构建标记
storage_dir = self._workspace_dir / "storage"
if storage_dir.is_dir() and any(storage_dir.iterdir()):
    raise RuntimeError("Unfinished benchmark storage. Rebuild the workspace before retrying")

# 临时文件已存在时提示工作区未完成，绝不覆盖或继续
pending = self._workspace_dir / "index.json.tmp"
try:
    pending.touch(exist_ok=False)
except FileExistsError as exc:
    raise RuntimeError("Incomplete benchmark index. Rebuild the workspace before retrying") from exc

# 在业务事务外完成集合创建和原件保存
await wait_for_storage(asyncio.to_thread(
    self._vector_db.create_collection, collection_name=source_data.collection_name
))
items = []
for doc in documents:
    path = bundle_dir / doc.relative_path
    filename = f"{doc.id}{path.suffix.lower()}"
    content = await asyncio.to_thread(path.read_bytes)
    items.append(await wait_for_storage(store_source_file(
        file_storage=self._file_storage, filename=filename, content=content
    )))

# 只在这里写入来源和条目，按输入顺序建立映射
async with self._session_factory() as session, session.begin():
    crud = SourceCRUD(session)
    source = await crud.create_source(source_data=source_data)
    rows = await crud.add_source_items(source=source, items_data=items)
    source_ref = dict(id=source.id, uid=source.uid, collection_name=source.collection_name)
    item_by_document = {
        doc.id: dict(id=row.id, uid=row.uid)
        for doc, row in zip(documents, rows, strict=True)
    }

# 提交成功后沿用原 ingest_source_items 迭代、终态计数校验及清单结构
```

- 保留数据包的文件顺序和合成文件名，逐篇读写，只累积条目元数据。重复文档 ID 会覆盖清单键，在产生外部副作用前拒绝。[add_source_items](../../backend/app/crud/source.py) 当前按输入顺序构造列表并 flush 后原序返回，可直接取 ID、UID，无需逐条回查。`wait_for_storage` 保护已启动的工作区写入，取消时等写入退出再向上传播。
- **发布条件不变。** 提交后才调用[索引服务](../../backend/app/services/indexing/source_item_indexing.py)，仍由[正文服务](../../backend/app/services/indexing/content.py)读取原件、按后缀解析和保存正文，由[生命周期服务](../../backend/app/services/indexing/lifecycle.py)条件发布。完整消费事件。最终缺 `SYNC_COMPLETE` 或计数、`completed != len(documents)`，或 `failed/paused/skipped` 任一非零，保留原异常与重建提示。不能用片段数、向量数或最后一次进度替代文档完成数。
- **清单发布。** 通过计数校验后才把完整 JSON 写入先前创建的临时文件，保留序列化选项和换行。关闭文件后用 `pending.replace(index_path)` 在同目录发布 `index.json`。不在 finally 删除标记。P5.3 保留原 `source` 和 `documents` 映射，最终格式及校验见 P5.4。
- **失败时停止后续阶段。** 原件或集合准备失败不写业务行。事务体或提交失败不启动索引。索引失败、取消或清单写入失败不发布成功清单。保留原错误或取消。外部存储和 SQLite 无联合回滚，可能留下原件、集合或部分已提交结果，尤其提交报错时不能假定写入已回滚。对失败工作区提示换新目录或显式重建，不自动删除资源或补写成功状态。保留现有 `rebuild_workspace` 的路径保护和显式开关。

**事务验收用临时演练。** 在独占的临时 SQLite 通过连接借还记录核对建集合、保存文件时没有借出的业务连接。分别验证正常提交、事务内 flush 后抛错和实际提交失败（可用延迟外键冲突）。检查会话退出、连接归还、新会话可见行、异常传播和索引是否启动。另模拟原件保存失败及阻塞建集合后取消，确认未发布清单，线程退出后才关闭向量库。用同一目录再次尝试，验证只有临时标记、已有原件但无 SQL 行两种情形都停止，集合与原件写入次数不增加。无需为这些演练新增持久测试。

**历史残留。** 该标记覆盖新流程从建集合到发布前的失败。旧流程没有标记，发现无清单但已有同名来源或原件目录内有存储对象时同样停止。旧版仅剩孤立集合时，当前向量接口无法枚举它们，不能用向量目录非空来推断失败，Chroma 初始化本身就会写文件。对这类已知失败的旧目录要求换目录或显式重建，不扩展向量接口做扫描或回收。

### P5.4 复用校验

只处理两个会混入旧数据的问题。其一是同一工作区换了语料或建库配置，其二是同一结果目录的检查点来自另一次建库。基线 [prepare_corpus](../../backend/benchmarks/rag/runner/tadaask.py) 只要找到清单就加载。[RecallRunner.run](../../backend/benchmarks/rag/runner/recall.py) 只按模式和题目 ID 选用检查点，全部命中时会跳过语料准备。只在建库分支校验会漏掉这两条路径。

#### 索引指纹

在评测适配器实现，保持 Runtime 通用。`open` 构造 Settings 后，将下面的有效参数传给 `_build` 和适配器实例，作为内部构造参数。只保留这几个值，无需保存 Settings 或再次读取环境。指纹只在建库或尝试复用时计算一次。

```python
# 使用与 RAGRuntime.open 相同的已解析 Settings
index_options = {
    "version": 1,
    "embedding_backend": settings.embedding_backend,
    "embedding_model_name": settings.embedding_model_name,
    "chunk_size_tokens": settings.chunk_size_tokens,
    "chunk_overlap_tokens": settings.chunk_overlap_tokens,
    "chunk_window_tokens": settings.chunk_window_tokens,
    "splitter_strategy": "ast",
}

# documents 按输入顺序，hashes 与其一一对应
fingerprint = stable_hash({
    "options": index_options,
    "documents": [
        [doc.id, Path(doc.relative_path).suffix.lower(), digest]
        for doc, digest in zip(documents, hashes, strict=True)
    ],
})
```

- 使用已有 [stable_hash](../../backend/app/utils/cache_keys.py)。文档顺序影响条目分配和同分排名，后缀影响解析。仅移动目录且输入顺序、ID、后缀与内容不变时仍可复用。检索模式、召回参数、重排、扩展模型、缓存目录、题目和预算不参与建库。版本号只在影响已有索引兼容性的解析、分块、全文分词或向量规则变化时手动递增，不对代码或模型文件做哈希。
- **新建**用 P5.3 的 `[item.item_hash for item in items]`，复用已保存字节的哈希，不预扫一遍语料。校验完成计数后，发布清单时在原 `source`、`documents` 旁加顶层字符串 `fingerprint`。条目映射、文件名与计分不变。
- **复用**从当前数据包按序逐篇读取原始字节，用 [calculate_file_hash](../../backend/app/utils/calcu_file_hash.py) 计算一次每篇摘要，可在线程中逐文件完成读取与计算，不把整个包读入内存。比较同一公式的结果。每次准备或续跑只做一遍，逐题检索不重算。允许多一次顺序读盘来发现同名文件的内容变化，不能只依赖清单文件、时间戳或数据库里的旧哈希。
- 清单缺指纹、格式损坏、文档 ID 集合与输入不符或指纹不同，停止并明确说明原因，提示换工作区或确认后启用 `rebuild_workspace=true`。读不到输入文件时报出文档 ID 和原错误。不按当前输入给旧索引补签，不隐式重建。复用前以清单中的来源 UID 做一次短会话查询，核对来源存在且数字 ID 和集合名相符，防止只拷贝清单或 SQLite 被重新初始化后返回空结果。校验通过再设置来源范围和文档映射。开始新一次准备前清空上一次的范围和映射，避免调用方捕获异常后还能沿用旧范围。该校验不检查 Chroma 内部完整性或同名远端模型权重变化。

#### 断点续跑

用已有的 `source.uid` 标识一次具体建库。每次新建来源都会获得新的 UID，能区分相同语料重建前后可能变化的片段 ID。无须再对结果目录做一套哈希。

1. 在 [RetrievalRecord](../../backend/benchmarks/rag/runner/schemas.py) 增加 `index_uid: str | None = None`，仅为读取旧 JSONL 允许缺失。新写入的每条记录都从实际准备好的 `SearchSourceRef.uid` 取值，由适配器的只读属性 `index_uid` 提供。保持原检查点加载、追加、筛选和评分。旧记录只有在被选为本次续跑结果时才要求匹配。
2. 从 `prepare_corpus` 抽出只读的 `reuse_corpus`，负责读取正式清单、验证上述指纹并绑定范围，无清单时明确报错，绝不建库。普通准备发现清单时也走此方法。新建与复用共用映射赋值。对已有记录的续跑只调用一次只读路径，包括全部题目都完成的情况。

```python
# RecallRunner.run 按原逻辑选完当前模式、当前题目各自的最新记录后
if completed:
    await self.runtime.reuse_corpus(bundle_dir=self.config.bundle_dir, documents=self.documents)
    if any(record.index_uid != self.runtime.index_uid for record in completed.values()):
        raise ValueError("Checkpoints belong to another index. Use a new run_dir or resume=false")
elif pending_cases:
    await self.runtime.prepare_corpus(bundle_dir=self.config.bundle_dir, documents=self.documents)
# 再执行 pending_cases，写 RetrievalRecord 时带上 index_uid
```

3. `resume=true` 校验失败时不执行新问题、不追加检查点、不覆盖汇总。若 `rebuild_workspace=true` 且 `resume=true` 并有非空 `recall.jsonl`，在 `TadaAskRuntime.open` 的删除工作区逻辑前拒绝这组冲突选项，提示新结果目录或明确关闭续跑。沿用原有重建目录限制。`resume=false` 的 CLI 仍会清除该结果目录的旧记录与日志，优先建议使用新目录。保持工作区、数据包、结果目录相互独立。
4. 同步调整[已有运行器测试](../../backend/benchmarks/tests/test_rag_recall_runner.py)的 FakeRuntime，提供固定索引 UID 和只读复用方法。保留已完成时不建库、不查询、缩小再恢复题集仍能复用等原断言。更新 [README](../../backend/benchmarks/rag/README.md) 与 [示例配置](../../backend/benchmarks/rag/recall.example.toml) 注释，交代旧清单需一次重建、旧检查点需新结果目录、两开关区别、显式 0 的换算和预算范围。不要改本地实际配置。

**边界。** 这里绑定的是建库输入与索引身份。更换题目、标准答案、检索参数或查询扩展模型仍按原约定使用新的 `run_dir`，这些变化不会自动使同一索引失效。P5 不做完整实验版本管理。

**临时验收。** 用副本依次更换同名文件内容、文档顺序、切分参数和嵌入模型名，均应拒绝复用。显式 0 与等效重叠值、仅切换检索模式应复用。验证旧清单、清单对应的 SQL 来源缺失、旧检查点、仅部分或全部命中检查点时语料已变、同输入重建后旧 UID、重建与续跑选项冲突。确认没有误删、额外嵌入、检索或旧成绩混入。重复验证成功续跑只处理待答题目。

### 三项离线集成测试

用户已确认以下三项，集中放在 `tests/integration/test_rag_entrypoints.py`，标记 `integration`。将 [P4 测试](../../backend/tests/integration/test_rag_runtime.py)中的 `CharacterTokenizer` 和 `OfflineWorkspace` 移至 [tests/helpers.py](../../backend/tests/helpers.py) 共用，保留 P4 断言和独立进程入口。共享辅助代码不要导入 Web 或评测。`runtime_overrides` 跳过真实启动，评测已有的 `FakeRuntime` 跳过适配器，两者继续用于原测试。

每项使用独立 `tmp_path`。在进入真实生命周期前用 `OfflineWorkspace.offline()` 替换 Hugging Face 分词器、FastEmbed 嵌入与重排、Chroma 构造器，保留工厂、真实 SQLite 迁移、FTS、Jieba、解析器和切分器。构造器替换点若变化先修正，禁止回退到真实下载。保留 Runtime 与业务索引服务的真实返回值。前两项可用 `patch.object(RAGRuntime, "from_resources", wraps=RAGRuntime.from_resources)` 记录调用，确认每个入口只装配一次，避免原先手工装配也通过测试。

1. **Web 正式启动与退出。** 使用 `create_app(app_settings=...)` 和 `async with app.router.lifespan_context(app)`。传入临时路径、`_env_file=None`、迁移开启、临时生成的 Fernet 密钥与 JWT 密钥、空旧密钥配置、关闭文件日志。替换 `app.main.sync_model_catalog` 避免联网，管理员仅用隔离配置。核对四个构造器各一次，分词器与嵌入工厂使用相同模型名并各取正确缓存路径，Runtime、切分器与 TokenCounter 共用同一分词器，读写共用嵌入、向量库和本工作区会话工厂，检索服务引用该检索器。检查删除回调绑定的实例及抓取持有的删除服务。启动一个可控 Job，等其进入等待后退出 lifespan，在 runner 的 finally 记录退出。断言 Job 已退出才依次关闭向量库和数据库，各一次。
2. **评测建库、检索和复用。** 通过真实 `TadaAskRuntime.open`、`prepare_corpus`、`retrieve` 走 Fast。用两个短 Markdown 文件，其中一个含唯一英文词 `orbitguide`，用该词检索。核对清单两条映射与数据库相符、状态均完成、原件与正文存在、SQL 和实际集合向量 ID 一致，首条命中的文档 ID、正文、名次正确，模型扩展调用为零。P5.4 后核对清单指纹。在同一上下文再准备一次，核对未重复建集合、保存原件、嵌入文档或改写清单，结果相同。另在临时演练验证跨上下文复用。
3. **评测失败不发布。** 新工作区只用一篇短非空文档，让模拟 `embed_documents` 抛错并断言确实调用。核对 `prepare_corpus` 抛出含重建提示的 RuntimeError。退出前另开会话确认唯一条目为 FAILED，未写入片段与向量，`index.json` 不存在，调用 `retrieve` 仍提示语料未准备。P5.3 后另核对 `index.json.tmp` 保留。退出时按序关闭。

评测测试传 `RecallRunConfig`，`workspace_dir` 和 `run_dir` 使用不同临时子目录，`rebuild_workspace=False`。`open` 内部动态导入 `Settings`，可在测试中预存真实类，替换 `app.core.config.Settings` 为调用真实类的函数，注入 `_env_file=None`、固定后端与模型名、临时缓存目录，保留入口传入的三个工作区路径和切分参数并核对。不要用预先构造的固定 Settings 吞掉待验证的参数。

### 离线对照

**用相同输入和采集方法对照旧版、P5.2、P5.3 与 P5.4。** 脚本只放临时目录，在 `backend/` 用 `Get-Content -Raw -Encoding UTF8 "$evidence/compare.py" | uv run --no-sync python -` 运行，避免仓库导入路径变化。使用下表配置。基线可从 `tests.integration.test_rag_runtime` 导入 `OfflineWorkspace`，移动后让该模块继续从 `tests.helpers` 导入此类。

| 项目 | 固定条件 |
| --- | --- |
| 输入 | [内置 Smoke](../../backend/benchmarks/rag/resources/smoke/) 的 `documents.jsonl` 和 `cases.jsonl`，用 `load_jsonl` 读取。索引全部 8 篇含干扰文档，10 题跳过 1 道不可回答题，多轮用既有独立查询 |
| 装配 | 与三项测试相同的真实 SQLite 与本地文件读写、字符分词器、`FakeEmbeddingProvider`、`FakeRerankProvider`、`FakeVectorDatabase`。切分参数 128、16、32，策略 ast。模型名固定 `test-embedding`、`test-rerank` |
| 检索 | Fast、Adaptive、Full 各跑 [RecallRunner.run](../../backend/benchmarks/rag/runner/recall.py)。`top_k=8, rerank_enabled=True, fts_k=30, vector_k=20, rerank_k=12`。每版每模式独立结果目录，首次 `resume=False`，不用真实工作区或删除开关 |
| 扩展 | 仅替换 `TadaAskRuntime._create_completer` 返回固定 [FakeCompleter](../../backend/tests/helpers.py)，保留真实控制器、缓存和扩展逻辑。`structured_result` 为 `{"keywords":["HTTP"],"alternative_queries":["HTTP port"],"hypothetical_document":"HTTP port 7412"}`。用模拟模型名，`requests_per_minute=60000`、`max_attempts=1`、总预算 100 |

**在同进程复用内存向量库。** 每版在一个进程内用新临时工作区。每个模式分别打开适配器，结果目录分开。临时对照脚本可用同一个 `FakeVectorDatabase`，在 `OfflineWorkspace.offline()` 外层临时把该实例的 `close` 替换为空操作，覆盖本轮多个适配器上下文，在 finally 恢复并调用一次真实 `close`。首次由 Fast 建库，其余模式通过同一工作区的正式清单复用，均要有待答题目。核对复用时文档嵌入调用数不增加，固定查询的全文及向量候选都非空。不要修改 Fake 类实现或三项持久测试的关闭行为。这项演练只证明同进程复用，无法证明跨进程向量持久化。

**比较标准**

- 新建库按文档 ID 和 `chunk_index` 比较文件名、状态、正文、切分位置、全文分词结果、页码、章节、元数据以及向量值。每库核对条目 UID 与文档的双向映射、SQL 片段与集合 ID 集合一致。相同条目数字 ID 和片段序号要求向量 ID 一致。不同库的随机 UID、集合名、存储键、时间和自增片段 ID 不作跨库等值条件。
- 临时包装真实 `HybridSearch.search` 记录 `execution_mode` 与 `enable_debug=True` 的两路候选数，原样返回结果。按题逐项比较实际分支、命中文档与片段顺序、内容、模型尝试次数、[Document/Evidence Recall@1、3、5](../../backend/benchmarks/rag/runner/results.py)，均应一致。RRF 和重排分数仅允许绝对误差 `1e-9`，`None` 必须对应。不同数据库用逻辑片段键，同一索引内重复相同查询还要比较 `chunk_id`。不同库新增的 `index_uid` 按各自来源 UID 核对，不要求跨库相等。不比延迟、日志时间和路径。
- 并发写入可能改变片段行号，[FTS](../../backend/app/rag/fts.py)只按 BM25 排序。若新建库出现同分顺序差异，保留差异记录，在各自当前索引上重放，必要时从原基线的隔离副本启动旧版，在新旧两端仅用临时脚本将索引服务并发名额固定为 1 复核。不要先排序输出、放宽断言或调整生产排名来获得一致。解释不清的差异保留为未通过。
- 补看 Adaptive 的两个分支。在同一语料上关闭重排，用 `TadaAsk` 检查原始结果充足时保持 Adaptive，再用无全文交集的生僻词检查转 Full。Fast 不消耗扩展预算。Full 相同查询在同一实例第二次命中缓存不新增调用。另取两个不同问题，将 Full 预算设为 1，首次只完成一题并返回 partial，重开同一结果目录 `resume=True` 只执行待办题。当前 [ModelCallController](../../backend/benchmarks/rag/runner/control.py) 新实例从零计数，日志追加，勿顺带改变跨进程预算语义。P5.4 后全部命中检查点时只做只读复用校验，不建库、不检索。

### P5 验证与交付

在 `backend/` 运行。分步执行对应组，P5.3 修改共享文件保存逻辑后复跑相关 Web 组。按实际改动文件运行 `uv run --no-sync ruff format`，不要格式化整个仓库。首次新增入口测试时只运行已实现的用例。

```powershell
# P5.1 和最终 Web 回归
uv run --no-sync pytest -q -m "not live" tests/integration/test_rag_entrypoints.py tests/integration/test_rag_runtime.py tests/integration/test_api.py tests/integration/test_chat_pipeline.py tests/integration/test_source_pipeline.py tests/unit/test_rag_jobs.py tests/unit/test_search.py tests/unit/test_indexing.py
# P5.2 至 P5.4 评测与存储回归
uv run --no-sync pytest -q -m "not live" tests/integration/test_rag_entrypoints.py tests/unit/test_ingestion.py tests/unit/test_source_services.py tests/integration/test_database.py benchmarks/tests
uv run --no-sync python -m benchmarks.rag validate
uv run --no-sync ruff check app tests
uv run --no-sync ruff check benchmarks/rag/runner/tadaask.py benchmarks/rag/runner/recall.py benchmarks/rag/runner/schemas.py benchmarks/tests/test_rag_recall_runner.py
```

`validate` 只校验数据包。移动测试辅助类后，在全新进程复核两种导入顺序和 P4 独立运行，避免 pytest 导入 `app.main` 掩盖反向依赖。

```powershell
uv run --no-sync python -c "import app.resources; from app.rag.runtime import RAGRuntime"
@'
import asyncio, sys
from pathlib import Path
from tempfile import TemporaryDirectory
from app.rag.runtime import RAGRuntime
from tests.integration.test_rag_runtime import run_round_trip
with TemporaryDirectory() as root:
    asyncio.run(run_round_trip(Path(root)))
assert not ({"app.main", "app.api", "app.services", "benchmarks.rag"} & sys.modules.keys())
'@ | uv run --no-sync python -
```

回到仓库根目录，前两项预期无匹配，若有结果逐项复核。检查未跟踪的新测试文件。

```powershell
rg -n '\.begin\(\) as session\b' backend/app backend/benchmarks backend/tests
rg -n 'DocumentIndexer\(|HybridSearch\(|TokenAwareTextSplitter\(|SQLiteFTSProvider\(|QueryExpander\(|embedding_provider_factory\(|rerank_provider_factory\(' backend/app/main.py backend/benchmarks/rag/runner/tadaask.py
git diff --check HEAD
git status -sb --untracked-files=all
```

按步骤更新 [PROGRESS.md](PROGRESS.md)。记录实际基线、文件、测试与临时演练结果、OpenAPI 对照、资源退出顺序、事务与失败证据、指纹与续跑校验结果、各模式逐题差异和未验证项。若 OpenAPI 变化先查明并修复，不靠重新生成前端类型消化意外变更。模拟结果无法验证持久化 Chroma、真实模型质量或性能。未经授权不提交、不推送、不运行 Live 或真实模型，不操作现有数据目录。

## 保留的后续事项

- **模型预算按运行实例计数。** [控制器](../../backend/benchmarks/rag/runner/control.py) 每次创建从零开始，符合示例配置的当前执行范围。续跑会追加日志，不从历史日志恢复预算。汇总中的调用数对应本次实例，即使召回指标包含历史检查点。修正适配器中声称返回持久化总数的过时说明。跨运行累计限额留待另评。

- 进程强杀可能留下 PROCESSING、PAUSE_REQUESTED。快照哈希无法区分同一内容的不同执行者。租约、崩溃接管、多进程调度、整源跨存储恢复另行设计。
- `DocumentContent` 的 `uselist=False` 没有对应唯一约束。继续对重复正文报错并回滚，增加唯一约束前先查重并决定冲突处理方式。
- 暂留 `SearchHit` 的引用元数据。若改为 Chat 按 Top K 补查，先评估权限、版本一致性和成本。调试信息对外开放前需独立响应模型、权限与脱敏设计。
