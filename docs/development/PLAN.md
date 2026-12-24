# TadaAsk 后端架构升级计划

**下一步实施 [P3.6 收尾计划](#p36-收尾计划)。** 本次核对 `codex/fix-source-item-deletion@0d520b46` 及工作区。P1 至 P3.5 已合入 `main@ff08291c`（PR #21）。P3.6 A、B、C 首版已在本地提交，待评审。收尾尚未实施，P4、P5 未开始。

新会话先读 [AGENTS.md](../../AGENTS.md) 和本地约定，执行 `git status -sb --untracked-files=all`、`git log -8 --oneline --decorate` 和 `git diff -- backend/app/services/sources/deletion.py`。保留用户在 `_claim` 和 `_finish` 手动修正的两处会话写法。先看[会话规范](#异步会话与事务规范)，再按收尾小节实施。首版的交付证据和未覆盖项见 [PROGRESS.md](PROGRESS.md)。

| 阶段 | 当前源码证据 | 交付边界 |
| --- | --- | --- |
| P1 配置与资源 | [open_resources](../../backend/app/resources.py) 用 `AsyncExitStack` 管理数据库与向量库，Web 和评测分别传入配置 | 已合入 `2e1f5dff` |
| P2 混合检索 | [HybridSearch.search](../../backend/app/rag/search/hybrid.py) 已由 [Chat 检索服务](../../backend/app/services/search/retrieval.py) 和评测调用 | 已合入 `d28beb24` |
| P3 索引构建 | [DocumentIndexer.index](../../backend/app/rag/indexing/indexer.py) 接收解析文档和目标，输出阶段与批次进度 | 已合入 `ff08291c` |
| P3.5 业务事务 | [正文准备](../../backend/app/services/indexing/content.py)、[领取与状态转换](../../backend/app/services/indexing/lifecycle.py)、[索引编排](../../backend/app/services/indexing/source_item_indexing.py) 已分离。本地文件与网页共用[正文编解码](../../backend/app/services/document_codec.py)。[API](../../backend/app/api/deps.py) 和 [SQLiteIndexStore](../../backend/app/rag/storage/sqlite_index.py) 已分开管理会话和事务 | 已合入 `ff08291c`，含 `6865b142`、`7295c2c2` |
| P3.6 缺陷修复 | [任务管理器](../../backend/app/services/jobs/rag_job_manager.py)按条目分配任务，独立关闭慢订阅。[删除服务](../../backend/app/services/sources/deletion.py)由手动和网页清理共用 | A `eb79e745`、B `ebf97f17`、C `65dfd4f6` 已提交。待收尾 |
| P4、P5 | [Web 初始化](../../backend/app/main.py) 和 [TadaAskRuntime._build](../../backend/benchmarks/rag/runner/tadaask.py) 仍各自创建 `HybridSearch` 与 `DocumentIndexer` | [统一装配和调用方迁移](#p4-与-p5)留到 P3.6 之后 |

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

## P3.6 缺陷修复

以下 A、B、C 为已交付首版的设计与回归依据，适用范围为单个应用实例、单事件循环和 SQLite。A 的伪代码仅说明既有分配与刷新规则。C 的手动删除策略由[收尾计划](#p36-收尾计划)更新。

| 修复项 | 处理方式 | 取舍 |
| --- | --- | --- |
| A 启动 | 同源抓取独占，索引和恢复并行。受理时跳过重复条目，允许主动重建 | 每次受理新建 Job，重复目标可能全部跳过。共享 5 个处理名额 |
| B 观察 | SSE、历史缓存和服务端列表。断流后静默查询状态 | 不自动重连，保留最后已知进度，可能看不到部分中间变化 |
| C 删除 | 手动删除可接管索引中的条目，复用 `deleting`、两次写提交和同 UID 防重入 | 请求期间保留原行，成功才移除，失败显式告知。整源并发另行评估 |

### A 同源任务冲突

**条目 1 还在索引时，同一来源的条目 2 也能启动独立的索引任务。** 两次 POST 都应返回 202，各有自己的 `jobUid`、目标和事件流。有空闲名额时，条目 2 可以在条目 1 结束前完成索引。同理，`[1, 2]` 和 `[3, 4]` 应启动两个 Job。

修复前，[三个启动入口](../../backend/app/api/admin/endpoints/source.py)都传入 `source_rag:{source_uid}`。[RAGJobManager.start_job](../../backend/app/services/jobs/rag_job_manager.py) 通过 `_active_by_group` 只记一个 UID，命中就返回旧 Job，第二个 runner 根本没有执行。[Store](../../frontend/src/console/stores/source.ts) 又按请求参数把条目 2 标成 `processing`。若对同组一律返回 409，条目 2 仍无法启动。

#### A1 同源抓取独占，索引与恢复并行

[网页抓取](../../backend/app/services/sources/web_crawl.py)会更新正文、重置条目状态和清理过期页面，因而需要独占来源。索引与恢复共用逐条领取流程。三个启动 POST 均在 `/admin/source/{source_uid}/` 下。先执行现有校验，再按下表处理同来源的 `QUEUED` 和 `RUNNING` 任务。

| 当前活跃任务 | `document/indexing` | `document/resume` | `crawl/sync` |
| --- | --- | --- | --- |
| 无 | 202 新建 | 202 新建 | 202 新建 |
| 一个或多个索引、恢复任务 | 202 新建 | 202 新建 | 409 `source_ingest_active` |
| 网页抓取 | 409 `source_crawl_active` | 409 `source_crawl_active` | 409 `source_crawl_active` |

- 保留来源与抓取配置校验、原始条目数上限 10、批内 UID 去重及归属检查。缺项或跨来源仍返回 404。恢复仍要求目标全部为 `PAUSED`，否则先返回 400。暂停直接走 `document/pause`。
- **202 表示新建并调度了本次 Job。** [RAGJobStartResponse](../../backend/app/api/schemas.py) 返回新 `jobUid`、本次类型和完整的已校验目标 `sourceItemUids`，包含受理时判定跳过的条目。全部重复也新建并报告跳过。执行结果看条目事件和 `SYNC_COMPLETE.counters`。不复用旧 Job。
- **409 表示本次没有启动 runner。** 新增[业务异常](../../backend/app/core/exceptions.py) `RAGJobConflictError`，携带表中的原因。三个启动端点统一映射为 HTTP 409，响应体的字符串 `detail` 取表中对应值，写入 OpenAPI。整源删除和修改抓取配置仍通过 `_ensure_no_active_source_rag_job` 拒绝任一同源活跃任务，保留原有错误语义。

#### A2 受理时识别重复条目，执行时按条件领取

**重复判定必须早于实际执行。** 数据库条件 UPDATE 能防止两个 worker 同时领取同一行。若 J2 等到 J1 失败或暂停后才尝试领取，条目可能已经重新符合条件。开放重建后，J1 成功也会出现同样的问题。

在 [RAGJob](../../backend/app/services/jobs/rag_job_manager.py) 增加内部字段 `unfinished_item_uids: set[str] = field(default_factory=set)`，记录本 Job 负责且尚未结束的条目，含等待名额和正在处理的条目。公开的 `source_item_uids` 始终保留完整目标。活跃列表、单 Job 详情和 [SSE](../../backend/app/api/admin/endpoints/source_sse.py) 的响应结构不变。

**管理器。** 保留 `_source_rag_active_group` 和可选的 `active_group`。移除 `_active_by_group`、`_clear_active_group` 及其调用和复用日志。复用 `list_active_jobs()`，在现有 `_lock` 内完成 A1 判定、A2 分配、登记和调度。锁内不等数据库或 runner。

```python
# 在 RAGJobManager.start_job 中统一判定和登记
async with self._lock:
    peers = [
        j for j in self.list_active_jobs()
        if active_group and j.active_group == active_group
    ]
    crawl = RAGJobType.WEB_CRAWL_SYNC
    if any(j.job_type == crawl for j in peers):
        raise RAGJobConflictError("source_crawl_active")
    if job_type == crawl and peers:
        raise RAGJobConflictError("source_ingest_active")

    requested = list(source_item_uids or [])
    busy = {uid for j in peers for uid in j.unfinished_item_uids}
    job = RAGJob(
        job_uid=f"rag_{uuid.uuid4().hex}",
        job_type=job_type,
        source_uid=source_uid,
        source_item_uids=requested,
        unfinished_item_uids=set(requested) - busy,
        active_group=active_group,
    )
    self._jobs[job.job_uid] = job
    # 保留原有日志上下文
    job.task = asyncio.create_task(self._run_job(job=job, runner=runner))
    return job
```

**端点与索引服务。** [`run_indexing` 和 `run_resume`](../../backend/app/api/admin/endpoints/source.py) 接收 `job`，各自在产生首个事件前算一次 `skip_uids = set(job.source_item_uids) - job.unfinished_item_uids`，只读自己的分配结果。把完整目标和 `skip_uids` 经 [`ingest_source_items` / `resume_source_items` 传到 `_run_ingest`](../../backend/app/services/indexing/source_item_indexing.py)，新增关键字参数默认空集合（不可变），保持评测及其他直接调用方式。无需把 Job 或管理器传入索引服务。

```python
# _run_ingest 中先按原流程发送 SYNC_START
counters = RAGSyncCounters()
work = []
for uid in source_item_uids:
    if uid in skip_uids:
        counters.skipped += 1
        yield RAGSyncEvent(
            event=RAGSyncEventType.ITEM_SKIPPED,
            source_uid=source_uid,
            source_item_uid=uid,
            ingest_stage=IngestStage.SKIPPED,
            message="Item already scheduled by another job",
        )
    else:
        work.append(uid)

tasks = [asyncio.create_task(worker(uid)) for uid in work]
# 保留队列消费和取消收尾，WorkerDone 等待数改为 len(tasks)
# 即使 tasks 为空也发送带 counters 的 SYNC_COMPLETE
```

- 受理时跳过的条目不占名额、不调用 `claim`，事件的 `source_item_status` 留空。上面直接发出的事件只计数一次。其余条目仍由 [SourceItemLifecycle.claim](../../backend/app/services/indexing/lifecycle.py) 调用 [claim_source_item_for_ingest](../../backend/app/crud/source.py) 做条件 UPDATE 和同事务回读。未领取到且仍存在的条目带实际状态跳过。收尾后，领取前已删除的条目也会跳过，状态留空。
- 在管理器 `_emit` 现有锁内，索引或恢复收到带 UID 的 `ITEM_COMPLETED / ITEM_FAILED / ITEM_PAUSED / ITEM_SKIPPED` 时执行 `job.unfinished_item_uids.discard(event.source_item_uid)`。只改事件所属 Job，和订阅者是否在线无关。保留 `_run_job` 的终态、时间和订阅通知。结束、失败、取消的 Job 自动退出活跃查询。
- **重复判定以管理器受理为界。** J1 负责 2，J2 请求 `[2, 3]`，J2 跳过 2 并处理 3。即使 J1 在 J2 的 runner 启动前失败，J2 仍跳过 2。J1 发出条目终态后，新请求可以单独重试、恢复或重建 2，即使 J1 的其他条目还在运行。无需时间窗口、幂等键或额外条目锁。

#### A3 允许已完成条目重新索引

[`CLAIMABLE_STATUSES`](../../backend/app/services/indexing/lifecycle.py) 已包含 `PENDING / PAUSED / FAILED / COMPLETED`，`resume_only=True` 仍只允许 `PAUSED`。保留暂停检查点与失败处理。`DELETING` 不可领取。

沿用 `document/indexing` 和 [正文读取](../../backend/app/services/indexing/content.py)，有正文则复用，缺失时按原规则处理。无需重新抓取网页。[DocumentIndexer.index](../../backend/app/rag/indexing/indexer.py) 已能重新切分、按旧映射清向量和片段、分批写入新索引。领取提交后条目为 `PROCESSING`，[检索](../../backend/app/rag/storage/sqlite_search.py)暂时排除它。成功提交 `COMPLETED` 后恢复可检索，失败进入 `FAILED`，允许主动重试。此阶段不保留可供切换的旧索引版本。

#### A4 共享索引并发额度

首版将原先每个 `_run_ingest` 各自创建的信号量移到 `SourceItemIndexingService` 实例，避免并发量随 Job 数增长。沿用 `RAG_INGEST_MAX_CONCURRENCY = 5` 作为初始值，尚未做性能调优。

```python
# SourceItemIndexingService 的 dataclass 字段
_semaphore: asyncio.Semaphore = field(
    default_factory=lambda: asyncio.Semaphore(RAG_INGEST_MAX_CONCURRENCY),
    init=False, repr=False, compare=False,
)
```

- worker 在调用 `_process_single_document` 前用 `async with self._semaphore` 取得名额。每个 Job 仍有独立的队列、worker、计数和取消收尾。名额满时新 Job 仍发出 `SYNC_START`，等待的条目尚未领取，保留原状态。暂停请求和网页抓取不占用索引名额。
- [Web lifespan](../../backend/app/main.py) 和 [依赖注入](../../backend/app/api/deps.py) 已让所有来源的索引与恢复共享一个服务实例。大批次可能使其他来源排队，不承诺按来源轮转。保留 [SQLite](../../backend/app/db/config.py) 的 WAL、`busy_timeout=5000` 和[短事务](../../backend/app/rag/storage/sqlite_index.py)。等待名额、解析、嵌入、向量操作都在事务外。暂不新增调度队列、写入重试或配置项。
- 每个服务实例只在所属事件循环内使用。信号量出现等待时可能绑定到当前循环，`default_factory` 只保证按实例创建。Web、[Benchmark](../../backend/benchmarks/rag/runner/tadaask.py) 和[函数级测试 fixture](../../backend/tests/conftest.py) 分别按各自生命周期创建实例，不跨循环复用。

#### A5 控制台同时观察多个 Job

[Store](../../frontend/src/console/stores/source.ts) 已按来源保存数组，`upsertActiveJob` 按 `jobUid` 合并。[Runtime](../../frontend/src/console/composables/sources/useSourceItemsRuntime.ts) 的 `connectActiveJobs` 会遍历数组，`controllersByJobUid` 已支持多条流。保留这些能力。

- **受理与展示。** 202 后 Store 仅登记返回的 Job，移除三个启动动作对来源和两处对条目的 `processing` 预写。Runtime 移除索引、恢复提交前的进度清零，只对新 UID 调用 `connectJob`，保留已有流。[详情页](../../frontend/src/console/views/sources/SourceItemsView.vue)显示当前来源活跃的索引与恢复任务数及各行进度。条目状态来自事件、暂停回执和列表，保留 `pauseItems` 的晚到回执保护。
- **操作权限。** 保留启动请求期间的 `isMutating`。条目删除按收尾方案单独处理。Runtime 的 `rows` 仅在抓取活跃时额外关闭[行权限](../../frontend/src/console/services/sources/source-mappers.ts)中的 `canIndex`、`canResume`。批量索引仍筛选 `canIndex`。公开目标包含已结束和跳过的条目，不用它锁行。[表格](../../frontend/src/console/components/sources/SourceItemsTablePanel.vue)保留 completed 的索引资格，`rowProcessAction` 对该状态返回“重新索引”，同步工具提示和无障碍标签。[工具栏](../../frontend/src/console/components/sources/SourceItemsToolbar.vue)在当前来源有任一活跃 Job 时额外禁用抓取。保留暂停和本地上传。
- **进度归属。** `applyJobEvent(event, job)` 只让抓取流更新或隐藏网页同步面板。索引与恢复收到真实 `item_progress` 后按行保存 `progressByItemUid[uid] = { jobUid, progress }`，新进度接管该行并取消旧清理计时器。保存事件原值，交给 `toSourceItemRow` [换算百分比](../../frontend/src/console/lib/normalize.ts)一次，避免 `0.01 → 1 → 100`。终态和延时清理须核对所属 UID。流结束时按 B 校正，不立即清空进度。历史进度不得将已确认的 `pause_requested` 或 `deleting` 改回 `processing`。
- **跳过反馈。** 索引和恢复的 `item_skipped` 在通用状态写入与终态清理前单独处理，不能覆盖另一 Job 的状态或进度。收到 `sync_complete` 时若 `job.sourceItemUids.length > 0` 且 `counters.skipped === job.sourceItemUids.length`，显示“本次所有条目均已跳过”。目标均在删除、已是 deleting 或已删除时省略该提示。其余情况按实际条目结果展示。仅收到 202 或看到 Job 结束均不能推断所有条目索引成功。

**启动冲突。** [请求层](../../frontend/src/console/services/sources/source-jobs.ts) 在 `unwrapApiData` 前检查三个启动 POST 的 `response.status === 409`，把 `detail` 与请求动作交给页面。按下表显示文案，再回查实际任务，不根据稍后的活跃列表反推原因。提示保留在页面，避免 Store 刷新清空。补齐[中文](../../frontend/src/console/i18n/locales/zh-CN.ts)与[英文](../../frontend/src/console/i18n/locales/en.ts)文案。

| 用户操作 | 409 的 `detail` | 中文提示 |
| --- | --- | --- |
| 抓取 | `source_ingest_active` | 当前来源正在索引，请等待索引结束后再抓取。 |
| 索引或重新索引 | `source_crawl_active` | 当前来源正在抓取网页，请等待抓取结束后再索引。 |
| 恢复 | `source_crawl_active` | 当前来源正在抓取网页，请等待抓取结束后再恢复索引。 |
| 抓取 | `source_crawl_active` | 当前来源已有抓取任务正在运行，无需重复启动。 |

POST 响应丢失时提示启动结果未确认并回查。启动冲突和结果不明均不自动重发。条目删除的 409 见[收尾计划](#p36-收尾计划)。

#### A 与 B 共用的刷新规则

进入来源、手动刷新、启动冲突或结果不明、流尾或异常、B 的定时查询都走同一流程。先查 `GET /admin/source/jobs/active`，再取[当前工作区](../../frontend/src/console/services/sources/source-actions.ts)。现有 Store 的 `loadActiveJobs` 和 `loadSourceWorkspace` 会直接覆盖缓存。将这条刷新路径的取数和写入分开，先取得两份结果，确认本轮有效后再同步写入。

每次进入来源时，为当前页创建一个 `AbortController`，固定本次的 `sourceUid` 和 `signal`。用初始均为 false 的 `refreshing` 和 `refreshPending` 合并刷新，对应当前实现的 `current.refreshing` 和 `current.pending`。各 Job 保留各自的流控制器。以下 Runtime 伪代码直接调用请求层取数，`applySnapshot` 表示下文的 Store 写入及订阅处理。

```typescript
async function refreshAfterStream() {
  if (refreshing) {
    refreshPending = true
    return
  }
  refreshing = true
  try {
    do {
      refreshPending = false
      try {
        const jobs = await listActiveSourceJobs()
        if (signal.aborted || refreshPending) continue
        const before = snapshotItemReferences(sourceUid)
        const workspace = await loadSourceWorkspace(sourceUid)
        if (signal.aborted || refreshPending) continue
        applySnapshot(sourceUid, jobs, workspace, before)
      } catch (error) {
        if (!signal.aborted && !refreshPending) handleRefreshFailure(error)
      }
    } while (refreshPending && !signal.aborted)
  } finally {
    refreshing = false
  }
}
```

- **刷新中收到新 202。** 有效页面先登记并连接新 Job。若 `refreshing` 为真，同时置 `refreshPending = true`，放弃正在读取的旧结果，结束后再查一轮。没有刷新在途时，202 直接连接即可。后台刷新不禁用其他条目的启动。
- **应用最新有效结果。** 按 `jobUid` 对齐当前来源的全部活跃任务，保留健康流，补连新 UID，跳过 B 中已转为查询的 UID。列表中已消失的 Job 直接移除，停止其观察与定时查询，清理它仍持有的进度。条目回写沿用 `pauseItems` 的对象引用比较，保留读取期间由 SSE、暂停或上传更新的行。上传已有合并逻辑，去掉额外整页覆盖。
- **新 Job 瞬间结束。** 若新 Job 在第二轮查询前已经结束，即使它从未出现在活跃列表中，也直接从本地活跃集合移除。由工作区给出实际条目状态，无需额外请求 `GET /admin/source/jobs/{job_uid}`，不把消失当作成功。请求失败或结果过期时不能按空列表处理。
- **页面退出。** 切换来源、卸载或整源删除成功时取消该页观察与定时器，忽略旧启动、查询和事件回写。旧流的 `finally` 仅移除自己登记的 controller。取消观察不会取消后端 Job。

#### A 验收

1. **独立执行。** 使用隔离 SQLite 和模拟组件。在模拟的 `contents.load` 中用独立的 `asyncio.Event` 控制各条目，此时领取已提交。经 HTTP 启动 1，保持其阻塞再提交 2，要求 2 在限定时间内也进入读取。核对两个 202、不同 UID、各自目标与活跃列表。只放行 2，用新会话确认 2 已 `COMPLETED`、片段和模拟向量已写入、1 仍为 `PROCESSING`，再放行 1。分别回放 SSE 核对条目和计数。另核对 `[1, 2]` 和 `[3, 4]`。
2. **重复不会转为重跑。** 在 J1 已登记条目 2 但尚未领取、已领取两个阶段分别验证。提交 `[2, 3]` 和 `[2]`，均取得新 UID 和完整目标。新 Job 对 2 只发一次跳过事件，状态留空，没有领取和写入。前者完成 3，`skipped=1, completed=1`。后者无需等待 worker，依次收到开始、跳过、结束，`skipped=1, completed=0`，页面显示全部跳过。再让 J2 受理后延迟执行，期间 J1 对 2 分别失败、暂停、成功，核对 J2 均不重跑 2。
3. **主动重试、恢复与重建。** J1 还有其他条目在运行时，已发出条目终态的 2 可单独重试、恢复或重新索引，非暂停恢复仍为 400。重建已完成条目时确认复用正文、进入 PROCESSING、暂时不可检索，旧片段及向量被替换，发布后恢复检索。模拟重建失败并验证 FAILED 与主动重试。核对单条“重新索引”和批量入口。
4. **互斥与容量。** 用网页来源覆盖 A1 各组合的排队和运行阶段，核对两种 `detail`、四条操作提示及冲突不启动 runner。一个 Job 结束后其余任务仍阻止抓取，最后一个完成、失败或取消后可再启动。跨来源提交索引与恢复占满 5 个名额，第 6 条仍返回 202 并发出 `SYNC_START`，领取前状态不变。释放名额后继续，同时执行的 `_process_single_document` 不超过 5 个，最终计数正确且无 SQLite 锁超时。
5. **页面与刷新。** 连续点两行、批量启动、重进页面都能观察多个 Job。跳过、完成或延时清理不能抹掉其他任务进度。让 J1 的刷新在途时收到 J2 的 202，旧结果不回写。第二轮分别验证 J2 仍活跃、已快速完成或失败。后两者直接移除 J2，以列表显示条目实际状态。核对切换来源后旧响应不回写。

### B 慢订阅者退出与恢复

修复前，慢端消费第 1 条后停读，2–101 填满队列。第 102 条触发 `_emit` 移除订阅，任务结束时再也通知不到它。慢端读完 101 后会卡在 `queue.get()`。刚好满载时正常结束，旧版 `_put_finish_signal` 还会挤掉队首。

#### 后端直接关闭队列

**收尾决定保留 B。** [索引服务](../../backend/app/services/indexing/source_item_indexing.py)在 `_run_ingest` 中创建的 `queue` 是一个 Job 内部汇总 worker 事件和 `WorkerDone` 的无界队列。对外广播时，[管理器](../../backend/app/services/jobs/rag_job_manager.py)为每个 Job 保留一份最近 500 条的历史，每次 `subscribe` 再为该订阅创建独立的 100 条实时队列。满载只说明该订阅落后，不能据此判断网络已断开。

按 Job 统一给事件编号能让同一批的不同条目共享一条流。不同 UID 的进度不能互相替代，`ITEM_FAILED` 的错误编号、`ITEM_DELETED` 和 `ITEM_SKIPPED` 也不能被下一条进度覆盖。若挤掉队首再继续发送，客户端可能在同一连接内从 1 跳到 3，丢失 2 的失败信息，且不会触发流尾回查。保留已入队事件的顺序，溢出时结束这一条订阅。只允许继续读取已入队部分，历史有上限，回查能校正当前状态，不能还原每条遗漏的事件。只有业务只关心最新快照时才适合丢旧值。现阶段不拆分条目流，也不增加按 UID 合并进度的逻辑。

[后端最低版本](../../backend/pyproject.toml)已是 Python 3.13。[asyncio.Queue.shutdown()](https://docs.python.org/3.13/library/asyncio-queue.html#asyncio.Queue.shutdown) 默认允许读完积压事件，关闭后的队列一旦为空，读取会抛出 `asyncio.QueueShutDown`。保留 100 条实时容量和 500 条历史缓存，移除 `None` 哨兵和强制腾位逻辑，无需额外槽位。

1. [管理器](../../backend/app/services/jobs/rag_job_manager.py)在现有锁内先编号并缓存，再遍历订阅者副本做 `put_nowait`。遇到 `QueueFull` 时从集合移除该队列并调用 `shutdown()`。正常结束、失败和取消时对剩余队列执行相同操作。锁内不等待消费，不使用 `immediate=True`。
2. `subscribe` 仍在同一临界区截取历史并仅为活跃任务登记队列，锁外先回放再读实时事件。只在 `queue.get()` 处捕获 `QueueShutDown` 并返回，保留 `finally` 的 `discard`。活跃任务历史为空时正常等待。回放期间实时队列也可能溢出，同样排空后退出，不重新挂回。
3. 保留 [SSE 端点](../../backend/app/api/admin/endpoints/source_sse.py)的序号和 `Last-Event-ID` 回放契约。单个订阅关闭不生成任务终态，也不影响其他订阅者。

#### 控制台静默校正，保留最后一次真实进度

**断流只改变获取状态的方式。** 不因 SSE 中断弹提示、显示错误条、增加断流标记或把任务改成失败。保留真实业务失败事件与错误编号。活跃列表和工作区均不提供实时百分比，轮询只校正状态，不推算进度。

1. 在 [`consumeJobStream`](../../frontend/src/console/composables/sources/useSourceItemsRuntime.ts) 中，非主动取消的流尾和异常走同一路径。先将 `jobUid` 放入当前页待查询的 UID 集合，再立即执行 [A 的刷新流程](#a-与-b-共用的刷新规则)。去掉因连接异常写入 `syncErrorBySourceUid` 和因流结束直接调用 `scheduleHideSyncPanel` 的逻辑。此时不清进度、不隐藏面板。其他流照常消费。
2. 每次有效刷新后，待查询集合仅保留仍活跃的 UID。集合非空时全页共用一个定时器，本轮结束后等 5 秒再刷新。集合为空就停止，即使其他健康流还在运行。每轮页面观察只为同一 UID 开一次流，手动刷新也不重连待查询的 UID。移除 Runtime 的 `lastEventIdByJobUid`，保留[底层客户端](../../frontend/src/console/api/sources.ts)的显式游标支持。
3. 若校正查询本身失败，停止定时查询，保留上次可见状态和其他正常流。沿用详情页的查询错误处理，提供“刷新状态”手动恢复，不显示 SSE 连接信息。401 沿用登录失效处理。主动取消时直接退出，离开页面清空集合和定时器。

| 校正结果 | 用户看到的内容 |
| --- | --- |
| 查询尚未返回，或 Job 仍活跃且条目为 `processing` / `pause_requested` | 保留最后收到的百分比和正常状态。80% 保持 80%，不归零、不模拟增长 |
| 处理中但尚无进度 | [表格](../../frontend/src/console/components/sources/SourceItemsTablePanel.vue)只显示对应状态文字。`row.progress` 为 null 时不渲染百分比条，移除 `?? 0` 占位。真实的 0% 仍可展示 |
| 条目已完成、失败、暂停或删除 | 按条目清理旧进度，显示实际结果或移除已删除行，不等同批其他条目结束 |
| Job 已不活跃或新 Job 已接管该行 | 移除旧 Job 的剩余进度。按当前行的 `jobUid` 核对归属，新任务的真实进度不受旧流和旧计时器影响 |
| 网页抓取仍活跃 | 保留[同步面板](../../frontend/src/console/views/sources/SourceItemsView.vue)最后的进度和计数。没有真实进度时只显示状态，去掉 `showSyncPanel` 中的初始补零。收到抓取终态或确认已结束后再收起，新抓取不继承旧数值 |

#### B 验收

- 慢端读完 2–101 后在超时内退出，快端连续收到 102，任务继续运行。从 101 显式重订能回放 102。刚好满载时结束也不丢队首。覆盖空回放、回放期间溢出、失败和取消。
- 模拟 80% 时流尾和连接异常，分别核对查询返回前、仍活跃及后续多次轮询。保持 80%，不出现断流提示、错误条、归零、消失或虚假增长。首个进度前断流仅展示处理状态。抓取面板遵循相同规则。
- 让同一批中的条目先后完成、失败、暂停，确认各行及时切换到真实状态。新任务接管后旧任务退出不能清掉新进度。核对真实业务失败仍可见。
- 多条断流共用一个 5 秒定时器，原 UID 不自动重连，健康流不受影响。待查询任务均结束即停止轮询。查询失败可手动恢复，离开页面后不残留定时请求。

### C 删除与领取竞争

首版修复了两个入口先检查再清理的竞争。[手动 DELETE](../../backend/app/api/admin/endpoints/source.py) 和 [URL_LIST 过期网页清理](../../backend/app/services/sources/web_crawl.py) 共用 [SourceItemDeletionService](../../backend/app/services/sources/deletion.py)。`65dfd4f6` 仍拒绝删除已领取的条目，并在取得删除权时就读取向量 ID。**下表及验收写的是收尾后的目标**，具体实施顺序见[收尾计划](#p36-收尾计划)。

| 取得删除权时的情况 | 手动 DELETE | 自动清理，仅 URL_LIST 过期候选 |
| --- | --- | --- |
| PENDING、FAILED、COMPLETED | 允许 | 允许，额外核对候选 ID 和 `item_key` |
| PAUSED | 允许 | 跳过 |
| PROCESSING、PAUSE_REQUESTED | 允许，先提交 DELETING，等本条目停写 | 跳过 |
| 同一条目正在执行删除 | 409 | 跳过 |
| DELETING 且当前无人执行 | 按原 UID 重试，仍需等本条目停写 | 跳过，留给手动重试 |
| 缺失或来源不符 | 404 | 跳过 |

#### 两个入口共用一个删除流程

1. **取得删除权。** 用独立短事务按来源 UID、条目 UID 和上表条件写入 [DELETING](../../backend/app/core/constants.py)。提交后，普通索引和恢复均无法领取，[检索详情](../../backend/app/rag/storage/sqlite_search.py)只接受 COMPLETED。等该 UID 的在途索引退出后再开只读会话，读取条目 ID、集合名、最新向量 ID 和文件 key，随即关闭会话。
2. **清理外部对象。** 在事务外按映射删向量，再按 key 删文件。明确已缺失的对象视为已清理，其他错误不得吞掉。保留 `deletedVectorCount` 为映射 ID 数，`fileDeleted` 仅当本次确实删除文件时为 true。
3. **完成删除。** 新事务按来源、条目 ID、UID、DELETING 条件 DELETE，命中一行并提交后返回成功。未命中时按下表最后一行查证。[外键](../../backend/app/db/models.py)级联清理正文和片段，[FTS 触发器](../../backend/app/db/fts.py)清理全文索引。

#### 失败、重试与反馈

| 结果 | 手动请求 | 网页清理 |
| --- | --- | --- |
| 首次提交报错 | 500，不启动外部清理。刷新后若已为 deleting，可手动重试 | 失败 |
| 外部清理失败或最终事务明确回滚 | 500，保留 DELETING 和映射，不恢复 COMPLETED | 失败 |
| 外部清理已成功，最终提交结果不明 | 用新会话按原 UID 查证。确认条目已不存在则按本次清理结果返回 200。仍为 DELETING 则返回 500，可重试。其他状态或查证失败均返回 500，不追加写入 | 按同一查证结果报告成功或失败 |

新发起的 DELETE 找不到条目仍返回 404。存储抛出的 `ValueError` 转为领域异常，避免被全局处理器误报为 400，沿用[统一 500 响应](../../backend/app/core/request_logging.py)。自动清理成功才计 `pruned` 并发送 `ITEM_DELETED`，跳过计 `skipped` 并发送 `ITEM_SKIPPED`，失败计 `cleanup_failed` 并发送带 `error_id` 的 `ITEM_FAILED`。不确定的状态留空，继续处理下一项。

#### 删除期间的读写边界

- [网页刷新](../../backend/app/services/sources/web_crawl.py)按来源和 `item_key` 找到 DELETING 时，304、相同正文、变化正文均跳过，不改元数据、不写正文、不新建。保留写入时的 UID 和状态条件。原行彻底删除后，后续抓取可按原规则创建新条目。
- [条目端点](../../backend/app/api/admin/endpoints/source.py)对 deleting 拒绝重命名和新下载，返回 409。暂停不能改写 DELETING，恢复仍只接受 PAUSED。列表保留未清理完的条目，支持按 UID 重试。控制台的即时反馈和失败处理见[删除反馈](#收尾三-控制台删除反馈)。
- **升级与回退。** 基线在内存 SQLite 用 Alembic 迁移至 `9c334119d1f9` 和 ORM 建表均得到 `VARCHAR(15)`，无枚举 CHECK。首版无需改表，收尾不改枚举。数据库存 `DELETING`，API 返回 `deleting`。前后端同步升级。旧 ORM 读取新值会抛 `LookupError`，回退前停止新删除，用新版处理遗留记录，确认 `SELECT COUNT(*) FROM source_items WHERE status = 'DELETING'` 为零。

#### C 验收

- 开启外键和 FTS，用隔离 SQLite 文件和两个会话控制先后次序。领取先提交，手动删除仍能生效，自动清理仍跳过。删除先提交，后续领取、发布和网页刷新不能成功。
- 沿用首版的同 UID 重入、跨 UID 并行、三种网页响应、提交失败、存储失败、取消、原 UID 重试及回退检查。新增的竞争时序和失败展示按[收尾验收](#收尾验收)核对。

## P3.6 收尾计划

**目标是用户能直接删除索引中的条目，并能看见任何删除失败。** A 的同源并发、抓取互斥、5 个索引名额及 [B 的独立队列和静默回查](#后端直接关闭队列)维持现状。按下面三步修改 C。继续使用单实例、单事件循环和现有 `DELETING`，不新增状态、删除 Job、后台重试或数据库表。

### 收尾一 精简删除服务

[deletion.py](../../backend/app/services/sources/deletion.py) 中值得合并的是两份取消等待逻辑、重复的缺失处理和宽泛的异常包装。保留两次写提交、同 UID 防重入和最终提交查证。文件或向量删除无法随 SQL 回滚，提前释放行还可能让新条目复用数字 ID，而 [向量 ID](../../backend/app/rag/indexing/indexer.py)取决于数字 ID 和分块序号。

- **统一外部操作的取消处理。** 将 `_wait_for_cleanup` 和 [`_run_vector_write`](../../backend/app/rag/indexing/indexer.py) 中重复的任务等待部分提取到 `backend/app/utils/async_tasks.py` 的一个小函数 `wait_for_storage(operation)`。入参为协程，返回原结果。向量增删传入 `asyncio.to_thread(...)`，文件删除传入 `delete_file(...)`。沿用一次建任务和 `shield`，外层取消时等同一个操作结束，取出并记录内部异常后继续传播取消。移除两份私有循环，RAG 不导入业务服务。
- **简化错误路径。** [LocalFileStorage.delete_file](../../backend/app/storage/base.py) 已在文件缺失时返回 false，[Chroma](../../backend/app/rag/chromadb.py) 已处理集合缺失。将缺失返回 false 写清在 `FileStorage` 契约中，去掉服务层重复的文件缺失捕获。删除入口只需将可能被误报 400 的 `ValueError` 转为 `SourceItemDeletionError`，去掉先捕获再原样抛出的分支和对所有异常的二次包装。保留 404、409 与统一 500 的映射。
- **缩小查证范围。** 仅 `_finish` 处理最终条件 DELETE 未命中或最终事务异常。按[失败表](#失败重试与反馈)新开只读会话核对原 UID，查证失败保留异常。首次提交或外部清理失败立即上抛，不做补偿写入。网页清理继续由调用方映射事件和计数。
- **避免请求会话占用连接。** 当前[普通来源路由](../../backend/app/api/admin/router.py)的鉴权和 `ValidSourceDeps`、`valid_source_item_from_path` 都经请求级 `get_db`。若 DELETE 等待索引，它们会一起持有会话。仅把该 DELETE 放到 [source.py](../../backend/app/api/admin/endpoints/source.py) 的独立 `APIRouter`，在原 `/source` 前缀和标签下挂载，沿用已有的短会话 [get_current_admin_factory](../../backend/app/api/admin/endpoints/auth.py) 鉴权。移除原路由登记及该接口的两次 ORM 预读，直接传两个路径 UID。由下文的条件 UPDATE 校验归属，保留缺失或跨来源 404。保持路径、方法、响应字段和认证要求，409 描述改为同一条目已有删除在执行。

### 收尾二 手动删除优先于索引

**先提交 DELETING，再等这一条停写，最后读取清理清单。** [DocumentIndexer.index](../../backend/app/rag/indexing/indexer.py) 在清旧和每批开始前检查状态。`_write_batch` 内还要等待嵌入、提交 SQL 片段、写入向量。若只放开删除白名单，删除方可能漏读最后一批 ID，或在向量写入前就删掉映射。只多查一次状态也无法阻止已启动的线程继续写入。

**索引侧只增加一个等待点。** 在 [SourceItemIndexingService](../../backend/app/services/indexing/source_item_indexing.py) 实例上保存 `_running: dict[str, asyncio.Event]`，用 `field(default_factory=dict, init=False, repr=False, compare=False)` 创建。条目 UID 全局唯一，Web 的 A2 已确保一个 UID 同时至多有一个负责执行的 worker。等待信号量的条目尚未写入，无需登记。登记必须早于 `claim` 的第一次等待，避免领取提交与登记之间留空。

```python
# _run_ingest 内的 worker，保留原日志上下文和事件队列
async with self._semaphore:
    done = self._running[uid] = asyncio.Event()
    try:
        async for event in self._process_single_document(...):
            await queue.put(event)
    finally:
        self._running.pop(uid)
        done.set()
        await queue.put(WorkerDone(source_item_uid=uid))

# SourceItemIndexingService 上的方法
async def wait_for_item(self, uid: str) -> None:
    if (done := self._running.get(uid)) is not None:
        await done.wait()
```

在 [main.py](../../backend/app/main.py) 和 [测试装配](../../backend/tests/conftest.py) 先建索引服务，再把同一实例的 `wait_for_item` 作为必传回调注入删除服务。手动和网页清理继续共用一个删除服务。删除请求取消只停止自己的等待。无需取消整个 Job，也无需等待其他条目、事件广播或 SSE 消费。没有本地 worker 时直接继续，包括重启遗留的处理中条目。

**删除侧用一个入口串起顺序。** [SourceCRUD](../../backend/app/crud/source.py) 继续负责条件 SQL。把原 `_claim` 拆成只写状态的 `_mark_deleting` 和停写后才调用的只读 `_load_target`。保留 `_DeletionTarget` 作为一次性清理清单和 `SourceItemDeleteResult` 作为返回结果。不要把 ORM 对象带出会话。

```python
key = (source_uid, source_item_uid)
if key in self._active:
    raise SourceItemDeleteConflictError("Source item deletion already in progress")
self._active.add(key)
try:
    await self._mark_deleting(*key, stale=stale)
    await self.wait_for_item(source_item_uid)
    target = await self._load_target(*key)
    # 有映射才删向量，有文件 key 才删文件，均用 wait_for_storage
    file_deleted = await self._cleanup(target)
    await self._finish(*key, target.item_id)
    return SourceItemDeleteResult(len(target.vector_ids), file_deleted)
except ValueError as exc:
    raise SourceItemDeletionError("Source item deletion failed") from exc
finally:
    self._active.remove(key)
```

1. `_mark_deleting` 用[规范写法](#异步会话与事务规范)调用 `claim_source_item_for_deletion`。手动允许现有全部条目状态，含暂停请求和原 UID 重试，未命中报 `SourceItemMissingError`。自动仍只允许 PENDING、FAILED、COMPLETED，保留 `stale=(id, item_key)` 条件，未命中按冲突跳过。只有成功提交才进入等待。复用 `_active` 从进入到退出保护同一条目。
2. [生命周期](../../backend/app/services/indexing/lifecycle.py) 的 `checkpoint` 发现 DELETING 已会抛 `IngestClaimConflictError`。沿用 `ITEM_SKIPPED`，不转 PAUSED、FAILED、COMPLETED。允许已进入的批次结束，不再启动下一批。保留 [正文写入](../../backend/app/services/indexing/content.py)和终态的条件更新。若完成先提交，保留已发生的完成事件，随后按已完成条目删除。索引事件不能宣告删除成功。
3. 已通过入口校验的排队条目可能在领取前已被删行。仅将 `claim` 中查不到目标的分支改为返回 `None`，由 `_process_single_document` 发一次无状态的 `ITEM_SKIPPED`，消息说明领取前条目已不存在。扩展 `_skipped_event` 区分缺失和实际状态。入口校验缺失仍是 404，领取后意外丢行和真正的解析、存储错误仍走原失败路径。每项只计一次，保留 `WorkerDone` 和管理器释放 `unfinished_item_uids` 的逻辑。
4. `_load_target` 用新会话调用 `get_source_and_item_by_uid` 和 `list_vector_ids_by_source_item_id`，只接受原来源下的 DELETING 行。读完即关闭。清理顺序和最终条件 DELETE 见 [C 的共用流程](#两个入口共用一个删除流程)。重试也从头按 UID 走同一路径，不能复用上次清单。

### 收尾三 控制台删除反馈

**用户确认后保留原行，等待期间显示“删除中”，删除成功后才移除。** 继续使用同步 DELETE 和现有 [SourceItemDeleteResponse](../../backend/app/api/schemas.py)。请求可以等到该条目当前批次结束。只要请求还在进行，就不显示成功，也不让用户再次操作该行。

| 场景 | 显示与操作 |
| --- | --- |
| 确认删除，正在等待响应 | 保留名称和原行，状态显示“删除中”，索引列显示“—”。禁用该行操作，其他行仍可操作 |
| 返回 200 | 移除该行，清理选择、临时进度和本条删除记录。批量操作逐条生效 |
| 删除失败 | 保留该行，立即显示条目名、失败原因和可用的错误编号，回查实际状态。首次提交失败按原业务状态展示，清理失败后若为 `deleting`，显示“删除未完成”，只允许“重试删除” |
| 409 同一条目已有删除在执行 | 提示该条目正在删除，提供刷新。避免误报索引冲突或自动重发 |
| 404 目标不存在或不属于该来源 | 告知未找到该条目，回查同步列表，不把本次请求记为成功 |
| 网络超时或响应丢失 | 明示“条目『名称』的删除结果未确认”，保留刷新入口。回查也失败时同时展示查询错误。未确认前不自动重试 |

**不增加 `DELETE_REQUESTED`。** 后端已用 DELETING 表示删除权生效，等待本条目停写和执行清理期间采用相同的读写限制。客户端只需知道自己的 DELETE 是否在途。页面重载后若只看到持久化的 deleting，无法仅凭该值判断清理在执行还是已中断，显示“删除未完成”并提供原 UID 重试。并发重试由已有的 409 处理。

1. [行权限](../../frontend/src/console/services/sources/source-mappers.ts)放开 processing 和 pause_requested 的删除。[表格](../../frontend/src/console/components/sources/SourceItemsTablePanel.vue)单条和批量入口共用原确认框，说明将停止所选条目的索引并清理文件和索引数据。无需先暂停。
2. [Store](../../frontend/src/console/stores/source.ts) 的 `deleteItem` 脱离全页 `withMutation`。按 UID 保存本次操作的 `{ sourceUid, title, error? }`，无错误时表示本页已确认且尚未取得结果。确认时登记目标，批量沿用逐条 DELETE，某项失败仍继续处理其他已确认项。切换来源不取消已经确认的删除，结果只更新原来源。
3. [Runtime](../../frontend/src/console/composables/sources/useSourceItemsRuntime.ts) 在 `rows` 计算时应用下列显示规则，保留原实体和真实状态。清除该 UID 的勾选、索引进度和延时器，行操作与批量操作都排除在途目标。表格在渲染百分比、“就绪”或“尚未索引”之前先处理删除行。

```typescript
// 只修改展示行，保留 Store 中的 SourceItemRead
const deletion = deletionByItemUid[item.uid]
if (deletion && !deletion.error) {
  return {
    ...row, status: "deleting", statusLabel: t("sources.service.itemStatus.deleting"),
    statusTone: "warning", progress: null, showProgress: false,
    canIndex: false, canPause: false, canResume: false,
    canRename: false, canDelete: false, canDownload: false,
  }
}
// 没有本地在途请求时，服务端的 deleting 行按“删除未完成”展示
```

4. **只在成功时主动移除。** 200 后调用 `removeSourceItemFromState`。出错时写入该 UID 的错误并调用 `refresh(current)`。复用 `current.pending` 使在途旧查询失效。合并工作区时保留仍在等响应的行，即使 GET 已先查不到它。列表只查前 100 条，缺席本身不能证明 DELETE 成功。失败时保留原行及提示，回查有实际状态就使用它，不把旧快照强行改回 processing。对已确认不存在的目标按最新查询同步列表。
5. **隔离迟到事件。** `applyJobEvent` 保留 Job 级事件和真实业务错误。忽略针对正在删除、已是 deleting 或已移除条目的旧索引进度和状态补丁。暂停回执、流尾校正也不能覆盖“删除中”。仅在仍有未被删除操作接管的目标时展示全部跳过提示。其他条目继续消费 SSE，不取消同批 Job，不改事件计数。
6. **明确报告失败。** [请求层](../../frontend/src/console/services/sources/source-actions.ts)解包前区分 404、409 和服务端失败，保留[错误编号解析](../../frontend/src/console/lib/api-result.ts)。[详情页](../../frontend/src/console/views/sources/SourceItemsView.vue)单独展示本来源的逐条失败，提供刷新及适用时的原 UID 重试入口。即使行在搜索范围或首屏外也能看到错误。由用户关闭或重试成功后清除，其他操作成功、SSE 通知或回查失败均不能遮住它。同步[状态文案](../../frontend/src/console/services/sources/source-display.ts)、[中文](../../frontend/src/console/i18n/locales/zh-CN.ts)和[英文](../../frontend/src/console/i18n/locales/en.ts)。

### 收尾验收

使用隔离 SQLite、启用外键与 FTS、模拟向量库和文件存储。用事件控制先后，不靠固定延时。以下是待验证行为，首版记录的“索引时手动删除 409”不再作为通过条件。

1. **在途批次。** 同批 X、Y 索引中，分别把 X 挡在解析、末批嵌入和 SQL 已提交但向量写入未退出的位置。手动删除 X，新会话能先读到 DELETING，此时 X 不可检索，未删向量、文件或行，等待期间不持有请求或删除会话。Y 能独立完成。放行 X，核对不再开始下一批，X 仅跳过一次，最后一批也被清理，200 后行、正文、片段、FTS、向量和文件均无残留。用同数字 ID 的新条目确认没有迟到写入。
2. **时序与隔离。** 覆盖已请求暂停、等名额时已删行、领取与删除各自先提交、完成先提交、遗留 PROCESSING 无 worker。核对同 UID 正在删除才返回 409，跨来源误用 UID 返回 404，未认证仍拒绝，另一 UID 可同时删除。网页过期清理继续按 [C 的规则](#c-删除与领取竞争)跳过活跃项，不触发停写。
3. **失败与取消。** 首次提交失败无外部清理。分别注入部分向量写入、删除向量失败、文件失败、最终回滚与最终提交后回执丢失。核对新会话查证、错误编号、原 UID 重试和计数。在等待索引时取消 DELETE，重试仍等该 worker。存储线程运行中取消，线程退出前同 UID 不能重入。检查会话退出和连接归还。
4. **页面。** 延迟 DELETE 响应，确认单条和批量都保留原行并显示“删除中”，无索引进度，不能重复提交，其他行仍可操作。让列表先于 200 返回且缺少目标行，仍需等成功回执再移除。混合成功和失败时，仅成功行移除，失败行保留并明确告知原因。验证回查也失败、切页返回、重载后遗留 deleting 和按原 UID 重试。重放旧进度、暂停回执和 SSE 断流，不能覆盖删除反馈、复活已删除行或影响健康流。SSE 断流本身保持静默。

### 独立评估，不随 P3.6 实施

- **整源删除与任务启动。** [现有端点](../../backend/app/api/admin/endpoints/source.py)在整源删除前检查活跃 Job，检查到删除提交之间仍有竞争窗口。C 不新增启动计数、不改三个启动入口，也不因遗留 DELETING 新增整源 409。[整源删除](../../backend/app/services/sources/source.py)沿用现有级联和外部清理语义。条目级保护不覆盖整源并发。
- **待确认的产品取舍。** 后续设计整源删除时，需决定是否阻止含未完成删除条目的来源被整体删除。若选择阻止，应同时提供可直接定位并重试的入口。[控制台](../../frontend/src/console/services/sources/source-actions.ts)目前只加载前 100 条，仅提示用户在列表中查找不可行。该决定不阻塞 A、B、C。
- **跨域显式续接。** [Admin CORS](../../backend/app/api/admin/cors.py) 未允许 `Last-Event-ID`，已核对携带该头的预检返回 400。B 的控制台恢复路径不发送该头。跨域客户端的续接支持可单独补放行与预检验证。

## 验证与交付

按修复项选取已有测试。新增用例或测试文件前先说明覆盖行为及理由，取得确认。契约变化导致旧断言失效时直接更新，保留有效断言。未自动覆盖的窗口用隔离实验记录，不以现有测试通过代替复现验收。

| 项目 | 已有测试和对照 | OpenAPI 预期 |
| --- | --- | --- |
| A、B 回归 | 保留 [test_rag_jobs.py](../../backend/tests/unit/test_rag_jobs.py) 的并发冲突与回放、[source-store.test.ts](../../frontend/tests/unit/console/source-store.test.ts) 的多 Job 和暂停回执、[source-flow.test.ts](../../frontend/tests/integration/console/source-flow.test.ts) 的流尾校正。慢端与跨任务时序另见 [B 验收](#b-验收) | 任务、SSE 和启动响应无差异 |
| C 收尾 | [test_source_services.py](../../backend/tests/unit/test_source_services.py) 单独构造删除服务时传入模拟等待回调，[test_source_pipeline.py](../../backend/tests/integration/test_source_pipeline.py) 使用 `runtime_overrides` 中的共享删除服务。保留向量、文件和新会话回读断言。核对 [test_indexing.py](../../backend/tests/unit/test_indexing.py) 的替换、暂停和失败路径及 [test_api.py](../../backend/tests/integration/test_api.py) 的鉴权与任务入口 | 对照 `0d520b46`，仅条目 DELETE 的冲突说明和必要描述变化。保持认证、路径参数、响应模型和枚举，核对无重复路由 |
| C 前端 | [source-services.test.ts](../../frontend/tests/unit/console/source-services.test.ts) 中 processing 的 `canDelete: false` 改为 true，保留暂停、重命名、下载和进度断言。逐项核对[收尾验收](#收尾验收) | 不新增条目状态或删除接口 |

在 `backend/` 使用隔离配置、临时数据和模拟组件。首版 A 用第一、二组，B 用第一组，C 用第三组。收尾跑第三组并加 `tests/unit/test_rag_jobs.py`。修改索引器的向量操作时补跑 [P4 与 P5](#p4-与-p5) 末尾的索引和评测检查。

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

## P4 与 P5

- **P4 建立 RAGRuntime。** 在 `app/rag/` 集中组装检索和索引。先确定最小接口以及自行打开和借用 `AppResources` 的生命周期。验收用独立脚本从已解析文档建索引并检索，证明无需启动 Web 或构造聊天会话，借用资源不会被提前关闭。
- **P5 迁移调用方。** Web 与 Benchmark 接入同一入口，移除重复装配。实施前确定保留的适配逻辑、对照语料、模型、参数与容差。核对 Web API、权限、引用、暂停恢复和评测映射、预算、排序与评分。工作区和结果目录隔离。
- 改动核心索引或评测装配时补跑 `uv run --no-sync pytest -q -m "not live" tests/unit/test_ingestion.py benchmarks/tests` 与 `uv run --no-sync python -m benchmarks.rag validate`。Smoke 只检查数据包。

## 保留的后续事项

- 进程强杀可能留下 PROCESSING、PAUSE_REQUESTED。快照哈希无法区分同一内容的不同执行者。租约、崩溃接管、多进程调度、整源跨存储恢复另行设计。
- [URL 列表发现](../../backend/app/ingestion/crawler/crawler.py)达到 `max_pages` 会截断，未发现的项可能仍在配置中。另行核对过期候选选择规则。C 收尾保留自动清理候选规则，只放开手动删除的状态限制。
- `DocumentContent` 的 `uselist=False` 没有对应唯一约束。继续对重复正文报错并回滚，增加唯一约束前先查重并决定冲突处理方式。
- 暂留 `SearchHit` 的引用元数据。若改为 Chat 按 Top K 补查，先评估权限、版本一致性和成本。调试信息对外开放前需独立响应模型、权限与脱敏设计。

## P3.6 复审补充结论

以下结论更新前文关于鉴权、自动清理和 URL 列表截断的安排。

- 管理员令牌校验只需一次查询，统一由 `get_current_admin` 使用短会话完成。DELETE 并回 Source 路由，等待索引停写期间无需持有鉴权连接。
- 网页去留由本轮完整的、规范化后的 `URL_LIST` 决定。抓取过滤和 `max_pages` 可能导致发现结果不完整，即使本轮未发现页面，也只清理已移出配置的条目。
- 配置移除对所有索引状态生效。自动清理复用手动删除，按源和条目 UID 标记删除，移除 `stale` 及其数字 ID、`item_key` 校验，不引入 `automatic`。正在删除的条目跳过，遗留的 `DELETING` 可重试。
- 为避免遗漏在途写入，先提交 `DELETING` 阻止新认领，再调用 `wait_for_item` 等待同一索引服务实例中该 UID 的当前任务停写，最后读取清理清单。没有对应任务时立即返回。
