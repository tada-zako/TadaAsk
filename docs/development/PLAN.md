# TadaAsk 后端架构升级计划

当前实施入口是 [P3 索引构建](#p3-实施计划)。换会话时先看 [PROGRESS.md 的交接步骤](PROGRESS.md#下一会话从这里开始)，再读[关键决策及理由](#关键决策及理由)。[P2 已交付](PROGRESS.md#p2-已交付)，P4–P5 细节留到各阶段设计时确定。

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
| P4 组装 `RAGRuntime`，P5 再统一接入                        | 先用 P2、P3 验证读写接口，避免提前把旧 Service 的依赖固化到 Runtime。P2 允许 Web 和评测分别装配同一检索器，资源生命周期仍沿用 P1。                                   |

若要调整上述边界，记录触发变更的源码或验证结果、影响的调用方及新的验收方式。后续阶段仍需决定的问题见[后续阶段待确认](#后续阶段待确认)。

## 实施阶段

| 阶段                | 主要任务                                                                                                         | 验收方向                                                                                 |
| ------------------- | ---------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------- |
| P1 配置与资源实例化 | 消除全局 Settings、数据库引擎和会话工厂，统一资源生命周期。                                                      | 同一进程内两套工作区能独立初始化、读写和关闭，异常退出时释放已创建的资源。               |
| P2 抽离混合检索     | 将混合检索、查询扩展、融合排序、重排及相关数据结构归入 RAG。上层负责授权范围和多轮问题改写。                     | 给定同一问题、来源范围、配置和可控模型输出，独立检索与原链路的命中、顺序及降级行为一致。 |
| P3 抽离索引构建     | 将分块、分词、嵌入、索引写入与重建归入 RAG。底层报告阶段、数量和安全中断点，Service 管理业务状态、百分比和事件。 | 能从已解析文档独立建索引。Web 的暂停、恢复、失败重试与进度语义保持一致。                 |
| P4 建立 RAGRuntime  | 在 `app/rag/` 提供统一入口，集中组装 P2、P3 的组件，明确与 `AppResources` 的资源所有权。                         | 独立脚本能完成索引与检索，复用外部资源时不会重复创建或提前关闭。                         |
| P5 迁移调用方与回归 | Web 和 Benchmark 接入同一入口，移除重复装配及临时适配。                                                          | Web 契约、引用与任务流程正常。Benchmark 在可比条件下无未解释的行为变化。                 |

## 迁移约束与主要风险

- **权限范围**。保留管理员与访客的来源筛选差异。全文检索和向量检索都只能访问获准且已完成索引的条目，空范围不能退化为全库搜索。
- **写入一致性**。SQLite 与 Chroma 分步写入。中断或失败时不得将部分索引标为完成，重试需清理旧记录。保留复用解析内容、重新建索引的恢复语义，不承诺按 Chunk 续建。
- **资源隔离**。不依赖修改进程环境变量或特定导入顺序。并发任务不共享同一个数据库会话，后台任务结束后再释放其依赖。
- **回归可比性**。保留检索算法、默认参数、数据库结构和外部 API。对照实验固定语料、模型和参数，使用独立结果目录。涉及切分或索引变更时重建隔离索引，避免旧检查点掩盖变化。

各阶段保持应用可运行，优先验证受影响的现有测试。执行约定见 [AGENTS.md](../../AGENTS.md)。涉及外部模型或付费服务须单独授权。

## P3 实施计划

基线为 `main@d28beb24`（PR #20 已合并）。本节路径相对 `backend/`。从[实施步骤](#p37-实施步骤)开始，按[验收与验证](#p38-验收与验证)收尾。

**交付目标**是让调用方只凭已解析文档、已存在的索引目标和显式注入的组件就能重建单篇文档的索引。调用方可以观察进度、在安全边界中断，并用 P2 的 `HybridSearch` 检索已发布的结果。索引器无需 FastAPI、聊天、业务会话、ORM 对象或任务管理器。

### P3.1 边界与依赖

当前 `app/services/indexing/chunk_index_writer.py` 接收 `Source`、`SourceItem`、`SourceCRUD`，直接提交业务会话并产出 `RAGSyncEvent`。迁移以 [SourceItemIndexingService](../../backend/app/services/indexing/source_item_indexing.py) **提交解析内容之后、提交完成状态之前** 的工作为界。

```mermaid
flowchart TD
    Web["Web / RAGJobManager"] --> Service["SourceItemIndexingService"]
    Bench["TadaAskRuntime._materialize_index"] --> Service
    Service --> Biz["SourceCRUD · 领取、解析缓存、暂停、终态"]
    Service -->|IndexTarget + ParsedDocument + checkpoint| Core["DocumentIndexer.index"]
    Script["独立调用方"] --> Core
    Core --> Split["TextSplitter / tokenize_for_index / EmbeddingProvider"]
    Core --> Store["IndexStore · 查询旧 ID、清理、批量插入"]
    SQLite["SQLiteIndexStore"] -. 实现 .-> Store
    SQLite --> DB["DocumentChunk + FTS5 触发器"]
    Core --> Vector["VectorDatabase · 按集合删除和添加"]
    Core -->|IndexProgress| Service
    Service --> Events["RAGSyncEvent / 计数 / 任务广播"]
```

| 目标文件                                        | 单一职责                                                                                                                                                  |
| ----------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `app/rag/indexing/models.py`                    | 定义目标、进度阶段、进度与待写片段。复用 [ParsedDocument 和 ParsedSection](../../backend/app/ingestion/models.py)，不再复制解析模型。                     |
| `app/rag/indexing/store.py`                     | 定义关系库侧的 `IndexStore` 协议。向量操作沿用已有 [VectorDatabase](../../backend/app/rag/chromadb.py)。                                                  |
| `app/rag/indexing/indexer.py`                   | `DocumentIndexer` 编排分块、重建、分批处理和双存储写入，保留 UUID、章节和页码计算。只输出通用进度。                                                       |
| `app/rag/storage/sqlite_index.py`               | `SQLiteIndexStore` 负责短会话、列映射和事务。与 [SQLiteSearchReader](../../backend/app/rag/storage/sqlite_search.py) 共享工作区的会话工厂，各自管理会话。 |
| `app/services/indexing/source_item_indexing.py` | 保留领取、材料准备、解析结果持久化、状态、暂停恢复、进度转换、并发与汇总。每个 worker 调用同一个无请求状态的索引器。                                      |

`app/rag/indexing/__init__.py` 导出 `DocumentIndexer`、`IndexTarget`、`IndexStage`、`IndexProgress`、`IndexStore`、`IndexChunk`。`app/rag/storage/__init__.py` 在原有导出上增加 `SQLiteIndexStore`。内部从定义模块导入。保留 `app/rag/__init__.py` 的现有导出，不新增运行时、注册中心或工厂层。

**接口归属**。沿用 P2 的分工，由使用方定义协议，SQLite 实现放在 `app/rag/storage/`。[TextSplitter](../../backend/app/rag/text_splitter.py)、[EmbeddingProvider](../../backend/app/rag/embedding.py) 和 `VectorDatabase` 已是 Protocol。`IndexStore` 只隔离三项关系库操作及会话边界，保持独立文件，不新增全局 `repository/` 或通用 CRUD 基类。

### P3.2 输入、进度与写入模型

```python
from dataclasses import dataclass
from enum import StrEnum


@dataclass(frozen=True, kw_only=True)
class IndexTarget:
    source_item_id: int
    collection_name: str
    filename: str | None = None
    origin_url: str | None = None


class IndexStage(StrEnum):
    SPLITTING = "splitting"
    PREPARING = "preparing"
    BATCH_WRITTEN = "batch_written"


@dataclass(frozen=True, kw_only=True)
class IndexProgress:
    stage: IndexStage
    total_batches: int | None = None
    completed_batches: int = 0


@dataclass(frozen=True, kw_only=True)
class IndexChunk:
    vector_id: str
    chunk_index: int
    chunk_hash: str
    content: str
    tokens: str
    pos: int
    page_number: int | None = None
    section_header: str | None = None
    metadata: dict[str, str | int | None] | None = None
```

- **目标**由可信调用方从同一工作区的 `source_item.id`、`source.collection_name`、`source_item.filename`、`source_item.origin_url` 一次性提取。前两项分别用于外键及向量过滤、选定集合。后两项用于按扩展名切分和生成章节元数据。无需来源 UID、业务状态、文件路径或文件内容键。
- **前置条件**是条目已提交、集合已创建、条目处于不可检索状态且调用方持有该条目的独占写入权。独立调用者同样负责这些条件以及最终发布。索引器不创建来源、不检查用户权限、不更新 `SourceItem`。不同条目可并发，同一条目不得并行重建。
- **片段**只承载单次写入所需的数据。条目 ID 在批次级传入，向量数组单独保留至当批写完。复用 [TextChunk](../../backend/app/rag/text_splitter.py) 的正文和位置，避免在进度中传正文、向量或 ORM 实例。
- **进度**只报告阶段与批次。`SPLITTING` 时 `total_batches=None`、`completed_batches=0`。`PREPARING` 时总批数已知，完成数仍为 0。每次 `BATCH_WRITTEN` 表示两种存储都已写完该批，完成数从 1 递增至总批数。每次生成新对象。空文档在准备阶段总批数为 0，不产生批次事件。
- **成功条件**是迭代器正常耗尽，再由调用方提交业务终态。最后一次进度不能代替发布确认。片段数通过分块日志、嵌入输入及实际落库行数核对，Web 与 Benchmark 均不从进度推断片段数。

### P3.3 读取旧索引与写入新片段

```python
class IndexStore(Protocol):
    async def list_vector_ids(self, *, source_item_id: int) -> list[str]: ...

    async def delete_chunks(self, *, source_item_id: int) -> None: ...

    async def insert_chunks(
        self, *, source_item_id: int, chunks: Sequence[IndexChunk],
    ) -> None: ...


@dataclass(frozen=True, kw_only=True)
class SQLiteIndexStore:
    session_factory: async_sessionmaker[AsyncSession]

    async def list_vector_ids(self, *, source_item_id: int) -> list[str]:
        async with self.session_factory() as session:
            stmt = select(DocumentChunk.vector_id).where(
                DocumentChunk.source_item_id == source_item_id
            )
            return list(await session.scalars(stmt))

    async def delete_chunks(self, *, source_item_id: int) -> None:
        async with self.session_factory.begin() as session:
            await session.execute(delete(DocumentChunk).where(
                DocumentChunk.source_item_id == source_item_id
            ))

    async def insert_chunks(
        self, *, source_item_id: int, chunks: Sequence[IndexChunk],
    ) -> None:
        if not chunks:
            return
        rows = [_chunk_values(source_item_id, chunk) for chunk in chunks]
        async with self.session_factory.begin() as session:
            await session.execute(insert(DocumentChunk), rows)
```

`_chunk_values(source_item_id: int, chunk: IndexChunk) -> dict[str, object]` 在适配器内显式映射到 [DocumentChunk](../../backend/app/db/models.py)。批量写入沿用现有 ORM 的缺省值及可空列语义。

| 数据来源                               | 写入列                                                                    |
| -------------------------------------- | ------------------------------------------------------------------------- |
| 批次参数                               | `source_item_id`                                                          |
| 片段同名字段                           | `vector_id`、`chunk_index`、`chunk_hash`、`page_number`、`section_header` |
| `content`、`tokens`、`pos`、`metadata` | 依次写入 `chunk_content`、`chunk_tokens`、`chunk_pos`、`metadata_json`    |
| 数据库生成                             | `id`、`created_at` 由数据库填充，重建后不保证主键不变                     |

读方法在返回前取完普通值并关闭会话。每次删除或批量插入分别使用 `async_sessionmaker.begin()`，正常退出后已提交，异常时回滚本次事务并向上传播。禁止提交调用方会话或跨切分、分词、嵌入、向量 I/O、检查点和 `yield` 持有事务。

[FTS5 触发器](../../backend/app/db/fts.py) 随 `document_chunks` 插入和删除更新全文索引。继续由 P1 在工作区初始化时建立触发器，索引器只生成 `chunk_tokens`。不另调 `index_document`、`remove_document` 或全库重建。

[SourceCRUD](../../backend/app/crud/source.py) 的 `list_vector_ids_by_source_item_id` 仍被[来源项删除](../../backend/app/services/sources/source_item.py)和[网页清理](../../backend/app/services/sources/web_crawl.py)使用，保留其调用方事务语义。索引适配器自行执行同一条按条目过滤的简单查询，避免将业务 CRUD 或外部会话传入索引流程。

### P3.4 单文档执行链路

`DocumentIndexer` 的五个依赖都由入口提供。注入绑定方法 `fts_provider.tokenize_for_index` 即可复用同一分词规则，避免让索引模块依赖包含 SQL 会话的 FTS 查询接口。沿用异步迭代和可选异步检查点，调用方按自己的任务模型决定如何中断。

```python
from collections.abc import AsyncIterator, Awaitable, Callable

Checkpoint = Callable[[], Awaitable[None]]
EMBEDDING_BATCH_SIZE = 50
RAG_NAMESPACE = uuid.UUID("2fbcbf86-2bb8-4c0c-92b7-c8a4840dbff4")


def generate_vector_id(source_item_id: int, chunk_index: int) -> str:
    return str(uuid.uuid5(RAG_NAMESPACE, f"{source_item_id}_{chunk_index}"))


@dataclass(frozen=True, kw_only=True)
class DocumentIndexer:
    store: IndexStore
    vector_db: VectorDatabase
    text_splitter: TextSplitter
    embedding: EmbeddingProvider
    tokenize_for_index: Callable[[str], str]

    async def index(
        self, *, target: IndexTarget, document: ParsedDocument,
        checkpoint: Checkpoint | None = None,
    ) -> AsyncIterator[IndexProgress]:
        yield IndexProgress(stage=IndexStage.SPLITTING)
        chunks = await self.text_splitter.split_text(
            text=document.text, file_path=target.filename or "",
        )

        size = EMBEDDING_BATCH_SIZE
        total = len(chunks)
        batches = (total + size - 1) // size
        yield IndexProgress(stage=IndexStage.PREPARING, total_batches=batches)
        # 消费方处理准备事件期间也可能请求暂停，空文档同样要检查
        if checkpoint is not None:
            await checkpoint()
        await self._clear_previous(target)
        for batch_no, start in enumerate(range(0, total, size), start=1):
            if checkpoint is not None:
                await checkpoint()
            batch = chunks[start:start + size]
            await self._write_batch(target, document, batch, start)
            yield IndexProgress(
                stage=IndexStage.BATCH_WRITTEN,
                completed_batches=batch_no, total_batches=batches,
            )

    async def _clear_previous(self, target: IndexTarget) -> None:
        old_ids = await self.store.list_vector_ids(source_item_id=target.source_item_id)
        if old_ids:
            await _run_vector_write(
                self.vector_db.delete_data_from_collection,
                collection_name=target.collection_name, ids=old_ids,
            )
        await self.store.delete_chunks(source_item_id=target.source_item_id)

    async def _write_batch(
        self, target: IndexTarget, document: ParsedDocument,
        batch: list[TextChunk], start: int,
    ) -> None: ...
```

**重建顺序**。发出 `PREPARING` 只表示已完成切分。消费方恢复迭代后先检查暂停，通过后才允许读取旧 ID、删除旧向量及删除 SQL 行。将原分块后检查点移到此处，不重复检查。删除与添加向量均使用 P3.5 的 `_run_vector_write`。空文档也遵循同一顺序，未暂停时清空旧索引、保留警告，跳过分词和嵌入后正常结束。

**每批顺序**固定如下。批次之间串行，文档之间沿用上层并发控制。

1. 按分块顺序取 `texts = [chunk.content for chunk in batch]`。整批在一次 `asyncio.to_thread` 内对每段调用 `tokenize_for_index`。再用 `asyncio.to_thread(self.embedding.embed_documents, texts)` 嵌入整批。保留 Provider 返回顺序，在写入前确认嵌入条数与片段数一致，异常直接中止，禁止静默截断。
2. 每段按 `chunk_index = start + offset` 从 0 连续编号。使用上面的 UUIDv5 和现有 `calculate_text_hash(chunk.content)` 各生成一次向量 ID 和正文哈希。保持原文、分词串、`chunk.pos` 和分块顺序。索引重建不改变分块策略、向量模型、哈希算法或去重规则。
3. 沿用原章节顺序，扫描到 `section.start > chunk.pos` 时停止，取此前最后一个章节，忽略 `section.end`。命中时写 `section_header=section.header` 和 `{"anchor": section.anchor, "section_level": section.level, "origin_url": target.origin_url}`，保留空值键。无匹配时两项均为 `None`。页码独立取 `page_boundaries` 中首个满足 `start <= chunk.pos < end` 的区间序号，从 1 开始，无匹配为 `None`。
4. 调用 `await store.insert_chunks(source_item_id=target.source_item_id, chunks=rows)`。提交成功后调用 `await _run_vector_write(self.vector_db.add_data_to_collection, ...)`。传同一集合、`ids=[row.vector_id for row in rows]`、对应的 `embeddings` 和逐行的 `{"source_item_id": target.source_item_id, "chunk_index": row.chunk_index}`。保持 `add` 语义，禁止以覆盖写入掩盖旧索引清理失败。
5. 两边都写完才产生 `BATCH_WRITTEN`。不在删除向量与删除 SQL 行之间、提交 SQL 与添加向量之间插入检查点或进度通知。所有循环变量和进度均在单次调用内，索引器不缓存上次文档、会话或回调。

### P3.5 暂停、失败与可见性

**可见性由条目状态控制**。SQLite 和向量库没有共同事务。先删旧向量再删旧行、先写新行再写新向量，让 SQL 行始终能提供重试清理所需的 ID。重建期间沿用 Web 来源筛选和 P2 详情读取的 `COMPLETED` 限制。索引器写完最后一批只表示数据已落库，只有上层成功发布后才可检索。该设计不能保证重建期间旧版本持续可用。

| 中断或失败位置                          | 保留的数据与下一步                                                                                                 |
| --------------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| 解析、分块失败，或消费 `PREPARING` 后检查到暂停 | 尚未开始清理旧索引，空文档同样保留旧数据。已提交的解析内容保留，重试时重新分块。 |
| 删除旧向量失败                          | 不删除 SQL 行。下次仍能按完整 ID 列表清理，包括可能已经删除的 ID。                                                 |
| 向量删除成功，SQL 清理失败 | 回滚该删除事务并保留旧行。重试时仍按 SQL 记录提交原 ID 列表，集合内已不存在的 ID 不影响其余删除。 |
| 分词、嵌入或本批 SQL 写入失败           | 不写本批向量。回滚未提交的本批写入，前面成功的批次保持不可见。                                                     |
| 本批 SQL 已提交，向量失败或只写了一部分 | 保留完整 SQL 行和向量 ID，不报告本批成功。下次通过同一清理流程删除所有已知 ID 和行，再从第 0 片重建。              |
| 批前暂停、末批后暂停或发布失败          | 已提交部分或全部索引仍不可见。暂停后的恢复复用 `DocumentContent`，重新切分并清理重建。禁止把进度计数当作续写游标。 |

**向量删除的边界**。用项目锁定的 Chroma 1.5.9 通过 [ChromaDB](../../backend/app/rag/chromadb.py) 的删除方法连接内存客户端，与 [FakeVectorDatabase](../../backend/tests/helpers.py) 对照。核验使用本地 Rust API，未运行持久化目录的故障恢复实验。

| 操作 | Chroma 1.5.9 | Fake |
| --- | --- | --- |
| 集合存在，跨请求重复删除同一 ID，或同时删除存在和缺失的不同 ID | 正常，删除仍存在的记录 | 同左 |
| 同一请求包含重复 ID | `DuplicateIDError` | 正常 |
| 集合不存在 | `NotFoundError` | 正常 |

依赖 `DocumentChunk.vector_id` 唯一约束取得无重复的 ID 列表，空列表跳过向量删除。重试无需先探测每个 ID 是否存在。保留集合、连接及非法输入异常，不修改向量层或 Fake 来掩盖差异。禁止在异常处理器中删除映射行或整集合，不自动补写或按批重试。历史孤立向量不在 P3 修复。

**协作暂停**。核心只在消费 `PREPARING` 后且清理前、每批开始前执行可选的 `await checkpoint()`，原样传播异常。回调存在时共检查 `1 + total_batches` 次。Service 保留领取后、读取本地文件后且解析前、解析内容提交后和索引迭代结束后的独立检查。最后一次检查覆盖末批及空文档清理期间才到达的暂停。已开始的清理或批次先完成，再响应协作暂停。

**任务取消与退出**。SSE 断开只注销订阅，后台任务仍由 [RAGJobManager](../../backend/app/services/jobs/rag_job_manager.py) 管理。[Python 3.13 的 shield](https://docs.python.org/3.13/library/asyncio-task.html#shielding-from-cancellation) 保护内部任务免受等待者取消的传播，外层仍会立即收到 `CancelledError`。在 `indexer.py` 使用同一私有函数保护每次已经启动的向量删除和添加，保留任务强引用。只等待当前操作收尾，不重启写入，不保护整个清理流程或批次。

```python
async def _run_vector_write(operation: Callable[..., object], **kwargs: object) -> None:
    task = asyncio.create_task(asyncio.to_thread(operation, **kwargs))
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                # 外层再次取消时仍等待同一个任务
                continue
            except Exception:
                # 内部异常在下面统一取出
                break
        if not task.cancelled():
            error = task.exception()
            if error is not None:
                logger.opt(exception=error).error("Vector write failed during cancellation")
        raise
```

未取消时直接传播写入异常。外层取消与写入失败同时发生时记录内部异常，再向上传播原取消。取消删除时保留 SQL 行，取消添加时保留本批已提交的映射，不发批次成功或条目终态，不启动后续写入。Service 不将取消转换为 `ITEM_FAILED`。保留 worker 收尾、Job 退出、释放 P1 资源的顺序。该保证依赖调用方等待 worker 退出，不能强停阻塞线程，也不能覆盖进程强杀。独立调用者提前结束时关闭迭代器，自行管理未发布目标。

**恢复限制**。正常暂停会记录 `PAUSED`。Job 被强制取消或进程退出时，条目仍可能停留在 `PROCESSING` 或 `PAUSE_REQUESTED`，现有领取条件无法自动重试。P3 不给这些条目自动解锁，以免另一进程仍在写入。后续若要支持崩溃恢复，需先解决写入归属和过期判定。

### P3.6 Service、Web 与 Benchmark 接入

#### 构造与装配

```python
class SourceItemIndexingService:
    def __init__(
        self, *, session_factory: async_sessionmaker[AsyncSession],
        file_storage: FileStorage, file_parser_factory: FileParserFactory,
        indexer: DocumentIndexer,
    ) -> None:
        self.session_factory = session_factory
        self.file_storage = file_storage
        self.file_parser_factory = file_parser_factory
        self.indexer = indexer


# 在各入口已有组件就绪后装配
indexer = DocumentIndexer(
    store=SQLiteIndexStore(session_factory=session_factory),
    vector_db=vector_db,
    text_splitter=text_splitter,
    embedding=embedding,
    tokenize_for_index=fts_provider.tokenize_for_index,
)
indexing_service = SourceItemIndexingService(
    session_factory=session_factory,
    file_storage=file_storage,
    file_parser_factory=file_parser_factory,
    indexer=indexer,
)
```

| 调用方                                                                                 | 迁移约定                                                                                                                                                                                                         |
| -------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [Web 入口](../../backend/app/main.py) 的 `_initialize_services`                        | 使用原来的 `session_factory`、`vector_db`、`text_splitter`、`embedding_provider`、`fts_search_provider`。与检索器共用已创建的模型和工作区，保留 `app.state.source_item_indexing_service`、路由依赖及原有状态键。 |
| [Benchmark](../../backend/benchmarks/rag/runner/tadaask.py) 的 `TadaAskRuntime._build` | 使用该工作区的 `async_session`、`vector_db`、`text_splitter`、`embedding`、`fts_provider`，继续通过 Service 处理上传后的文档。保留 `_materialize_index` 的来源创建、文件上传，按下文核实全部完成后再写清单。保留 `index.json` 格式。 |
| [测试夹具](../../backend/tests/conftest.py) 的 `runtime_overrides`                     | 使用夹具的会话工厂、Fake 切分器、向量库、嵌入模型和已有 FTS Provider。保留覆盖字典键，避免复用生产对象。                                                                                                         |

Benchmark 仍通过 Service 建立条目、解析文件并发布状态。P3 独立调用契约由 P3.8 直接验证，不在评测适配器复制上述业务流程。P4 再统一组装，P5 再处理 Benchmark 对上传服务、FastAPI 和业务事件的依赖。

#### Benchmark 新建清单的条件

只在 `TadaAskRuntime._materialize_index` 新建索引时核对最终 `SYNC_COMPLETE` 的计数。跳过或暂停可能使 `failed == 0`，此时也不能发布不完整的索引。沿用现有 `RuntimeError` 失败路径和重建工作区提示，错误消息报告期望数和实际计数，避免显示“0 个失败”却无法继续。

```python
# 沿用原有来源创建与文件上传，省略 index 字典的组装
final_counters = None
async for event in self._indexing_service.ingest_source_items(
    source_uid=str(source_ref["uid"]),
    source_item_uids=[str(item["uid"]) for item in item_by_document.values()],
):
    if event.event == RAGSyncEventType.SYNC_COMPLETE:
        final_counters = event.counters

expected = len(documents)
if (
    final_counters is None
    or final_counters.completed != expected
    or final_counters.failed
    or final_counters.paused
    or final_counters.skipped
):
    raise RuntimeError(
        f"benchmark document indexing incomplete: expected={expected}, "
        f"counters={final_counters}. Rebuild the workspace before retrying"
    )
# 仅通过检查后按原格式写入 index.json
```

沿用函数内局部导入，从 `app.core.constants` 取得 `RAGSyncEventType`。不改变已有 `index.json` 的复用路径、文档映射、数据集、检查点、计分或模型预算。

#### 单条记录的状态与事务

保留 `ingest_source_items`、`resume_source_items`、`request_pause_ingest` 的参数和返回类型。删除 `_new_document_index_service`，不再按 worker 创建持有 `SourceCRUD` 的写入器。业务会话只处理业务对象，绝不传给索引器。

1. `_resolve_source_and_item` 继续通过条件 UPDATE 领取。普通索引允许 `PENDING / PAUSED / FAILED`，显式恢复仅允许 `PAUSED`，成功转为 `PROCESSING` 并提交。已有条目未领到时发送 `ITEM_SKIPPED`，不得进入索引或覆盖其他 worker 的状态。将 `claimed_item_id: int | None` 初始设为 `None`，只有本 worker 成功领取且提交后才赋值，回滚后仍可用此普通值定位条目。
2. 复用 `_ensure_parsed_document`。有缓存时恢复正文、章节与页边界。无缓存的本地文件仍由 FileStorage 和 FileParserFactory 处理，写入 `DocumentContent`。其他来源缺少预处理内容时沿用原错误。提交解析结果，提取普通值，确保索引阶段业务会话无活动事务。P1 的会话工厂已设置 `expire_on_commit=False`。
3. 解析结果提交后移交索引，循环内只映射进度。正常耗尽后检查暂停，再调用 `SourceCRUD.try_complete_source_item(*, source_item_id: int) -> bool`。该异步方法只将指定 ID 且仍为 `PROCESSING` 的行改为 `COMPLETED`，返回 `rowcount == 1`。只有更新命中且事务提交成功才发 `ITEM_COMPLETED`。若完成先提交，原暂停 UPDATE 的状态条件会阻止回退。
4. 条件更新未命中时放弃写入权，结束原事务，通过独立会话复核最新状态。复用检查点中的读状态与处理暂停逻辑，不抛通用冲突异常。若条目已经由其他操作改变，发送 `ITEM_SKIPPED` 并立即返回，不再调用失败更新。
5. 普通异常先回滚业务会话尚未提交的工作。只有本 worker 仍持有 `claimed_item_id` 时才尝试 `await source_crud.try_fail_source_item(source_item_id=claimed_item_id)`。该方法仅将 `PROCESSING` 或 `PAUSE_REQUESTED` 条目更新为 `FAILED`，同样返回布尔值并由 Service 提交。失败写入再次出错时回滚并记录 `error_id`。暂停与取消单独处理。

在 Service 内提取 `async def _read_status_or_pause(self, *, source_item_id: int) -> SourceItemProcessStatus`。用独立新会话读当前条目，缺失时沿用读取失败路径。观察到 `PAUSE_REQUESTED` 时按 ID 和该状态做条件更新，成功提交 `PAUSED` 并退出会话后抛 `DocumentPausedException`。若暂停更新未命中，结束该事务后重新读取实际状态，不覆盖并发变更。其他状态直接返回。`_pause_checkpoint` 调用此方法并丢弃正常返回值，保持 `Checkpoint` 的返回类型为 `None`。完成冲突分支直接使用返回的状态。

```python
# _process_single_document 中，解析结果已提交，省略前后业务事件及异常处理
target = IndexTarget(
    source_item_id=source_item.id, collection_name=source.collection_name,
    filename=source_item.filename, origin_url=source_item.origin_url,
)
await self._pause_checkpoint(source_item_id=target.source_item_id)
async for progress in self.indexer.index(
    target=target, document=parsed_doc,
    checkpoint=lambda: self._pause_checkpoint(source_item_id=target.source_item_id),
):
    yield _to_index_event(
        progress, source_uid=source_uid, source_item_uid=source_item_uid,
    )
await self._pause_checkpoint(source_item_id=target.source_item_id)
completed = await source_crud.try_complete_source_item(
    source_item_id=target.source_item_id,
)
if not completed:
    # 先撤销本 worker 的写入权，再结束事务并从独立会话取最新状态
    claimed_item_id = None
    await session.rollback()
    actual = await self._read_status_or_pause(source_item_id=target.source_item_id)
    yield RAGSyncEvent(
        event=RAGSyncEventType.ITEM_SKIPPED,
        source_uid=source_uid, source_item_uid=source_item_uid,
        source_item_status=actual, ingest_stage=IngestStage.SKIPPED,
        message=f"Document skipped due to status: {actual}",
    )
    return

await session.commit()
claimed_item_id = None
# 此处才发送 ITEM_COMPLETED
```

#### 条目终态与事件

[前端事件处理](../../frontend/src/console/composables/sources/useSourceItemsRuntime.ts) 会依据 `source_item_status` 更新条目。事件表示本次处理结果，状态字段只携带能确认的数据库状态。每个正常退出或普通异常结束的 worker 仅发一次条目终态事件。

| 条件 | 事件与条目状态 | 汇总变化 |
| --- | --- | --- |
| 本次完成更新已提交 | `ITEM_COMPLETED`，`COMPLETED` | `completed`、`indexed` 各加 1 |
| 本次确认暂停并提交，捕获 `DocumentPausedException` | `ITEM_PAUSED`，`PAUSED` | `paused` 加 1 |
| 领取未命中或完成更新未命中，复核得到其他实际状态 | `ITEM_SKIPPED`，携带读取到的状态，包括其他操作已经提交的 `PAUSED` 或 `COMPLETED`。不带失败信息 | 仅 `skipped` 加 1 |
| 本次索引确实失败且失败更新已提交 | `ITEM_FAILED`，`FAILED`，附原有错误消息与 `error_id` | `failed` 加 1 |
| 条目缺失、数据库异常导致状态未知，或真实处理异常后失败更新未命中或未提交 | `ITEM_FAILED`，`source_item_status=None`，附 `error_id`，禁止伪造 `FAILED` 或继续覆写 | `failed` 加 1 |
| Job 或 worker 取消 | 传播 `CancelledError`，不发条目终态 | 不增加上述计数 |

#### 进度事件契约

在 Service 文件内定义同步函数 `_to_index_event(progress: IndexProgress, *, source_uid: str, source_item_uid: str) -> RAGSyncEvent`。下表中前三行都为 `ITEM_PROGRESS`，填充两个业务 UID 和 `source_item_status=PROCESSING`，不把通用对象直接交给 SSE。

| 核心阶段或业务时点              | Web 阶段及进度                                           | 保留消息                               |
| ------------------------------- | -------------------------------------------------------- | -------------------------------------- |
| `SPLITTING`                     | `SPLITTING`，0.3                                         | `Splitting document into chunks`       |
| `PREPARING`，清旧索引前         | `PROCESSING_CHUNKS`，0.5                                 | `Processing document chunks`           |
| `BATCH_WRITTEN`，`i=completed_batches`，`n=total_batches` | `PROCESSING_CHUNKS`，`0.5 + i / n * 0.4`，仅此阶段计算比例，`n > 0` | `Processed chunk batch {i}/{n}`        |
| 由 Service 在索引前发送         | `LOADING`，0.01。仅无缓存时另发 `PARSING`，0.15          | `Loading document`、`Parsing document` |
| 完成状态已提交                  | `ITEM_COMPLETED`，`COMPLETED`，1.0                       | `Document ingest completed`            |

空文档不产生批次事件。保留 `SYNC_START`、`SYNC_COMPLETE`、每次任务最多 5 个 worker、队列和 `WorkerDone` 汇总。`WorkerDone` 只用于回收 worker，成功数和其他计数完全由上表事件决定。不同条目允许交错，同一条目事件必须有序。任务运行结束与条目全部成功分别检查。

### P3.7 实施步骤

各步完成后保持可运行，优先验证本步受影响的已有测试。可按以下边界组织改动，Git 提交、推送和新建 PR 均需用户授权。

1. **固定基线**。在根目录读 `AGENTS.md` 和适用本地规则，核对 `git status -sb --untracked-files=all`、`git log -3 --oneline --decorate`。收到实施指令后从包含 PR #20 的主线创建 `codex/refactor-rag-indexing`，若已有工作分支则先核对并接续。按 P3.8 保存 P3 专用快照，记录提交和回归结果。复查旧写入器、三个装配点和下列 CRUD 使用方。
2. **先建通用能力**。按 P3.2–P3.5 新建 `app/rag/indexing/{__init__,models,store,indexer}.py` 和 `app/rag/storage/sqlite_index.py`，更新存储包导出。实现批次进度、清理前检查点、批前检查点和两种向量写操作共用的取消收尾。保留旧入口用于对照，先把下方现有写入用例迁到独立索引器，执行 P3.8 的独立调用验证。
3. **切换单篇索引与三处装配**。按 P3.5–P3.6 修改 `app/services/indexing/source_item_indexing.py`、`app/crud/source.py`、`app/main.py`、`benchmarks/rag/runner/tadaask.py`、`tests/conftest.py`。同步调整 `tests/unit/test_indexing.py` 中两个 Service 构造点。实现复核暂停与状态冲突、失败更新和事件计数，在 `_materialize_index` 写入清单前校验全部完成。保留对照用的旧实现直至调用方切换完毕。
4. **清除旧写入路径**。删除 `app/services/indexing/chunk_index_writer.py` 并从同包 `__init__.py` 移除旧导出。确认无其他调用方后删除 `SourceCRUD.bulk_insert_document_chunks`、`delete_document_chunks_by_source_item_id`、`app/db/schemas.py` 中的 `DocumentChunkInternal` 及失效导入。保留共享的向量 ID 查询、`DocumentChunkBase`、`DocumentChunkRead` 和业务状态方法。
5. **联调与交接**。核对 [API 入口](../../backend/app/api/admin/endpoints/source.py)、[SSE 订阅](../../backend/app/api/admin/endpoints/source_sse.py)、Job、来源删除、网页清理、P2 检索与评测适配器。执行 P3.8 的收尾命令，更新 [PROGRESS.md](PROGRESS.md) 的分支、提交、验证证据与未验证项。到此停止，P4 另行设计。

**测试迁移的两个陷阱**

- 将 [test_indexing.py](../../backend/tests/unit/test_indexing.py) 中的 `test_chunk_writer_persists_sections_pages_vectors_and_replaces_old_index` 迁为独立调用契约用例。引入已有的 `session_factory` 夹具，创建来源和条目后先 `commit`，否则独立会话可能看不到外键目标或被锁住。用 `SQLiteIndexStore` 和已有 Fake 组件装配 `DocumentIndexer`，两轮都直接消费 `indexer.index(target=target, document=document)`。每轮以新会话读取，保留原三次进度、UUIDv5、页码、章节、元数据和旧向量清理断言。用阶段及批次对照原进度，从 `app.rag.indexing.indexer` 导入 ID 生成函数。
- [test_source_services.py](../../backend/tests/unit/test_source_services.py) 用旧批量插入方法准备删除样本。改用同一夹具会话 `db_session.add(DocumentChunk(...))` 并按原位置提交，保留原 `vector-1`、所有必填列、文件及删除计数断言。避免为了准备一条记录执行整条索引流程。

### P3.8 验收与验证

**必须满足的条件**

- [ ] 在 P3 内完成下方独立调用验证并保留证据。直接用 `DocumentIndexer.index` 重建，再接 P2 的 `HybridSearch`，不得用经由 Service 的 Web 或 Benchmark 结果替代。核心不导入 API、业务 Service、CRUD、数据库模型、SQLAlchemy、任务管理、Benchmark 或具体存储实现。索引器不提交外部会话、不关闭共享依赖。
- [ ] 同输入、相同条目 ID、同一套可控 Provider 下，对照新旧片段字段、FTS 命中、向量 ID 与元数据、嵌入顺序和文件名传递。除自动生成的行 ID 和时间外一致。重建后不存在旧尾部向量或旧 FTS 命中。
- [ ] 非完成状态下 P2 不返回详情。只有全量写完且完成状态提交后才发布。失败、暂停和重试符合 P3.5，两个工作区及不同 worker 的数据和进度互不污染。
- [ ] `IndexProgress` 只有阶段和两个批次字段。空文档在清理前也检查暂停。向量增删均等待已启动的操作退出后再传播取消，无后续写入或虚假终态。
- [ ] 公开 OpenAPI、SSE 格式、Web 百分比、Chat 引用与检索行为保持兼容。按 P3.6 复核冲突只计跳过，未知状态不写成 `FAILED`。Benchmark 新建工作区必须全部完成后才写 `index.json`，原有清单格式、复用、来源映射、预算和计分不变。

**对照场景**。优先使用 [既有 Fake 组件](../../backend/tests/helpers.py)、临时文件 SQLite、FTS5 触发器和隔离集合。旧版与新版分开准备相同目标，禁止对生产工作区执行清理或重建。已有回归未覆盖的场景可用离线人工对照，记录证据与缺口。未验证的必验项不得勾选通过。

| 场景                 | 预期结果                                                                                                                                                                                               |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 分页与章节           | 复用现有 `abcdefghi`、每块 6 字符的样例。位置 0 和 6 分别对应第一页 First、第二页 Second。无章节时元数据为 `None`，有章节时锚点可被 P2 详情取回。                                                      |
| 批量与进度 | 51 段时，按 `(completed_batches, total_batches)` 依次为 `(0, None)`、`(0, 2)`、`(1, 2)`、`(2, 2)`。对应 Web 进度 0.3、0.5、0.7、0.9，发布后才有 1.0。检查嵌入输入批长为 50、1，SQL 行序号为 0–50。恰好 50 段只写一批。 |
| 空文档与清理前暂停 | 消费 `PREPARING` 时请求暂停，下一次迭代必须先检查，旧 SQL、FTS 和向量均保留。空文档只执行一次核心检查点。未暂停时准备阶段计数为 `(0, 0)`，清空旧索引并正常结束，无批次进度。 |
| 覆盖、暂停与恢复 | 长文改为 1 段时复用第 0 个向量 ID，检查正文、元数据和尾部清理。批前、末批写入中分别请求暂停，核对安全点、已提交行及终态。恢复复用解析缓存，重复领取不重复构建。 |
| 终态竞争 | 完成先提交时只计一次成功。暂停先提交时确认暂停并只计暂停。模拟完成更新未命中且条目已被其他操作修改时，只发一次带实际状态的 `ITEM_SKIPPED`，不更新失败状态。无法确认终态时发带 `error_id` 且状态为空的 `ITEM_FAILED`。 |
| 部分失败与重试 | 核对删除旧向量失败、旧向量已删但 SQL 清理失败、批次 SQL 失败、第二批向量部分失败。重试能再次删除缺失 ID，最终 SQL 与向量 ID 集合一致。缺失集合等异常不得吞掉，不能仅用 Fake 验证真实 Chroma 的错误行为。 |
| 调度与取消 | 嵌入期间从另一会话请求暂停，确认没有跨模型调用的写锁。分别阻塞向量删除和添加，发起取消及重复取消，检查操作只执行一次。释放阻塞后才传播取消，写入同时失败时保留日志。删除被取消后不删 SQL 行，添加被取消后不发批次成功。先结束 worker 再关闭向量库。断开 SSE 不应取消 Job。 |
| 两条业务链路 | Web 走上传、索引、Fast 检索和删除。Benchmark 用全新临时工作区和模拟组件实际走 `prepare_corpus`，全部完成后检查文档映射及清单复用。缺失终态计数、完成数不足、跳过、暂停或失败均须报错且不生成清单，特别覆盖 `failed == 0` 但未全部完成的情况。 |

**独立调用验证（P3 必验）**。在临时数据库中创建并提交同一来源的两个条目，分别准备向量集合中的目标数据和对照数据。只给待建条目设置 `PROCESSING`，使用上述装配好的索引器直接消费 `indexer.index(target=target, document=parsed_doc)`。用新会话检查片段和 FTS，使用 P2 的 `SearchSourceRef` 指定该条目做 Fast 检索，详情应为空。由调用方提交 `COMPLETED` 后再次检索，须命中预期片段，核对正文与引用元数据，同时验证对照条目未被清理。全程不实例化 `SourceItemIndexingService`，不启动 Web 应用。记录两次检索的结果、批次进度和存储核对结果。

**执行命令**。以下均在 `backend/` 运行。复用开发环境，缺依赖时按仓库约定安装 dev 与 benchmark 依赖。先执行修改前快照命令，使用与修改后相同的环境配置。记录基线提交，已有同名快照时核对来源，保留 P2 快照。

```powershell
# 仅在修改前采集一次
uv run --no-sync python -c "import json, pathlib; from app.main import app; p=pathlib.Path('.pytest_cache/p3-openapi.json'); p.parent.mkdir(exist_ok=True); json.dump(app.openapi(), p.open('x', encoding='utf8'), sort_keys=True)"
# 修改前和收尾均执行
uv run --no-sync pytest -q -m "not live" tests/unit/test_indexing.py tests/unit/test_source_services.py tests/unit/test_rag_jobs.py tests/unit/test_ingestion.py tests/unit/test_search.py tests/integration/test_database.py tests/integration/test_source_pipeline.py tests/integration/test_api.py benchmarks/tests
uv run --no-sync python -m benchmarks.rag validate
uv run --no-sync ruff check app tests benchmarks
```

仅对本次变更的 Python 文件运行 `uv run ruff format` 后再做收尾检查。以下最后两条扫描预期无匹配（`rg` 退出码 1），人工复核相对导入和测试里的旧构造。

```powershell
uv run --no-sync python -c "import json, pathlib; from app.main import app; old=pathlib.Path('.pytest_cache/p3-openapi.json').read_text(encoding='utf8'); assert old == json.dumps(app.openapi(), sort_keys=True), 'OpenAPI changed'"
uv run --no-sync python -c "from app.rag.indexing import DocumentIndexer, IndexTarget, IndexStage, IndexProgress, IndexStore, IndexChunk; from app.rag.storage import SQLiteIndexStore, SQLiteSearchReader"
git diff --check HEAD
git status --short --untracked-files=all
rg -n 'DocumentChunkIndexWriter|DocumentChunkInternal|chunk_index_writer|bulk_insert_document_chunks|delete_document_chunks_by_source_item_id|_new_document_index_service' app tests benchmarks
rg -n 'app\.(api|services|crud|db|main|rag\.storage)|sqlalchemy|fastapi|benchmarks|RAGSyncEvent|SourceItemProcessStatus|DocumentPausedException' app/rag/indexing
```

**修改限制**。只适配已有测试与夹具，不降低断言。若需新增测试，先提出场景和理由并等待确认，优先考虑向量增删取消、终态竞争和评测清单完整性。默认离线，禁止未经授权的真实模型调用。P3 不改数据库结构、触发器、向量格式、Chroma 与 Fake 的删除语义、分块策略、解析器、检索算法、前端、API 或任务协议，不新增依赖。分布式事务、分片续写、崩溃恢复、后台修复孤立向量与统一 Runtime 均不在本轮范围。

## 检索后续优化（不纳入 P3）

- **引用元数据**。评估 Chat 按最终 Top K 批量补查的成本、权限与版本一致性。检索层保留排名和评测映射，Chat 负责引用快照。
- **调试信息**。如需对外开放，由 API 层定义独立响应模型、权限与脱敏规则，默认隐藏查询原文、扩展文本和内部标识。

## 后续阶段待确认

- **P4** Runtime 如何区分自行创建与借用的资源？最小公共接口需要哪些能力？
- **P5** 保留哪些 Web 与评测适配逻辑？采用哪组基线、容差和回归证据验收？

进入每个阶段时，先结合最新代码确认该阶段的细节。范围或边界改变时更新本文件，执行结果记录在进度文件中。
