# TadaAsk 后端架构升级计划

从 [PROGRESS.md 的交接步骤](PROGRESS.md#下一会话从这里开始)开始。先完成 [P3.5 评审收尾](#p35-评审收尾)，再独立处理 [P3.6 缺陷修复](#p36-缺陷修复)。[验证与交付](#验证与交付)按改动选择。

## 目标与范围

让 Web 应用、Benchmark 和未来的 Agent 工具复用同一套索引与检索能力。最终应能在独立 Python 进程中打开指定工作区，索引已解析的文档，在指定范围内检索并释放资源，全程无需启动 FastAPI 或构造聊天会话。

保留模块化单体。优先完成 P1–P5，再安排 Analytics、交互优化等产品工作。本次架构升级不实现 Agent、MCP、动态插件系统，不拆分微服务或独立发布 Python 包。

## 职责边界

| 层次                | 负责的内容                                                                                 |
| ------------------- | ------------------------------------------------------------------------------------------ |
| 应用入口与基础设施  | 选择配置，打开并释放数据库、文件存储和向量库。调用者提供的资源由调用者管理。               |
| RAG                 | 在 `app/rag/` 组织索引和检索能力。接收明确的文档、检索范围与参数，返回处理进度或检索结果。 |
| 业务 Service 与 Web | 处理来源管理、权限、任务调度、暂停恢复、会话改写、引用快照及 HTTP/SSE 表达。               |
| Benchmark           | 管理数据集、实验参数、文档 ID 映射、调用预算、断点续跑和评分，复用实际索引与检索实现。     |

上层调用 RAG。RAG 可以使用显式注入的基础设施，核心执行路径不反向依赖 API、聊天、任务管理或 Benchmark。保留现有 SQLite、Chroma、ORM 和数据表，允许持久化实现继续使用它们。

[Web 入口](../../backend/app/main.py) 和 [Benchmark 适配器](../../backend/benchmarks/rag/runner/tadaask.py) 仍分别组装检索器与索引器，评测建库仍经过上传和索引 Service。P4 在 `app/rag/` 组装核心能力，P5 再迁入两个调用方，避免将 Web 任务生命周期变成独立运行的前置条件。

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

### 跨阶段保持的接口与语义

- **检索**由上层传入授权后的 [SearchSourceRef 和 HybridSearchOptions](../../backend/app/rag/search/models.py)。[HybridSearch.search](../../backend/app/rag/search/hybrid.py) 返回有序命中和实际执行模式，调试数据按次隔离。保留 Chat 引用快照和评测映射所需字段，保持 RRF 排名、权重及缺失映射占位规则。
- **索引**由 [DocumentIndexer.index](../../backend/app/rag/indexing/indexer.py) 接收 `IndexTarget`、`ParsedDocument` 与可选检查点，产出 `IndexProgress`。重建先用旧映射删除向量再清 SQL 片段，空文档也需清旧。写新批次时先提交 SQL 映射再写向量，为部分失败保留重试依据。取消时等待已经启动的向量操作退出。
- **评测**以本轮所有文档成功为建库条件。`SYNC_COMPLETE` 仅表示流程已结束，[TadaAskRuntime._materialize_index](../../backend/benchmarks/rag/runner/tadaask.py) 还要核对完成数且失败、暂停、跳过均为零，才写 `index.json`。保留清单格式、复用条件、模型预算、断点续跑与计分口径。

## 实施阶段

| 阶段                | 主要任务                                                                                                         | 验收方向                                                                                 |
| ------------------- | ---------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------- |
| P1 配置与资源实例化 | 消除全局 Settings、数据库引擎和会话工厂，统一资源生命周期。                                                      | 同一进程内两套工作区能独立初始化、读写和关闭，异常退出时释放已创建的资源。               |
| P2 抽离混合检索     | 将混合检索、查询扩展、融合排序、重排及相关数据结构归入 RAG。上层负责授权范围和多轮问题改写。                     | 给定同一问题、来源范围、配置和可控模型输出，独立检索与原链路的命中、顺序及降级行为一致。 |
| P3 抽离索引构建     | 将分块、分词、嵌入、索引写入与重建归入 RAG。底层报告阶段、数量和安全中断点，Service 管理业务状态、百分比和事件。 | 能从已解析文档独立建索引。Web 的暂停、恢复、失败重试与进度语义保持一致。                 |
| P3.5 文档处理与业务事务 | 统一内容读写规则，集中领取、暂停和终态转换，使用业务短事务。 | 释放会话后执行耗时操作。批量暂停按条目尽力处理（Best Effort），Store 能校正缺项和请求失败，保留 P3 失败恢复。 |
| P3.6 独立修复 | 解决删除与领取竞争、不同任务误复用、慢 SSE 订阅者挂起。 | 删除有排他权且可重试，冲突请求不再返回假成功，订阅能退出并校正状态。 |
| P4 建立 RAGRuntime  | 在 `app/rag/` 提供统一入口，集中组装 P2、P3 的组件，明确与 `AppResources` 的资源所有权。                         | 独立脚本能完成索引与检索，复用外部资源时不会重复创建或提前关闭。                         |
| P5 迁移调用方与回归 | Web 和 Benchmark 接入同一入口，移除重复装配及临时适配。                                                          | Web 契约、引用与任务流程正常。Benchmark 在可比条件下无未解释的行为变化。                 |

## 迁移约束与主要风险

- **权限范围**沿用管理员与访客的来源筛选差异。全文检索和向量检索都只能访问获准且已完成索引的条目，空范围不能退化为全库搜索。
- **写入一致性**依赖 SQLite 与 Chroma 的写入顺序。中断或失败时不得将部分索引标为完成，重试需清理旧记录。保留复用解析内容、重新建索引的恢复语义，不承诺按 Chunk 续建。
- **资源隔离**通过显式参数实现，避免依赖修改进程环境变量或特定导入顺序。并发任务不共享同一个数据库会话，后台任务结束后再释放其依赖。
- 为保证**回归可比性**，保留检索算法、默认参数和评测语义。P3.5 收尾保持数据库及 OpenAPI 结构。P3.6 的状态、错误响应及客户端影响按修复项独立审查。对照实验固定语料、模型和参数，隔离工作区和结果目录。

各阶段保持应用可运行，优先验证受影响的现有测试。执行约定见 [AGENTS.md](../../AGENTS.md)。涉及外部模型或付费服务须单独授权。

## P3.5 评审收尾

主体已实现，下一步只处理下方两项评审反馈。旧版详细设计见 `git show 1dd30669:docs/development/PLAN.md`。

### 保留的行为与原因

- [DocumentContentService](../../backend/app/services/indexing/content.py) 将 `DocumentContent` 定义为可复用的解析结果。上传仅存原件，本地首次索引按需解析，网页采集时已有正文直接持久化。这样保留一个索引 Job，避免上传阻塞和第二套任务状态。缺失与空正文含义不同，重建索引保留已提交的正文。本地按原哈希、状态和正文缺失条件插入，未命中时检查并回读。网页条目与正文共用页面事务。
- [SourceItemLifecycle](../../backend/app/services/indexing/lifecycle.py) 以条件更新领取，返回不可变 `IngestClaim`。普通索引可领取 PENDING、FAILED、PAUSED，恢复仅领取 PAUSED。条目身份、原哈希和允许状态保护写回，避免旧 ORM 快照覆盖新状态。文件、模型和向量操作在业务事务外执行。
- [索引编排器](../../backend/app/services/indexing/source_item_indexing.py) 管理百分比、业务事件和暂停。只有完成更新提交才发布成功，冲突跳过，晚到暂停优先确认。未取得领取权或写入失败状态未成功时，`ITEM_FAILED` 携带 `error_id`，状态留空。取消继续向上传播，不伪造条目终态。
- [批量暂停](../../backend/app/api/admin/endpoints/source.py) 按原始数量检查上限 10 后保序去重。同事务更新并回读，省略缺失或跨来源的 UID，来源有效且全缺返回 `200 []`，来源不存在返回 404。[Store](../../frontend/src/console/stores/source.ts) 只在缺项时补查一次，不能因分页遗漏删掉无关条目或覆盖较新的 SSE 状态。

### 1 提交异常时关闭会话（Bug 2）

`634d703a` 已修正索引业务层。当前版本下，工厂组合上下文在事务退出抛错时可能跳过会话退出。分开两层上下文，让提交失败后仍执行外层清理。保持事务范围、异常传播和提交顺序。

| 文件与入口 | 改动 |
| --- | --- |
| [api/deps.py](../../backend/app/api/deps.py) 的 `get_db` | 改为 `async with factory() as session, session.begin():`，保留 `yield session` 和依赖作用域。 |
| [rag/storage/sqlite_index.py](../../backend/app/rag/storage/sqlite_index.py) 的 `SQLiteIndexStore.delete_chunks`、`insert_chunks` | 两处均用 `async with self.session_factory() as session, session.begin():`。只读查询、空批次短路及每批独立提交不变。 |

用隔离 SQLite 开启外键，借助延迟约束让写入成功而提交失败，跟踪 `AsyncSession.close`。三条路径分别验证正常提交、事务体抛错和提交失败，均关闭一次，失败写入不可见，异常传给上层。单独观察连接归还。索引 SQL 提交失败时不得继续写该批向量。

### 2 共享编解码与业务异常（Bug 3）

[Web Crawl](../../backend/app/services/sources/web_crawl.py) 导入两个索引内部模块。已有跨模块依赖，尚未发现循环导入。只调整职责归属与导入路径。

1. 新建 `backend/app/services/document_codec.py`，迁入 `encode_document(document) -> DocumentContentInternal` 与 `decode_document(data, *, title, source_type) -> ParsedDocument`。仅依赖数据类型，供 `indexing/content.py` 和 `sources/web_crawl.py` 直接使用。事务、文件读取和解析器留在原服务。
2. `indexing/lifecycle.py` 保留 `CLAIMABLE_STATUSES`、`ACTIVE_STATUSES`。仅网页使用的 `INDEX_BUSY_STATUSES`（PROCESSING、PAUSE_REQUESTED、PAUSED）和 `CRAWL_REFRESH_STATUSES`（PENDING、FAILED、COMPLETED）移到 `web_crawl.py`，由网页模块定义刷新和过期页清理规则。
3. 将 [models.py](../../backend/app/services/indexing/models.py) 的 `IngestStateChanged` 移到 [core/exceptions.py](../../backend/app/core/exceptions.py)，改名 `IngestClaimConflictError(status)` 并保留 `.status`。同处收纳 `IngestSourceMissing(LookupError)`。同步修改生命周期、编排器、暂停端点和测试中的引用。
4. 验证章节、页边界和空正文往返，网页 304 仅更新元数据，忙碌时不改正文，写入失败回滚。哈希改变、状态冲突或完成更新未命中后仍读到 PROCESSING 均发 `ITEM_SKIPPED`，不得调用 `fail`。条目丢失、来源缺失 404 和 `DocumentPausedException` 各走原路径。

## P3.6 缺陷修复

在包含 P3.5 收尾的基线上独立修复，A、B 先后改动同一管理器，C 可独立评审。A、B 的冲突判断与队列退出是修复目标，下文的字段名、预留槽位和重连间隔为建议实现。每项单独记录基线、行为差异和验证结果。三项均在 P4 前处理，沿用单进程 Job 管理，不引入跨进程调度、持久化事件队列或 RAGRuntime。

### A 同源任务冲突

Bug 1 涉及的[三个启动端点](../../backend/app/api/admin/endpoints/source.py) 都使用 `source_rag:{source_uid}`。当前 [RAGJobManager.start_job](../../backend/app/services/jobs/rag_job_manager.py) 见到活跃组就返回旧任务，可能让未执行的请求收到 202。保留来源级互斥以防抓取和索引并发写入，另外比较请求是否等价。

| 已通过端点校验的请求 | 在 `_lock` 内执行的操作 | HTTP 结果 |
| --- | --- | --- |
| 本组没有 QUEUED 或 RUNNING 任务 | 登记 Job、占用组并创建唯一 runner | 202，新 `jobUid` |
| 同来源、同类型、相同目标集合、执行参数相同 | 复用原 Job，保留原目标顺序和进度 | 202，原 `jobUid` |
| 其他同组活跃请求，含部分重叠的目标 | 抛 `RAGJobConflictError`，不排队、不合并、不启动 runner | 409，提示来源正忙，待当前任务结束后重试 |

1. 保留 `valid_source_item_uids`、`valid_source_items` 的数量、归属和缺项校验。去重后用 `frozenset` 比较目标，不能重排 runner 入参。`resume_ingest` 仍先校验 PAUSED，已被领取时仍可返回 400。暂停接口不经过 Job 创建。
2. 在 `start_job` 和 `RAGJob` 增加可选 `crawl_config` 值快照，仅用于内部比较，字段排除在 `repr` 之外。`sync_web_crawl` 传入已验证 `WebCrawlConfig.model_dump(mode="json")` 的独立副本，按值比较，不写日志、响应或异常。普通索引与恢复的快照为 `None`，仅比较来源、类型和目标。保留无分组行为和按 `job_uid` 清理组的保护。
3. `sync_web_crawl`、`indexing_documents`、`resume_ingest` 共用领域冲突到 HTTP 409 的映射，声明 `responses`，沿用 `detail: string`，成功仍返回 `RAGJobStartResponse`。[前端请求层](../../frontend/src/console/services/sources/source-jobs.ts) 在 `unwrapApiData` 丢失 HTTP 状态前识别 `response.status`，避免按错误文案判断。
4. [Store](../../frontend/src/console/stores/source.ts) 以返回的 `jobUid/jobType/sourceUid/sourceItemUids` 登记活跃任务。202 只表示受理，移除按请求列表预写 processing 的操作，条目状态由 SSE 与查询校正。[Runtime](../../frontend/src/console/composables/sources/useSourceItemsRuntime.ts) 不在请求前清零，同一 Job 复用连接和进度，早到的条目终态不能被迟到的启动响应覆盖。409 提示并刷新活跃任务与当前列表，连接真实任务，不自动重发。
5. [条目映射](../../frontend/src/console/services/sources/source-mappers.ts) 只对 pending、failed 提供索引，paused 走恢复，completed 暂无重建能力。由 [SourceItemsView](../../frontend/src/console/views/sources/SourceItemsView.vue) 将来源忙碌状态传给[条目表](../../frontend/src/console/components/sources/SourceItemsTablePanel.vue)和[工具栏](../../frontend/src/console/components/sources/SourceItemsToolbar.vue)，覆盖单条、批量、恢复与抓取。保留暂停入口，其他来源互不影响。`isMutating` 仅覆盖请求期间。

验收时用阻塞 runner 固定并发顺序，分别核对 QUEUED 和 RUNNING 两种情况。同目标乱序与重复 UID 仅执行一次。A 运行时请求 B、A+B、另一类型或不同抓取配置均冲突，原任务不受影响，终态后能重新启动。两个页面竞争时，失败方不显示虚假进度。调整 [已有互斥测试](../../backend/tests/unit/test_rag_jobs.py) 中跨类型 `second is first` 的旧断言，同时保留等价复用、互斥和释放检查。同步调整 [Store 测试](../../frontend/tests/unit/console/source-store.test.ts) 对预写状态的旧预期。

### B 慢订阅者退出与恢复

Bug 4 的触发条件是订阅队列已满。`_emit` 只移除订阅者，后续 `_notify_job_finished` 无法唤醒它。现有 `_put_finish_signal` 还可能丢弃最早事件，使客户端误以为已经连续消费。

1. [管理器](../../backend/app/services/jobs/rag_job_manager.py) 保持 100 条业务事件容量，队列额外预留 1 格给 `None`。先将带序号事件写入 500 条回放缓存。达到业务上限时不再向该队列写新事件，在锁内移除并 `put_nowait(None)`，只终止该订阅。广播不等待消费者。
2. 溢出和正常结束共用一次性移除与通知逻辑。保留 `subscribe` 在同一锁内截取历史与注册的边界，已终态只回放，断开时 `finally` 幂等移除。队列内旧事件按序送完再退出，不伪造任务终态、不丢弃队首。
3. [SSE 端点](../../backend/app/api/admin/endpoints/source_sse.py) 维持 `Last-Event-ID` 及严格大于该序号的回放。[客户端](../../frontend/src/console/api/sources.ts) 已支持该请求头。`useSourceItemsRuntime.ts` 在事件成功应用后记录序号。流提前结束时刷新工作区和活跃 Job，同一 Job 仍活跃才用最后已处理序号重连，按 1、2、4 秒退避，连续失败最多重试 3 次。先释放旧 controller，清理时核对对象身份，避免覆盖新连接。
4. 页面切换、卸载或主动取消时停止重连。任务结束后以服务端列表校正。正常断流或失败后重新查询仍活跃的任务，避免把单个订阅结束解释为整个任务结束。若首条回放序号超过预期下一条（首次订阅从 1 开始），或重试耗尽，停止回放，刷新服务端状态并提示进度可能不完整，避免用旧事件覆盖新快照。无需改变 SSE 消息结构。

验收时先消费第 1 条，再阻塞该订阅并连续发到 102。慢端依次收到 2–101 后在超时内结束，从 101 续接可收到 102。快端持续收到全部事件，runner 正常结束，订阅集合清空。另核对刚好满载时正常结束、失败、取消、缓存截断与前端主动断开。

### C 删除与领取竞争

[条目删除](../../backend/app/services/sources/source_item.py) 先读 ORM 状态，再删向量，最后按 ID 删除 SQL 行。期间 worker 可以成功领取。只改最后一条 DELETE 无法保护已删向量。[过期网页清理](../../backend/app/services/sources/web_crawl.py) 先删 SQL 再尝试清向量，失败时丢失映射。两条路径都要在任何外部副作用前取得排他权，保留中断后的重试依据。

**待确认的方案**是在 `SourceItemProcessStatus` 中增加 `DELETING`，表示已取得删除权、清理尚未完成。现有领取白名单和检索时的 COMPLETED 过滤可自然排除它。代价是公开枚举新增 `deleting`，旧程序可能无法读取残留记录。P3.5 仍保留六态。实施 C 前核对实际 SQLite 枚举约束、升级与回退路径，单独确认该契约变化。A、B 可先开展。

若采用该方案，按以下次序实现。

1. 在 `services/sources/` 提供按 `source_uid` 和 `source_item_uid` 删除的共享操作，由 `main.py` 和 `api/deps.py` 注入会话工厂、文件和向量存储。手动删除和 `_delete_stale_source_item` 走同一操作。请求层负责权限，独立短事务负责提交，禁止依赖请求退出时才提交删除权。
2. [SourceCRUD](../../backend/app/crud/source.py) 用来源、条目 UID 和允许状态做一次条件 UPDATE，命中后同事务读取条目 ID、集合、向量 ID、文件 key，提交后才执行清理。手动允许 PENDING、FAILED、COMPLETED、PAUSED，自动清理排除 PAUSED。未命中重读，缺失返回 404，忙碌返回现有 `SourceItemDeleteConflictError` 对应的 409，自动清理遇忙跳过。网页刷新、304 和清理均不得复活删除中的条目。
3. 同一应用实例对同一来源的删除操作串行化，覆盖手动删除、自动清理及整源删除入口，避免重复清理。活跃删除拒绝重入，执行已退出但仍为 DELETING 时允许用户对原 UID 重试。进程内互斥仅协调重复清理，领取竞争由数据库裁决。取消时等待已提交给线程的外部操作结束再释放互斥。
4. 先按已记录 ID 清理向量，再清理文件，最后按来源、ID、UID 和 DELETING 条件删除 SQL 行，级联清理正文与片段。向量 ID [由条目数字 ID 和分块序号生成](../../backend/app/rag/indexing/indexer.py)，保留映射至清理完成可避免旧重试误删复用 ID 的新数据。外部对象已缺失按已清理处理。清理异常或最终提交失败保留删除意图及映射，返回可追踪错误，禁止假报成功或回写 COMPLETED。
5. 同步 `core/constants.py`、[ORM](../../backend/app/db/models.py)、必要的 Alembic 迁移、OpenAPI、前端生成类型、`source-display.ts`、`source-mappers.ts` 和中英文文案。列表显示删除中，提供重试，禁用索引、恢复、重命名与下载，服务端同样保护写入。保留成功响应的计数及 `fileDeleted` 语义。

验收时用隔离 SQLite 双会话分别控制提交次序。领取先赢时删除 409，向量、文件和 SQL 均未改变。删除先赢时领取失败、检索不可见。验证暂停条目手动可删、自动保留，重复删除不会并行执行。分别在取得删除权的提交、向量部分删除、文件清理和最终提交注入失败，重试后无残留，未误删新条目。覆盖现有库升级及仍有删除中条目时的回退限制。

## 验证与交付

在 `backend/` 用隔离工作区和模拟组件。先从当前实现生成该修复的 OpenAPI 基线，同一终端保留 `$snapshot`。同一基线已有快照先核对并复用，跳过创建命令，避免覆盖历史证据。

```powershell
$snapshot = ".pytest_cache/openapi-$(git rev-parse --short HEAD).json"
uv run --no-sync python -c "import json,pathlib,sys; from app.main import app; p=pathlib.Path(sys.argv[1]); p.parent.mkdir(exist_ok=True); json.dump(app.openapi(),p.open('x',encoding='utf8'),sort_keys=True,indent=2)" $snapshot
```

按本次范围选择测试，P3.5 收尾与 C 用第一组，A、B 用第二组。若改动评测装配或索引实现，补跑 `uv run --no-sync pytest -q -m "not live" tests/unit/test_ingestion.py benchmarks/tests` 并执行 `uv run --no-sync python -m benchmarks.rag validate`。数据包校验不代表检索质量。按仓库约定仅格式化本次变更的 Python 文件，再做静态检查。

```powershell
uv run --no-sync pytest -q -m "not live" tests/unit/test_indexing.py tests/unit/test_source_services.py tests/unit/test_search.py tests/integration/test_database.py tests/integration/test_source_pipeline.py tests/integration/test_api.py
uv run --no-sync pytest -q -m "not live" tests/unit/test_rag_jobs.py tests/integration/test_api.py
uv run --no-sync ruff check app tests
uv run --no-sync python -c "import difflib,json,pathlib,sys; from app.main import app; old=pathlib.Path(sys.argv[1]).read_text(encoding='utf8'); new=json.dumps(app.openapi(),sort_keys=True,indent=2); print('\n'.join(difflib.unified_diff(old.splitlines(),new.splitlines(),lineterm='')))" $snapshot
```

P3.5 收尾和 B 的 OpenAPI 差异应为空。A 只允许三个启动路由的 409 声明，C 按确认结果核对。P3.5 收尾后以下两次搜索均应无匹配（`rg` 返回 1）。

```powershell
rg -n 'factory\.begin\(|IngestStateChanged' app/api/deps.py app/rag/storage/sqlite_index.py app/services/indexing
rg -n 'services\.indexing' app/services/sources/web_crawl.py
```

涉及前端或契约时，在 `frontend/` 验证。仅当 API 契约变化时，按 [AGENTS.md](../../AGENTS.md) 启动更新后的本地 API（端口 8000），先运行 `pnpm update-api`，审查 `src/shared/api/generated/schema.ts` 的差异。

```powershell
pnpm test:run tests/unit/console/source-store.test.ts tests/unit/console/source-services.test.ts tests/integration/console/source-flow.test.ts tests/unit/shared/sse.test.ts
pnpm typecheck
```

已有用例按契约变化更新，保留互斥、终态与回放等有效断言。新增测试前按本地约定说明场景并取得确认。缺少自动覆盖的竞争窗口用隔离实验验证，分别记录通过、未验证与失败项。每项收尾在仓库根目录检查 `git diff --check HEAD` 与 `git status -sb --untracked-files=all`，更新 [PROGRESS.md](PROGRESS.md)。未经明确授权不提交或推送。

## 保留的后续事项

- **状态恢复**仍有限制，快照哈希无法区分内容相同的不同执行者。进程强杀可能留下 PROCESSING、PAUSE_REQUESTED。租约、崩溃接管、整源跨存储恢复和多进程调度另行设计。
- **正文唯一性**尚无数据库约束，ORM 的 `uselist=False` 只描述对象关系。继续对重复正文报错并回滚。增加 `UNIQUE(source_item_id)` 前需查重并确定冲突处理方式。
- **引用元数据**暂保留在 `SearchHit`，后续评估 Chat 按最终 Top K 批量补查的成本、权限与版本一致性。若迁移，检索层保留排名和评测映射，Chat 负责引用快照。
- **调试信息**如需对外开放，由 API 层定义独立响应模型、权限与脱敏规则，默认隐藏查询原文、扩展文本和内部标识。

## 后续阶段待确认

- **P3.6 C** 是否接受新增 `deleting` 枚举及旧客户端和回退兼容成本？见[删除方案](#c-删除与领取竞争)。
- **P4** Runtime 如何区分自行创建与借用的资源？最小公共接口需要哪些能力？
- **P5** 保留哪些 Web 与评测适配逻辑？采用哪组基线、容差和回归证据验收？

进入每个阶段时，先结合最新代码确认该阶段的细节。范围或边界改变时更新本文件，执行结果记录在进度文件中。
