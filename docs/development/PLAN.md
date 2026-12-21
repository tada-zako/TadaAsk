# TadaAsk 后端架构升级计划

当前阶段是 [P3.5 文档处理与业务事务](#p35-文档处理与业务事务)。先读 [PROGRESS.md 的交接步骤](PROGRESS.md#下一会话从这里开始)，再按本页的[实施顺序](#6-实施顺序)执行。P4 与 P5 的接口另行设计。

## 目标与范围

让 Web 应用、Benchmark 和未来的 Agent 工具复用同一套索引与检索能力。最终应能在独立 Python 进程中打开指定工作区，索引已解析的文档，在指定范围内检索并释放资源，全程无需启动 FastAPI 或构造聊天会话。

保留模块化单体。优先完成 P1–P5，再安排 Analytics、交互优化等产品工作。本轮不实现 Agent、MCP、动态插件系统，不拆分微服务或独立发布 Python 包。

## 职责边界

| 层次                | 负责的内容                                                                                 |
| ------------------- | ------------------------------------------------------------------------------------------ |
| 应用入口与基础设施  | 选择配置，打开并释放数据库、文件存储和向量库。调用者提供的资源由调用者管理。               |
| RAG                 | 在 `app/rag/` 组织索引和检索能力。接收明确的文档、检索范围与参数，返回处理进度或检索结果。 |
| 业务 Service 与 Web | 处理来源管理、权限、任务调度、暂停恢复、会话改写、引用快照及 HTTP/SSE 表达。               |
| Benchmark           | 管理数据集、实验参数、文档 ID 映射、调用预算、断点续跑和评分，复用实际索引与检索实现。     |

上层调用 RAG。RAG 可以使用显式注入的基础设施，核心执行路径不反向依赖 API、聊天、任务管理或 Benchmark。保留现有 SQLite、Chroma、ORM 和数据表，允许持久化实现继续使用它们。

## 关键决策及理由

当前已有两个调用方需要同一套检索能力。Web 需要权限、会话和引用，Benchmark 需要控制模型预算并逐题计分。两者共用的最小边界是**给定可检索范围和问题，返回有序命中**。这也是将来检索工具可以复用的接口。先用这两个真实调用方验证设计，暂缓新增产品功能和插件机制。

| 已确定的选择                                               | 原因与实施影响                                                                                                                                                       |
| ---------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| P1 由入口创建配置，用 `open_resources` 管理 `AppResources` | Web 与评测可能在同一进程使用不同工作区。显式传入资源可避免全局配置互相覆盖，也能在初始化失败时释放已打开的资源。检索器只借用依赖。                                   |
| P2 先抽离检索，P3 再处理索引写入                           | 检索可以用已有索引和可控模型输出逐条对比。写入还涉及 SQLite 与 Chroma 的一致性、任务中断和重试，分开迁移便于定位差异。                                               |
| 将算法放入 `app/rag/`，由 Service 调用                     | 仅统一现有 Service 的初始化，独立调用方仍会依赖聊天和任务流程。多轮问题改写依赖会话，留在 Chat。检索查询扩展影响召回，随算法迁移。                                   |
| 分开 Web 请求、内部选项与单次检索结果                      | 保持公开参数兼容，避免将内部阈值暴露给客户端。返回 `SearchResult` 让调用方能观察 Adaptive 实际执行的分支，同时让 Benchmark 继续按请求模式分组。                      |
| 用 `SearchReader` 隔离四项只读操作，保留现有向量库接口     | `SQLiteSearchReader` 在每次读取内管理短会话，避免跨模型调用占用连接。向量库已有独立接口，无需再包一层或让检索算法了解 ORM。                                          |
| 上层确定授权范围，读取时复核候选                           | 管理员、访客和评测的来源规则不同。向量候选可能已失效，因此映射与详情都要限定范围，详情还要复核完成状态。空范围短路和回读过滤是有意的行为收紧，须与排名回归分开验收。 |
| P3 由 RAG 报告阶段、数量和安全中断点                       | 进度百分比、SSE 和 `SourceItem` 状态属于 Web 任务。中断后沿用解析结果重建索引，安全中断点本身不保证能从某个片段续写。                                                |
| P3.5 分开内容准备、条目状态与流程编排 | 各来源按需生成同一种解析内容，保留一个索引 Job。业务操作各自结束事务，避免 ORM 状态跨越解析和索引，暂停回执按实际写入结果生成。 |
| P4 组装 `RAGRuntime`，P5 再统一接入                        | 先用 P2、P3 验证读写接口，避免提前把旧 Service 的依赖固化到 Runtime。P2 允许 Web 和评测分别装配同一检索器，资源生命周期仍沿用 P1。                                   |

若要调整上述边界，记录触发变更的源码或验证结果、影响的调用方及新的验收方式。后续阶段仍需决定的问题见[后续阶段待确认](#后续阶段待确认)。

## 实施阶段

| 阶段                | 主要任务                                                                                                         | 验收方向                                                                                 |
| ------------------- | ---------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------- |
| P1 配置与资源实例化 | 消除全局 Settings、数据库引擎和会话工厂，统一资源生命周期。                                                      | 同一进程内两套工作区能独立初始化、读写和关闭，异常退出时释放已创建的资源。               |
| P2 抽离混合检索     | 将混合检索、查询扩展、融合排序、重排及相关数据结构归入 RAG。上层负责授权范围和多轮问题改写。                     | 给定同一问题、来源范围、配置和可控模型输出，独立检索与原链路的命中、顺序及降级行为一致。 |
| P3 抽离索引构建     | 将分块、分词、嵌入、索引写入与重建归入 RAG。底层报告阶段、数量和安全中断点，Service 管理业务状态、百分比和事件。 | 能从已解析文档独立建索引。Web 的暂停、恢复、失败重试与进度语义保持一致。                 |
| P3.5 文档处理与业务事务 | 统一内容读写规则，集中领取、暂停和终态转换，使用业务短事务。 | 释放会话后执行耗时操作。批量暂停按条目尽力处理（Best Effort），Store 能校正缺项和请求失败，保留 P3 失败恢复。 |
| P4 建立 RAGRuntime  | 在 `app/rag/` 提供统一入口，集中组装 P2、P3 的组件，明确与 `AppResources` 的资源所有权。                         | 独立脚本能完成索引与检索，复用外部资源时不会重复创建或提前关闭。                         |
| P5 迁移调用方与回归 | Web 和 Benchmark 接入同一入口，移除重复装配及临时适配。                                                          | Web 契约、引用与任务流程正常。Benchmark 在可比条件下无未解释的行为变化。                 |

## 迁移约束与主要风险

- **权限范围**。保留管理员与访客的来源筛选差异。全文检索和向量检索都只能访问获准且已完成索引的条目，空范围不能退化为全库搜索。
- **写入一致性**。SQLite 与 Chroma 分步写入。中断或失败时不得将部分索引标为完成，重试需清理旧记录。保留复用解析内容、重新建索引的恢复语义，不承诺按 Chunk 续建。
- **资源隔离**。不依赖修改进程环境变量或特定导入顺序。并发任务不共享同一个数据库会话，后台任务结束后再释放其依赖。
- **回归可比性**。保留检索算法、默认参数、数据库结构和外部 API 结构。P3.5 的暂停端点允许部分返回，具体语义见[批量暂停](#批量暂停)。对照实验固定语料、模型和参数，使用独立结果目录。涉及切分或索引变更时重建隔离索引，避免旧检查点掩盖变化。

各阶段保持应用可运行，优先验证受影响的现有测试。执行约定见 [AGENTS.md](../../AGENTS.md)。涉及外部模型或付费服务须单独授权。

## P3.5 文档处理与业务事务

设计基线为 `codex/refactor-rag-indexing@4725dd04`。下文路径均相对 `backend/`。新会话按[实施顺序](#6-实施顺序)开工，按[验收与验证](#7-验收与验证)收尾。此处 P3.5 是 P3 与 P4 之间的独立阶段。

### 1. 目标与分工

保留一次索引任务。Local File 在首次需要时解析，Web Crawl 在抓取时解析。两条路径共用文档内容格式。索引 worker 只持有普通数据和业务组件，文件 I/O、解析、进度通知及索引期间没有业务事务。暂停、完成、失败均以数据库实际提交结果为准。

```text
Web 索引 / 恢复 / Benchmark
  └─ SourceItemIndexingService                   调度、进度和结果
       ├─ SourceItemLifecycle ── SourceCRUD       领取、检查点、暂停与终态
       ├─ DocumentContentService ── SourceCRUD    读取内容、按需解析并保存
       └─ DocumentIndexer.index                  P3 独立建索引
Web Crawl ── 已有页面事务 + 共享内容编码 ── SourceCRUD
Web 暂停 ── SourceItemIndexingService ── SourceItemLifecycle.request_pause
```

| 文件 | 修改边界 |
| --- | --- |
| `app/services/indexing/models.py` | 新建领取快照和状态冲突异常。复用已有 `IndexTarget`、`ParsedDocument` 和 `DocumentPausedException`。 |
| `app/services/indexing/lifecycle.py` | 新建 `SourceItemLifecycle`。集中定义允许的状态转换，持有会话工厂，负责每次操作的提交与回滚。 |
| `app/services/indexing/content.py` | 新建 `DocumentContentService` 和共享编解码函数。仅此组件依赖本地文件存储与解析工厂。 |
| [source_item_indexing.py](../../backend/app/services/indexing/source_item_indexing.py) | 留下并发、队列、单文档顺序、异常到业务事件的转换、统计。在此构造 API 事件，其他两个服务不依赖 HTTP/SSE。 |
| [crud/source.py](../../backend/app/crud/source.py) | 仅接受会话和普通查询参数，执行带条件的 SQL，返回行、标量或命中结果。不判断业务动作，不提交事务，不反向导入 Service。 |
| [sources/web_crawl.py](../../backend/app/services/sources/web_crawl.py) | 保留抓取、页面解析、变更判定、计数和页面短事务。复用编码及忙碌状态规则。 |
| [admin/endpoints/source.py](../../backend/app/api/admin/endpoints/source.py) | 暂停入口校验来源、请求格式、批量上限并保序去重，允许条目缺失。索引、恢复的严格校验及 Job 互斥组保持不变。 |
| [前端 Store](../../frontend/src/console/stores/source.ts) | 仅调整 `pauseItems` 的状态回填与异常处理，不新增批量按钮、页面或 API 类型。 |

**沿用 P3**。[DocumentIndexer](../../backend/app/rag/indexing/indexer.py) 输入 `IndexTarget + ParsedDocument + checkpoint`，产出 `IndexProgress`。清旧先删向量再删 SQL，写新先提交 SQL 再添加向量。失败时保留向量 ID 映射，重试清旧后从头建索引。保留每批 50 段、FTS 触发器、向量写入取消收尾、[P2 完成状态过滤](../../backend/app/rag/storage/sqlite_search.py)和 [Benchmark 清单检查](../../backend/benchmarks/rag/runner/tadaask.py)。旧版 P3 设计可从仓库根目录用 `git show 4725dd04:docs/development/PLAN.md` 查阅。

### 2. 领取快照与组件接口

以下为目标签名，省略导入和方法体。`Status` 在示例中指 `SourceItemProcessStatus`，`SessionFactory` 指 `async_sessionmaker[AsyncSession]`，`Checkpoint` 指 `Callable[[], Awaitable[None]]`。组件可在同一工作区共享，所有条目数据仅存在于一次调用内。

```python
@dataclass(frozen=True, kw_only=True)
class IngestClaim:
    source_uid: str
    source_item_uid: str
    source_type: SourceType
    target: IndexTarget
    title: str
    storage_key: str | None
    item_hash: str


class IngestStateChanged(Exception):
    def __init__(self, status: Status) -> None:
        self.status = status
        super().__init__(status.value)


@dataclass(frozen=True, kw_only=True)
class SourceItemLifecycle:
    session_factory: SessionFactory

    async def claim(
        self, *, source_uid: str, source_item_uid: str, resume_only: bool = False,
    ) -> IngestClaim | Status: ...

    async def request_pause(
        self, *, source_uid: str, source_item_uids: Sequence[str],
    ) -> dict[str, Status]: ...

    async def checkpoint(self, claim: IngestClaim) -> None: ...
    async def complete(self, claim: IngestClaim) -> None: ...
    async def fail(self, claim: IngestClaim) -> bool: ...


@dataclass(frozen=True, kw_only=True)
class DocumentContentService:
    session_factory: SessionFactory
    file_storage: FileStorage
    file_parser_factory: FileParserFactory

    async def load(self, claim: IngestClaim) -> ParsedDocument | None: ...
    async def prepare_missing(
        self, claim: IngestClaim, *, checkpoint: Checkpoint,
    ) -> ParsedDocument: ...


@dataclass(frozen=True, kw_only=True)
class SourceItemIndexingService:
    lifecycle: SourceItemLifecycle
    contents: DocumentContentService
    indexer: DocumentIndexer
```

领取成功后，在同一事务内通过 `SourceCRUD.get_source_and_item_by_uid` 取出 `Source.uid/source_type/collection_name` 及 `SourceItem.id/uid/title/filename/storage_key/origin_url/item_hash`。将 `SourceItem.id` 映射到 `source_item_id`，与 `collection_name`、`filename`、`origin_url` 一起构造 [IndexTarget](../../backend/app/rag/indexing/models.py)。沿用库中已有的 `item_hash`。快照不含正文、ORM 对象、会话或任务对象。事务退出成功后才把快照交给 worker。

未领取到时，按相同 UID 对查询状态。条目存在则返回 `Status` 供编排层发送跳过事件，缺失则抛 `LookupError`。调用方用 `isinstance(result, IngestClaim)` 区分。领取事务内出错或提交失败时调用方没有写入权。

### 3. DocumentContent 生命周期

[DocumentContent](../../backend/app/db/models.py) 表示当前来源内容经解析后可供重建索引的正文与结构信息。记录存在代表已生成内容，空字符串也是有效正文。是否可检索只由条目的 `COMPLETED` 状态决定。

| 时机 | 行为 |
| --- | --- |
| [本地上传](../../backend/app/services/sources/file_upload.py) | 保存原文件并创建 `PENDING` 条目。上传请求不解析、不额外投递任务。 |
| 首次索引或缓存缺失 | `load` 在独立读会话取内容。缺失时由编排层发原有解析进度，再调用 `prepare_missing`。仅 `LOCAL_FILE` 可读文件补齐，其他来源缺失时报错，不在索引任务中重新抓取。 |
| 网页新增或正文变化 | 同一页面事务保存条目、内容与 `PENDING`，任一步失败一起回滚。保留网页 Markdown 哈希与抓取元数据规则。 |
| 304 或正文未变 | 304 仅更新抓取元数据。其他响应先跳过忙碌条目。哈希未变时保留内容，已完成条目跳过，其余可处理条目按原逻辑回到 `PENDING`。 |
| 暂停、失败、恢复 | 已提交的内容可复用。若在文件读取后、内容写入前暂停，下次仍需解析。重建片段不得清空正文。删除条目沿用外键级联。 |

**共用编码**。在 `content.py` 提供 `encode_document(document: ParsedDocument) -> DocumentContentInternal` 和 `decode_document(data: DocumentContentInternal, *, title: str, source_type: SourceType) -> ParsedDocument`。正文取 `document.text`，元数据仅含 `sections=[asdict(s) for s in document.sections or []]` 和 `page_boundaries=document.page_boundaries or []`。读取旧记录时允许缺少元数据，空集合恢复成 `None`，非空值恢复成 `ParsedSection` 列表与整数边界元组。标题和来源类型取快照，不新增字段或丢弃章节锚点。

**本地路径**。将原 `_ensure_parsed_document`、`_parse_local_file_source_item` 和两个 `_restore_*` 的职责迁出编排器。

1. `load` 按条目 ID 取 `content, metadata_json`，在会话内转成普通值，退出后解码。使用 `one_or_none()` 区分无记录和重复数据。无记录返回 `None`，重复则明确报错。
2. `prepare_missing` 检查来源、`storage_key` 与文件名。沿用 `load_file(key=...)`，读取后执行 `await checkpoint()`，再按 `Path(filename).suffix.lower()` 选择解析器。用 `asyncio.to_thread(parser.parse, file_input=..., filename=...)` 完成解析。该阶段不持有会话，不改变重命名或解析策略。
3. 编码后开启新的写事务。仅当条目 ID、UID、原 `item_hash` 匹配，状态仍为 `PROCESSING` 或 `PAUSE_REQUESTED` 且尚无内容时写入。采用带 `NOT EXISTS` 条件的 `INSERT … SELECT`，元数据按 ORM 的 JSON 列类型绑定。解析期间到达的暂停允许先保存解析成果，提交后立即检查暂停。若未插入，先退出事务，执行 `checkpoint()`，再调用 `load` 复用已提交内容。仍然缺失则报错，禁止用旧解析结果覆盖。成功保存后直接返回本次解析结果。
4. Web Crawl 在 `_sync_crawled_page_with_crud` 新增、更新两处使用相同的 `encode_document` 和原 `SourceCRUD.upsert_document_content`。复用所在页面事务，禁止调用本地补齐方法或另开写事务。来源条目的抓取元数据与文档结构元数据分开保存。

**数据库决定**。ORM 的 `uselist=False` 没有对应的数据库唯一约束。P3.5 保持当前表结构，单次条件插入仅保护本地补齐路径。Web 更新也应显式检查内容查询至多一行，遇到重复即回滚，不自行择一或删除。补充 `UNIQUE(source_item_id)` 留给独立迁移，届时先查重并决定冲突处理方式。

### 4. 状态转换与事务归属

沿用六种持久化状态和现有 `IngestStage`。在 `lifecycle.py` 用命名常量和明确操作集中表达以下前置条件。上层仅选择普通索引或恢复，移除透传任意 `allowed_statuses` 的能力。

| 动作 | 允许的原状态 | 更新结果与未命中处理 |
| --- | --- | --- |
| 普通领取 | `PENDING / PAUSED / FAILED` | 变为 `PROCESSING`，未命中按第 2 节处理。 |
| 显式恢复 | `PAUSED` | 变为 `PROCESSING`。保留路由原有的非暂停项 400 校验，执行时仍条件领取。 |
| 请求暂停 | `PROCESSING` | 变为 `PAUSE_REQUESTED`，其他状态不变。返回当前来源内仍存在的目标及其实际状态，跳过缺项。 |
| 确认暂停 | `PAUSE_REQUESTED` | 检查点提交 `PAUSED` 后才抛 `DocumentPausedException`。 |
| 完成发布 | `PROCESSING` | 条件更新为 `COMPLETED`。未命中时处理晚到的暂停或按实际状态跳过。 |
| 执行失败 | `PROCESSING / PAUSE_REQUESTED` | 只允许已领取且发生普通异常的 worker 尝试置为 `FAILED`。未命中不覆盖其他终态。 |
| 网页内容刷新 | `PENDING / FAILED / COMPLETED` | 按第 3 节决定是否置为 `PENDING`。`PROCESSING / PAUSE_REQUESTED / PAUSED` 禁止替换内容及清理过期条目。 |

网页刷新继续由页面事务负责，复用 `lifecycle.py` 中的忙碌状态集合。对已有条目改变正文或将其置回待处理时，按条目 ID、原哈希及允许状态条件更新，未命中则跳过且不写正文。仅更新抓取元数据时不得带上旧状态。保留 [SourceItemService](../../backend/app/services/sources/source_item.py) 的删除规则，暂停完成的条目允许用户删除，网页自动清理不得删除。

#### 数据访问和事务

Lifecycle 与内容服务的每个写操作使用 `async with session_factory() as session, session.begin():`，只读操作使用 `async with session_factory() as session`。实施时注入提交异常发现，当前 SQLAlchemy 的 `async_sessionmaker.begin()` 在事务退出抛错时会跳过后续的会话退出。分开两个上下文，确保提交异常时外层仍关闭会话。验收时跟踪异常回执前的会话关闭次数。在上下文内创建 `SourceCRUD(session)`。业务组件的方法负责结束事务，再返回结果或发事件。特殊情况是 Web Crawl 的内容写入，它复用当前页面事务。不要在 worker 外层保持长会话，也不把已回滚的会话带进失败处理。

| `SourceCRUD` 目标操作 | 实现和返回约定 |
| --- | --- |
| `claim_source_item_for_ingest(*, source_uid, source_item_uid, allowed_statuses) -> bool` | 沿用来源子查询及单条条件 UPDATE。允许状态由 Lifecycle 显式传入，不在 CRUD 通过 `allowed_statuses or ...` 回退。领取与读取快照同事务，删除旧的带正文预加载路径。 |
| `get_ingest_state(*, source_item_id, source_item_uid) -> tuple[Status, str] \| None` | 返回状态和当前内容哈希的列投影，不返回 ORM。条目缺失抛错由 Lifecycle 负责。 |
| `try_transition_item(*, source_item_id, source_item_uid, item_hash, allowed, status) -> bool` | 基于原 `_try_transition_item` 合并三个终态写方法。WHERE 同时限定 ID、UID、原哈希和允许状态，`rowcount == 1` 才算命中。参数由 Lifecycle 解包传入，禁止把 `IngestClaim` 导入 CRUD。 |
| `request_pause_for_items(*, source_uid, item_uids, expected, requested) -> int` 和 `list_item_statuses(*, source_uid, item_uids) -> dict[str, Status]` | 前者替换 `bulk_update_source_items_status` 并返回实际更新数。后者在同一事务内回读当前来源的目标 UID 和状态，键可以少于请求 UID。 |
| `get_document_content(*, source_item_id) -> DocumentContentInternal \| None` 和 `insert_missing_content(*, source_item_id, source_item_uid, item_hash, allowed, data) -> bool` | 前者只查内容两列，后者按第 3 节用 `DocumentContentInternal` 条件插入，返回是否写入。 |
| `update_crawled_item_if_idle(*, source_item_id, item_hash, allowed, values) -> bool` | 网页刷新专用的条件 UPDATE。`item_hash` 是旧值，`values` 仅含本次实际变更的列。先更新条目，命中后才在相同事务内更新正文。 |

**检查点**。通过短读会话读取身份、状态及哈希。只有身份匹配、哈希未变且状态为 `PROCESSING` 时才能继续。若为 `PAUSE_REQUESTED`，结束读会话，另开短写事务尝试确认暂停。提交成功后在事务外抛暂停异常，避免异常触发回滚。未命中时重新读取并按实际状态处理。若已转到 `PAUSED`、`COMPLETED`、`PENDING` 或 `FAILED`，抛 `IngestStateChanged(actual)`，由编排层发送一次跳过事件。哈希变化同样停止，不写失败状态。条目缺失按失败且状态未知处理。

**完成与失败竞争**。`complete` 自身执行最后一次检查点，随后条件发布。零行时结束写事务，重新检查并优先确认晚到的暂停。其他状态冲突统一抛 `IngestStateChanged` 供编排层跳过，禁止重试发布或写失败覆盖。即使重读又见 `PROCESSING`，此次完成操作已失去依据，也要停止。`fail` 仅在新事务提交成功后返回 `True`。数据库异常向上传递，编排层记录原始错误与状态写入错误。

#### 批量暂停

仅 `POST /admin/source/{source_uid}/document/pause` 采用 Best Effort。每个条目独立响应暂停，单个条目消失不应阻止其他 worker 收到请求。保持请求体 `itemUids` 和响应类型 `IngestPausedResponse[]`，调用方按 UID 对应结果，不能假定等长。

1. [pause_ingest](../../backend/app/api/admin/endpoints/source.py) 保留身份、来源校验和 `ValidSourceDeps`。为暂停单独接收原 `Body(..., alias="itemUids", embed=True)`，保留原描述及格式校验。先按原始数量检查 `MAX_INGEST_SOURCE_ITEMS`，超限仍为 400，再按首次出现顺序去重。移除传给编排器的 `source_crud` 和 ORM 列表。暂停不再使用会因缺项整批报错的 `valid_source_items` 或 `valid_source_item_uids`，不放宽其他端点。
2. `SourceItemLifecycle.request_pause` 用一个短事务对本来源、目标 UID 且状态为 `PROCESSING` 的行执行一次条件 UPDATE，再按同一来源和 UID 集合回读**所有仍存在的目标**，回读不限制状态。已是 `PAUSE_REQUESTED` 的条目重复请求保持幂等。若完成先提交，返回 `COMPLETED`。更新数只用于日志。数据库执行或提交失败时整批回滚并传播错误，不发送成功回执。
3. 来源不存在仍为 404。对非空请求回读无目标时，区分来源已消失和条目全部缺失，可在同一事务内复核来源。条目在请求前已删除、在校验后被删除或属于其他来源时统一省略，既不抛缺项异常，也不泄露其他来源的状态。来源有效时，空请求或无匹配均返回 `200 []`。
4. 提交成功后，编排层按去重后的请求顺序仅为 `uid in statuses` 的条目构造回执。保留四个字段和原别名。实际为 `PAUSE_REQUESTED` 时返回等待检查点的消息，其他状态沿用无运行任务可暂停的消息。回执是本次事务的快照，最终暂停由检查点确认。

#### 前端 Store 校正

仅修改 [source.ts 的 pauseItems](../../frontend/src/console/stores/source.ts#L199)。保留 `withMutation` 和 `Promise<IngestPausedResponse[]>`。当前页面的单条暂停同样走此路径。

- 移除请求前把所有目标标成 `pause_requested` 的乐观写入，沿用 `isMutating` 表示请求进行中。用去重后的请求 UID 集合与响应的 `sourceItemUid` 集合求差。按 UID 应用已返回的 `processStatus`，不让晚到的回执覆盖请求期间 SSE 已更新的条目。
- 回执齐全时不额外请求。出现缺项时仅刷新一次该来源，复用 `loadSourceItemsRequest(sourceUid)`。只校正暂停回执明确省略的 UID，列表中找到则合并，仍缺失则移除对应本地条目。该查询只取前 100 条，不能仅凭分页缺失删除其他条目或覆盖较新的 SSE 更新。刷新失败时保留已确认的回执，提示列表刷新失败，不重发暂停请求。
- 暂停请求失败时保留原状态和期间收到的 SSE 更新，向 `withMutation` 重新抛出原错误。网络异常可能发生在服务端提交之后，可尝试刷新一次该来源，刷新失败不能掩盖暂停错误。

#### 适用范围

`IngestClaim` 是普通快照，`item_hash` 用于检测内容变化，不代表 worker 身份。同一条目在相同内容下重新领取，单凭状态和哈希无法识别旧执行者。继续依赖当前同来源 Job 互斥和条件领取，不主动接管 `PROCESSING` 或 `PAUSE_REQUESTED`。不新增执行者 ID、租约、心跳、自动解锁、独立解析任务、内容版本表或 P4 Runtime。强制退出可能留下占用状态，单独记录，不能声称已支持崩溃恢复。

### 5. 编排、事件与装配

`ingest_source_items(*, source_uid, source_item_uids)` 与 `resume_source_items(...)` 保留对外使用的参数，内部共用 `_run_ingest(..., resume_only: bool)`。继续使用 5 个并发名额、队列和 `WorkerDone`。单篇处理只编排调用与事件，以下省略日志和完整的 `RAGSyncEvent` 构造。事件函数名用于说明意图，不要求逐个新增函数。

```python
async def _process_single_document(
    self, *, source_uid: str, source_item_uid: str, resume_only: bool = False,
) -> AsyncIterator[RAGSyncEvent]:
    claim = None
    try:
        result = await self.lifecycle.claim(
            source_uid=source_uid, source_item_uid=source_item_uid,
            resume_only=resume_only,
        )
        if not isinstance(result, IngestClaim):
            yield _skipped_event(source_uid, source_item_uid, result)
            return
        claim = result
        checkpoint = partial(self.lifecycle.checkpoint, claim)
        await checkpoint()
        yield loading_event()
        document = await self.contents.load(claim)
        if document is None:
            yield parsing_event()
            document = await self.contents.prepare_missing(claim, checkpoint=checkpoint)
        await checkpoint()
        async for progress in self.indexer.index(
            target=claim.target, document=document, checkpoint=checkpoint,
        ):
            yield _to_index_event(
                progress, source_uid=source_uid, source_item_uid=source_item_uid,
            )
        await self.lifecycle.complete(claim)
    except DocumentPausedException:
        yield paused_event()
    except IngestStateChanged as conflict:
        yield _skipped_event(source_uid, source_item_uid, conflict.status)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        # 记录原始异常并生成 error_id，失败状态写入异常也要记录
        yield await self._failure_event(source_uid, source_item_uid, claim, exc)
    else:
        yield completed_event()
```

- `_failure_event` 仅在取得快照后尝试 `lifecycle.fail`。只有更新命中并提交后，事件才带 `FAILED`。未领取、目标缺失、更新零行或状态写入异常时，保留 `ITEM_FAILED`、原错误消息与 `error_id`，`source_item_status=None`。取消继续向上传播。
- 保留 `SYNC_START` 和 `SYNC_COMPLETE`，每个正常结束的 worker 只发送一种终态。完成同时增加 `completed`、`indexed`，暂停、跳过、失败各自计数。Job 完成不等于全部条目成功。保留队列收尾、SSE 回放、订阅断开与任务取消的区分。
- 保留加载 0.01、仅缺内容时解析 0.15、分块 0.3、准备 0.5、批次 `0.5 + completed_batches / total_batches * 0.4` 和发布后 1.0。P3 检查点在 `PREPARING` 事件之后、清旧之前，以及每批开始前。空文档仍清旧且无批次事件。末批或空文档均由 `complete` 进行最终暂停检查。
- `request_pause_ingest(*, source_uid: str, source_item_uids: list[str]) -> list[IngestPausedResponse]` 仅负责调用 Lifecycle 并转换响应。移除旧 `_resolve_source_and_item`、解析与恢复方法、`_pause_checkpoint` 和 `_read_status_or_pause`，不要保留两套状态判断。

**装配**。在 `app/services/indexing/__init__.py` 导出两个新服务及原编排器。保留原 `DocumentIndexer` 实例和所有 `app.state` 键。以下构造仅在原入口处展开，不新增全局实例。

```python
indexing_service = SourceItemIndexingService(
    lifecycle=SourceItemLifecycle(session_factory=session_factory),
    contents=DocumentContentService(
        session_factory=session_factory,
        file_storage=file_storage,
        file_parser_factory=file_parser_factory,
    ),
    indexer=indexer,
)
```

[Web](../../backend/app/main.py) 用已有组件，[Benchmark](../../backend/benchmarks/rag/runner/tadaask.py) 用本工作区的 `async_session` 和原解析工厂，[runtime_overrides](../../backend/tests/conftest.py) 用临时资源。Benchmark 仍经业务服务处理上传后的文档，只有本轮所有文档均完成、无失败、暂停或跳过才写入新清单。禁止改变 `index.json` 格式、已建索引复用、检索参数、模型预算与评分。

### 6. 实施顺序

1. **核对基线**。在仓库根目录运行 `git status -sb --untracked-files=all`、`git log -5 --oneline --decorate`，确认存在 `backend/app/rag/indexing/indexer.py` 和 P3 的条件更新。按 [PROGRESS.md](PROGRESS.md#下一会话从这里开始) 选择包含 P3 的起点。执行第 7 节的修改前命令。
2. **先落实批量暂停与 Store 校正**。增加 `lifecycle.py` 的暂停操作及 CRUD，更新暂停专用校验和部分回执转换。先在原编排器构造函数内用已有 `session_factory` 创建 Lifecycle，保留原调用方式。同步调整 `frontend/src/console/stores/source.ts` 的 `pauseItems`，按第 7 节验证两种提交顺序、部分返回和前端错误路径，复核 OpenAPI。
3. **统一内容处理**。实现 `models.py`、`content.py`、内容查询与条件插入。Web Crawl 先改为共享编码，保留页面事务。完成独立的本地加载、解析和持久化，先不切换 worker，保证业务入口可运行。
4. **切换生命周期与 worker**。领取、检查点、完成和失败与单篇编排一起切换。按第 5 节一次更新构造签名、包导出、Web、Benchmark、夹具，移除过渡装配。落实网页刷新条件更新。迁移 [test_indexing.py](../../backend/tests/unit/test_indexing.py) 两处构造，暂停检查改为用已领取快照请求并确认暂停，保留恢复和失败断言。该文件及 [test_database.py](../../backend/tests/integration/test_database.py) 的直接领取调用适配显式前置状态，保留独占领取与跨会话断言。
5. **收尾**。移除已无调用方的 `get_source_and_item_with_content_by_uid`、无条件的 `update_source_item_status`、原批量暂停方法、旧终态方法及失效导入。保留来源读取、删除和网页处理仍使用的方法。检查三处装配和 Benchmark，完成第 7 节验收。将实际分支、改动、结果及未覆盖项写回进度文件，P4 另行设计。

### 7. 验收与验证

| 核对场景 | 预期结果 |
| --- | --- |
| 本地首次、恢复与重试 | 上传不解析。首次只解析一次并提交。缓存命中不读文件、不触发解析进度。空正文有效，章节、页边界、锚点与 P3 一致。模拟文件读取后暂停及解析中暂停，分别验证未缓存和已缓存的恢复。 |
| 网页路径 | 新增与内容变化同事务提交正文和待处理状态。内容写入失败整页回滚。304、相同哈希、忙碌及已暂停条目遵守第 3–4 节。缺失正文不调用文件解析器，重复记录不静默选取。 |
| 并发与暂停回执 | 在临时文件 SQLite 中用不同会话安排先后顺序。完成先提交，回执为 `COMPLETED`。暂停先提交则返回 `PAUSE_REQUESTED`，末次检查只产生暂停。混合状态返回实际值，重复暂停幂等，重复 UID 保序去重。 |
| 批量缺项与回滚 | A–D 正在处理，E 在请求前或来源校验后被删，返回 200 和 A–D 四条回执，另开会话确认四条均为 `PAUSE_REQUESTED`。跨来源 UID 不返回也不更新。有效来源全缺或空列表返回 `200 []`，无来源 404，超限 400。模拟 UPDATE 后查询失败，验证整批回滚。 |
| Store 状态 | 完整回执零额外刷新，部分或全缺回执只刷新一次。核对单行暂停、缺项清理、分页外条目保留、请求失败、刷新失败和 SSE 先到的场景。不得遗留乐观写入的暂停中状态，或把终态回退为暂停中。 |
| 条件领取与终态 | 重复领取仅一个成功。状态冲突跳过，不覆盖已完成或已暂停条目。未领取、失败更新零行、失败提交异常都不伪报落库状态。正常异常仅计一次失败，取消不伪造终态。 |
| 事务与隔离 | 阻塞文件读取、解析和嵌入，观察业务会话已关闭，另一会话可提交暂停。仅验证写锁不足以证明会话关闭，可记录会话上下文进入和退出顺序。另一个条目和另一工作区不受影响。 |
| P3 回归 | 51 段分两批，核对末批暂停与第二批向量部分失败。SQL 映射保留，重试清旧，完成前检索不可见。Web 上传、索引、Fast 检索、删除可用。Benchmark 用新临时工作区实际走 `prepare_corpus`，成功才写清单，再验证复用。 |

**执行约定**。在 `backend/` 运行，使用已有开发环境和隔离数据。若缺依赖按仓库约定安装 dev 与 benchmark 依赖。下列第一条只在修改前执行一次，记录基线提交，若快照已存在先核对来源。P3 的快照另行保留。

```powershell
uv run --no-sync python -c "import json, pathlib; from app.main import app; p=pathlib.Path('.pytest_cache/p35-openapi.json'); p.parent.mkdir(exist_ok=True); json.dump(app.openapi(), p.open('x', encoding='utf8'), sort_keys=True)"
```

步骤 2–4 优先跑下列第一组。修改前基线和最终收尾运行第二组、数据包校验及 Ruff。修改 Python 后先对实际变更的 Python 文件运行 `uv run ruff format`。

```powershell
uv run --no-sync pytest -q -m "not live" tests/unit/test_indexing.py tests/unit/test_source_services.py tests/integration/test_database.py tests/integration/test_source_pipeline.py tests/integration/test_api.py
uv run --no-sync pytest -q -m "not live" tests/unit/test_indexing.py tests/unit/test_source_services.py tests/unit/test_rag_jobs.py tests/unit/test_ingestion.py tests/unit/test_search.py tests/integration/test_database.py tests/integration/test_source_pipeline.py tests/integration/test_api.py benchmarks/tests
uv run --no-sync python -m benchmarks.rag validate
uv run --no-sync ruff check app tests benchmarks
```

修改后对比公开契约，最后一条定位编排层残留依赖，预期无匹配（`rg` 退出码 1）。

```powershell
uv run --no-sync python -c "import json, pathlib; from app.main import app; old=pathlib.Path('.pytest_cache/p35-openapi.json').read_text(encoding='utf8'); assert old == json.dumps(app.openapi(), sort_keys=True), 'OpenAPI changed'"
git diff --check HEAD
git status --short --untracked-files=all
rg -n 'AsyncSession|SourceCRUD|session_factory|\.commit\(|\.rollback\(|FileStorage|FileParserFactory|SourceType|app\.db\.models' app/services/indexing/source_item_indexing.py
```

前端改动后在 `frontend/` 运行以下命令。已有 [Store 测试](../../frontend/tests/unit/console/source-store.test.ts) 覆盖常规暂停流程，部分回执和失败场景须另行核对。OpenAPI 结构应保持一致，结果条数和缺项语义须通过行为对照验证。

```powershell
pnpm test:run tests/unit/console/source-store.test.ts
pnpm typecheck
```

验收时分别记录已有测试、隔离环境人工对照和未验证项。Smoke 仅检查数据包。按 [AGENTS.md](../../AGENTS.md) 和本地适用规则执行，新增用例前先说明场景并取得确认，不放宽断言。P3.5 仅调整暂停的部分返回语义和前端 Store 的暂停状态校正。保持 API 数据结构、SSE、页面、数据库结构、解析器、索引算法和依赖不变，不触发未经授权的真实模型调用。

## 高优先级后续修复

**删除与领取竞争**单独安排在 P3.5 之后。[删除服务](../../backend/app/services/sources/source_item.py) 先在 Python 判断状态，再删除向量，随后由 [SourceCRUD](../../backend/app/crud/source.py) 按 ID 删除数据库行。若 worker 在检查后成功领取，删除流程仍可能清除其数据。仅给最后的 DELETE 增加条件无法保护此前已删除的向量。

后续单独设计删除与领取的互斥机制，在任何外部清理之前取得排他操作权，并明确向量、SQL、文件分步失败后的恢复方式。验收覆盖领取先成功时删除返回 409 且数据完整、删除先取得操作权时领取失败，以及清理中断后的重试。

## 检索后续优化（不纳入 P3.5）

- **引用元数据**。评估 Chat 按最终 Top K 批量补查的成本、权限与版本一致性。检索层保留排名和评测映射，Chat 负责引用快照。
- **调试信息**。如需对外开放，由 API 层定义独立响应模型、权限与脱敏规则，默认隐藏查询原文、扩展文本和内部标识。

## 后续阶段待确认

- **P4** Runtime 如何区分自行创建与借用的资源？最小公共接口需要哪些能力？
- **P5** 保留哪些 Web 与评测适配逻辑？采用哪组基线、容差和回归证据验收？

进入每个阶段时，先结合最新代码确认该阶段的细节。范围或边界改变时更新本文件，执行结果记录在进度文件中。
