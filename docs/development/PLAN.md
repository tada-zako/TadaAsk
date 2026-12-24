# TadaAsk 后端架构升级计划

**下一步实施 [P3.6 A 同源任务冲突](#a-同源任务冲突)。** 核对基线为 `main@ff08291c`（PR #21）。P1 至 P3.5 已合入，P3.6 的三项修复均未实施，P4、P5 尚未开始。[C 删除与领取竞争](#c-删除与领取竞争)已确认采用公开条目状态 `deleting`，前后端同步交付。

新会话先读 [AGENTS.md](../../AGENTS.md) 和本地约定，执行 `git status -sb --untracked-files=all` 与 `git log -8 --oneline --decorate`。核对下表及目标小节中的函数，跳过已交付的步骤。[PROGRESS.md](PROGRESS.md#待办与复现证据) 记录源码核对结果和历史复现证据。P3.6 下文为实施方案，验收清单尚待执行。

| 阶段          | 当前源码证据                                                                                                                                                                                                                                                                                                                                                                                                                 | 交付边界                                                                                   |
| ------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------ |
| P1 配置与资源 | [open_resources](../../backend/app/resources.py) 用 `AsyncExitStack` 管理数据库与向量库，Web 和评测分别传入配置                                                                                                                                                                                                                                                                                                              | 已合入 `2e1f5dff`                                                                          |
| P2 混合检索   | [HybridSearch.search](../../backend/app/rag/search/hybrid.py) 已由 [Chat 检索服务](../../backend/app/services/search/retrieval.py) 和评测调用                                                                                                                                                                                                                                                                                | 已合入 `d28beb24`                                                                          |
| P3 索引构建   | [DocumentIndexer.index](../../backend/app/rag/indexing/indexer.py) 接收解析文档和目标，输出阶段与批次进度                                                                                                                                                                                                                                                                                                                    | 已合入 `ff08291c`                                                                          |
| P3.5 业务事务 | [正文准备](../../backend/app/services/indexing/content.py)、[领取与状态转换](../../backend/app/services/indexing/lifecycle.py)、[索引编排](../../backend/app/services/indexing/source_item_indexing.py) 已分离。本地文件与网页共用[正文编解码](../../backend/app/services/document_codec.py)。[API](../../backend/app/api/deps.py) 和 [SQLiteIndexStore](../../backend/app/rag/storage/sqlite_index.py) 已分开管理会话和事务 | 已合入 `ff08291c`，含 `6865b142`、`7295c2c2`                                               |
| P3.6 缺陷修复 | 管理器仍复用同组的任意活跃任务，队列溢出时只移除订阅者，手动删除和网页清理仍按数字 ID 删行                                                                                                                                                                                                                                                                                                                                   | 依次实施 [A](#a-同源任务冲突)、[B](#b-慢订阅者退出与恢复)，[C](#c-删除与领取竞争) 单独评审 |
| P4、P5        | [Web 初始化](../../backend/app/main.py) 和 [TadaAskRuntime._build](../../backend/benchmarks/rag/runner/tadaask.py) 仍各自创建 `HybridSearch` 与 `DocumentIndexer`                                                                                                                                                                                                                                                            | [统一装配和调用方迁移](#p4-与-p5)留到 P3.6 之后                                            |

## 关键决策及理由

目标是在独立 Python 进程打开指定工作区，索引已解析文档、按指定范围检索并释放资源。Web、Benchmark 和未来工具共用核心算法。保留模块化单体、SQLite、Chroma 和现有 ORM。暂不引入 Agent、MCP、插件系统、微服务或独立发行包。

依赖方向保持为入口组装资源，上层服务调用 `app/rag/`。核心算法可依赖显式传入的存储和模型，不反向导入 API、聊天、任务管理或评测。查询扩展影响召回，放在 RAG。多轮改写依赖会话，留在 Chat。

- **资源归入口管理。** 每个工作区显式传入配置和依赖。借用方不关闭外部资源。Web 停止时先等待后台 Job 退出，再关闭向量库和数据库。
- **RAG 负责索引与检索。** [检索模型](../../backend/app/rag/search/models.py)区分授权范围、执行参数与结果。上层[筛选来源](../../backend/app/crud/rag_search.py)，保留管理员与访客的权限差异。空范围短路，[SQLiteSearchReader](../../backend/app/rag/storage/sqlite_search.py) 按范围映射候选，回读详情时复核 `COMPLETED`。保留 RRF 排名、权重、实际执行模式与按次隔离的调试信息。
- **业务层控制发布。** 本地上传仅存原件，首次索引按需解析，网页抓取直接保存正文。缺失和空正文含义不同。重建时先按旧映射清向量再清片段，空文档也清旧。写入先提交 SQL 映射再写向量，失败可按映射清理。恢复复用正文并重建索引。业务层负责暂停检查点、进度、终态提交与 SSE，Chat 负责会话改写和引用快照。
- **评测按文档验收。** `TadaAskRuntime._materialize_index` 仍经上传和索引 Service 建库。`SYNC_COMPLETE` 仅表示流程结束，完成数须等于预期且失败、暂停、跳过都为零才写 `index.json`。保留清单复用、文档映射、模型预算、断点续跑和计分口径。

## P3.6 缺陷修复

按 A、B、C 分开实施和验证。适用范围为单个应用实例、单事件循环和 SQLite。A 内按 A1 至 A5 实施，先做抓取互斥和条目去重，再开放重建、共享并发额度并接入控制台。B 复用 A 的多任务刷新流程，C 单独评审条目删除。

| 修复项 | 处理方式 | 取舍 |
| --- | --- | --- |
| A 启动 | 同源抓取独占，索引和恢复并行。受理时跳过重复条目，允许主动重建 | 每次受理新建 Job，重复目标可能全部跳过。共享 5 个处理名额 |
| B 观察 | SSE、历史缓存和服务端列表。断流后静默查询状态 | 不自动重连，保留最后已知进度，可能看不到部分中间变化 |
| C 删除 | 已确认的 `deleting`、两次短事务和正在删除的条目集合 | 不按来源串行删除，不增加启动计数。整源并发问题单独评估 |

### A 同源任务冲突

**条目 1 还在索引时，同一来源的条目 2 也能启动独立的索引任务。** 两次 POST 都应返回 202，各有自己的 `jobUid`、目标和事件流。有空闲名额时，条目 2 可以在条目 1 结束前完成索引。同理，`[1, 2]` 和 `[3, 4]` 应启动两个 Job。

当前[三个启动入口](../../backend/app/api/admin/endpoints/source.py)都传入 `source_rag:{source_uid}`。[RAGJobManager.start_job](../../backend/app/services/jobs/rag_job_manager.py) 通过 `_active_by_group` 只记一个 UID，命中就返回旧 Job，第二个 runner 根本没有执行。[Store](../../frontend/src/console/stores/source.ts) 又按请求参数把条目 2 标成 `processing`。若对同组一律返回 409，条目 2 仍无法启动。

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

**先落实 A2，再开放 A3 的重建。** 当前数据库条件 UPDATE 能防止两个 worker 同时领取同一行。若 J2 等到 J1 失败或暂停后才尝试领取，条目可能已经重新符合条件。开放重建后，J1 成功也会出现同样的问题。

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

**端点与索引服务。** [`run_indexing` 和 `run_resume`](../../backend/app/api/admin/endpoints/source.py) 将当前未使用的参数 `_` 改为 `job`。各自在产生首个事件前算一次 `skip_uids = set(job.source_item_uids) - job.unfinished_item_uids`，只读自己的分配结果。把完整目标和 `skip_uids` 经 [`ingest_source_items` / `resume_source_items` 传到 `_run_ingest`](../../backend/app/services/indexing/source_item_indexing.py)，新增关键字参数默认空集合（不可变），保持评测及其他直接调用方式。无需把 Job 或管理器传入索引服务。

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

- 受理时跳过的条目不占名额、不调用 `claim`，事件的 `source_item_status` 留空。上面直接发出的事件只计数一次。其余条目仍由 [SourceItemLifecycle.claim](../../backend/app/services/indexing/lifecycle.py) 调用 [claim_source_item_for_ingest](../../backend/app/crud/source.py) 做条件 UPDATE 和同事务回读。未领取到的条目仍走原有带实际状态的跳过事件。
- 在管理器 `_emit` 现有锁内，索引或恢复收到带 UID 的 `ITEM_COMPLETED / ITEM_FAILED / ITEM_PAUSED / ITEM_SKIPPED` 时执行 `job.unfinished_item_uids.discard(event.source_item_uid)`。只改事件所属 Job，和订阅者是否在线无关。保留 `_run_job` 的终态、时间和订阅通知。结束、失败、取消的 Job 自动退出活跃查询。
- **重复判定以管理器受理为界。** J1 负责 2，J2 请求 `[2, 3]`，J2 跳过 2 并处理 3。即使 J1 在 J2 的 runner 启动前失败，J2 仍跳过 2。J1 发出条目终态后，新请求可以单独重试、恢复或重建 2，即使 J1 的其他条目还在运行。无需时间窗口、幂等键或额外条目锁。

#### A3 允许已完成条目重新索引

将 [`CLAIMABLE_STATUSES`](../../backend/app/services/indexing/lifecycle.py) 扩展为 `PENDING / PAUSED / FAILED / COMPLETED`，`resume_only=True` 仍只允许 `PAUSED`。保留暂停检查点与失败处理。后续 C 的 `DELETING` 不可领取。

沿用 `document/indexing` 和 [正文读取](../../backend/app/services/indexing/content.py)，有正文则复用，缺失时按原规则处理。无需重新抓取网页。[DocumentIndexer.index](../../backend/app/rag/indexing/indexer.py) 已能重新切分、按旧映射清向量和片段、分批写入新索引。领取提交后条目为 `PROCESSING`，[检索](../../backend/app/rag/storage/sqlite_search.py)暂时排除它。成功提交 `COMPLETED` 后恢复可检索，失败进入 `FAILED`，允许主动重试。此阶段不保留可供切换的旧索引版本。

#### A4 共享索引并发额度

当前 `_run_ingest` 每次创建容量为 5 的信号量，连续提交会使并发量随 Job 数增长。将其移到 `SourceItemIndexingService` 实例，沿用 `RAG_INGEST_MAX_CONCURRENCY = 5` 作为初始值，尚未做性能调优。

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
- **操作权限。** 保留请求期间的 `isMutating`。Runtime 的 `rows` 仅在抓取活跃时额外关闭[行权限](../../frontend/src/console/services/sources/source-mappers.ts)中的 `canIndex`、`canResume`。批量索引仍筛选 `canIndex`。公开目标包含已结束和跳过的条目，不用它锁行。[表格](../../frontend/src/console/components/sources/SourceItemsTablePanel.vue)保留 completed 的索引资格，`rowProcessAction` 对该状态返回“重新索引”，同步工具提示和无障碍标签。[工具栏](../../frontend/src/console/components/sources/SourceItemsToolbar.vue)在当前来源有任一活跃 Job 时额外禁用抓取。保留暂停和本地上传。
- **进度归属。** `applyJobEvent(event, job)` 只让抓取流更新或隐藏网页同步面板。索引与恢复收到真实 `item_progress` 后按行保存 `progressByItemUid[uid] = { jobUid, progress }`，新进度接管该行并取消旧清理计时器。保存事件原值，交给 `toSourceItemRow` [换算百分比](../../frontend/src/console/lib/normalize.ts)一次，避免 `0.01 → 1 → 100`。终态和延时清理须核对所属 UID。流结束时按 B 校正，不立即清空进度。历史进度不得将已确认的 `pause_requested` 或后续 C 的 `deleting` 改回 `processing`。
- **跳过反馈。** 索引和恢复的 `item_skipped` 在通用状态写入与终态清理前单独处理，不能覆盖另一 Job 的状态或进度。收到 `sync_complete` 时若 `job.sourceItemUids.length > 0` 且 `counters.skipped === job.sourceItemUids.length`，显示“本次所有条目均已跳过”。其余情况按实际条目结果展示。仅收到 202 或看到 Job 结束均不能推断所有条目索引成功。

**启动冲突。** [请求层](../../frontend/src/console/services/sources/source-jobs.ts) 在 `unwrapApiData` 前检查三个启动 POST 的 `response.status === 409`，把 `detail` 与请求动作交给页面。按下表显示文案，再回查实际任务，不根据稍后的活跃列表反推原因。提示保留在页面，避免 Store 刷新清空。补齐[中文](../../frontend/src/console/i18n/locales/zh-CN.ts)与[英文](../../frontend/src/console/i18n/locales/en.ts)文案。

| 用户操作 | 409 的 `detail` | 中文提示 |
| --- | --- | --- |
| 抓取 | `source_ingest_active` | 当前来源正在索引，请等待索引结束后再抓取。 |
| 索引或重新索引 | `source_crawl_active` | 当前来源正在抓取网页，请等待抓取结束后再索引。 |
| 恢复 | `source_crawl_active` | 当前来源正在抓取网页，请等待抓取结束后再恢复索引。 |
| 抓取 | `source_crawl_active` | 当前来源已有抓取任务正在运行，无需重复启动。 |

POST 响应丢失时提示启动结果未确认并回查。启动冲突和结果不明均不自动重发。删除等其他端点的 409 沿用原处理。

#### A 与 B 共用的刷新规则

进入来源、手动刷新、启动冲突或结果不明、流尾或异常、B 的定时查询都走同一流程。先查 `GET /admin/source/jobs/active`，再取[当前工作区](../../frontend/src/console/services/sources/source-actions.ts)。现有 Store 的 `loadActiveJobs` 和 `loadSourceWorkspace` 会直接覆盖缓存。将这条刷新路径的取数和写入分开，先取得两份结果，确认本轮有效后再同步写入。

每次进入来源时，为当前页创建一个 `AbortController`，固定本次的 `sourceUid` 和 `signal`。用初始均为 false 的 `refreshing` 和 `refreshPending` 合并刷新。各 Job 保留各自的流控制器。以下 Runtime 伪代码直接调用请求层取数，`applySnapshot` 表示下文的 Store 写入及订阅处理。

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

慢端消费第 1 条后停读，2–101 填满队列。第 102 条触发 `_emit` 移除订阅，任务结束时再也通知不到它。慢端读完 101 后会卡在 `queue.get()`。刚好满载时正常结束，现有 `_put_finish_signal` 还会挤掉队首。

#### 后端直接关闭队列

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

[手动删除](../../backend/app/services/sources/source_item.py)检查旧 ORM 状态后就删向量，worker 可能在两步之间领取成功。[过期网页清理](../../backend/app/services/sources/web_crawl.py)先按 ID 删行再清向量，领取也能抢先，且外部清理失败后已丢失映射。两条路径都必须在任何外部副作用前取得条目删除权。

#### 保留的最小机制

- **数据库决定谁可以操作条目。** 已确认在 [SourceItemProcessStatus](../../backend/app/core/constants.py) 增加 `DELETING = "deleting"`。条件更新与[索引领取](../../backend/app/services/indexing/lifecycle.py)竞争同一行。现有领取白名单及[检索详情](../../backend/app/rag/storage/sqlite_search.py)的 COMPLETED 过滤自然排除该状态。进程重启后仍能识别未完成的删除。
- **两个提交点分隔外部清理。** 第一次提交让删除权生效，最后一次提交才释放条目 ID 并级联删除映射。单个长事务会跨文件和向量 I/O 持有 SQLite 写锁，回滚也无法恢复已删对象。[向量 ID](../../backend/app/rag/indexing/indexer.py) 依赖条目数字 ID 和分块序号，提前删行还会产生 ID 复用风险。
- **只防止同一条目的重入。** DELETING 无法区分“仍在执行”和“上次中断”。共享删除服务内部用 `set[tuple[str, str]]` 保存正在清理的 `(source_uid, item_uid)`。在首次等待前同步检查并登记，退出时 `finally` 移除。取消时参照 `_run_vector_write`，等待已启动的外部操作退出再释放。删除 X 不阻止删除同来源的 Y。

#### 两个入口共用一个删除流程

在 `backend/app/services/sources/` 提供按 UID 删除的 `SourceItemDeletionService`。由 [main.py](../../backend/app/main.py) 用会话工厂、文件存储、向量库创建一个实例，经 [api/deps.py](../../backend/app/api/deps.py) 和 `WebCrawlSyncService` 共用，同步[测试装配](../../backend/tests/conftest.py)。端点保留鉴权，[SourceCRUD](../../backend/app/crud/source.py) 的条件写入使用独立业务会话。替换手动和自动两处 `delete_source_item_by_id` 调用。

| 取得删除权时的情况                             | 手动 DELETE   | 自动清理，仅 URL_LIST 过期候选      |
| ---------------------------------------------- | ------------- | ----------------------------------- |
| PENDING、FAILED、COMPLETED                     | 允许          | 允许，额外核对候选 ID 和 `item_key` |
| PAUSED                                         | 允许          | 跳过                                |
| PROCESSING、PAUSE_REQUESTED 或同一条目正在清理 | 409           | 跳过                                |
| DELETING 且当前无人执行                        | 按原 UID 重试 | 跳过，留给手动重试                  |
| 缺失或来源不符                                 | 404           | 跳过                                |

1. **取得删除权。** 参照 `claim_source_item_for_ingest`，以来源 UID、条目 UID 和允许状态做一次条件 UPDATE，写入 DELETING。命中一行后同事务读取条目 ID、集合名、向量 ID 和文件 key。未命中则按 UID 重读并按表处理。只有手动重试可以复用已提交的删除意图，仍须重新读取映射。事务成功退出后才继续。
2. **清理外部对象。** 在事务外按映射删向量，再按 key 删文件。明确已缺失的对象视为已清理，其他错误不得吞掉。保留 `deletedVectorCount` 为映射 ID 数，`fileDeleted` 仅当本次确实删除文件时为 true。
3. **完成删除。** 新事务按来源、条目 ID、UID、DELETING 条件 DELETE，命中一行并提交后返回成功。未命中时按下表最后一行查证。[外键](../../backend/app/db/models.py)级联清理正文和片段，[FTS 触发器](../../backend/app/db/fts.py)清理全文索引。

#### 失败、重试与反馈

| 结果                             | 手动请求                                                                                                                                    | 网页清理                     |
| -------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------- |
| 首次提交报错                     | 500，不启动外部清理。刷新后若已为 deleting，可手动重试                                                                                      | 失败                         |
| 外部清理失败或最终事务明确回滚   | 500，保留 DELETING 和映射，不恢复 COMPLETED                                                                                                 | 失败                         |
| 外部清理已成功，最终提交结果不明 | 用新会话按原 UID 查证。确认条目已不存在则按本次清理结果返回 200。仍为 DELETING 则返回 500，可重试。其他状态或查证失败均返回 500，不追加写入 | 按同一查证结果报告成功或失败 |

新发起的 DELETE 找不到条目仍返回 404。存储异常转为领域异常，避免被全局 `ValueError` 处理器误报为 400，沿用[统一 500 响应](../../backend/app/core/request_logging.py)。自动清理成功才计 `pruned` 并发送 `ITEM_DELETED`，跳过计 `skipped` 并发送 `ITEM_SKIPPED`，失败计 `cleanup_failed` 并发送带 `error_id` 的 `ITEM_FAILED`。不确定的状态留空，继续处理下一项。

#### 删除期间的读写边界

- [网页刷新](../../backend/app/services/sources/web_crawl.py)按来源和 `item_key` 找到 DELETING 时，304、相同正文、变化正文均跳过，不改元数据、不写正文、不新建。304 当前直接修改 ORM，改为条件更新。所有更新在写入时复核 UID 和允许状态，避免读后被删除抢先。原行彻底删除后，后续抓取可按原规则创建新条目。
- [条目端点](../../backend/app/api/admin/endpoints/source.py)对 deleting 拒绝重命名和新下载，返回 409。重命名须在写入条件排除该状态。普通索引领取失败走原跳过逻辑，恢复和暂停保留原规则。[展示](../../frontend/src/console/services/sources/source-display.ts)和[操作权限](../../frontend/src/console/services/sources/source-mappers.ts)补齐中英文“删除中”和“重试删除”，只允许重试原 DELETE。失败后回查，确认删除后才移除行。
- **升级与回退。** 基线在内存 SQLite 用 Alembic 迁移至 `9c334119d1f9` 和 ORM 建表均得到 `VARCHAR(15)`，无枚举 CHECK。预计无需改表。数据库存 `DELETING`，API 返回 `deleting`。前后端同步升级。旧 ORM 读取新值会抛 `LookupError`，回退前停止新删除，用新版处理遗留记录，确认 `SELECT COUNT(*) FROM source_items WHERE status = 'DELETING'` 为零。

#### C 验收

- 开启外键和 FTS，用隔离 SQLite 文件和两个会话控制先后次序。领取先提交时，手动 409、自动跳过，删除方无外部调用。删除先提交时，另一方无法领取，条目不能被检索或网页刷新。
- 核对暂停条目、同 UID 重入、同来源不同 UID 并发及三种网页响应。分别模拟首次提交失败、部分删向量、文件失败、取消和最终提交结果不明。验证响应、事件、计数、原 UID 重试及清理结果，不误删新条目。

### 独立评估，不随 P3.6 实施

- **整源删除与任务启动。** [现有端点](../../backend/app/api/admin/endpoints/source.py)在整源删除前检查活跃 Job，检查到删除提交之间仍有竞争窗口。C 不新增启动计数、不改三个启动入口，也不因遗留 DELETING 新增整源 409。[整源删除](../../backend/app/services/sources/source.py)沿用现有级联和外部清理语义。条目级保护不覆盖整源并发。
- **待确认的产品取舍。** 后续设计整源删除时，需决定是否阻止含未完成删除条目的来源被整体删除。若选择阻止，应同时提供可直接定位并重试的入口。[控制台](../../frontend/src/console/services/sources/source-actions.ts)目前只加载前 100 条，仅提示用户在列表中查找不可行。该决定不阻塞 A、B、C。
- **跨域显式续接。** [Admin CORS](../../backend/app/api/admin/cors.py) 未允许 `Last-Event-ID`，已核对携带该头的预检返回 400。B 的控制台恢复路径不发送该头。跨域客户端的续接支持可单独补放行与预检验证。

## 验证与交付

按修复项选取已有测试。新增用例或测试文件前先说明覆盖行为及理由，取得确认。契约变化导致旧断言失效时直接更新，保留有效断言。未自动覆盖的窗口用隔离实验记录，不以现有测试通过代替复现验收。

| 项目 | 已有测试需要注意的地方                                                                                                                                                                                                                                                                                                                                   | OpenAPI 预期                                                                     |
| ---- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------- |
| A | [test_rag_jobs.py](../../backend/tests/unit/test_rag_jobs.py) 的 `second` 是抓取，改为断言 `source_ingest_active` 冲突，保留原任务不受影响和结束后可再启动的检查。[source-store.test.ts](../../frontend/tests/unit/console/source-store.test.ts) 补齐响应类型和目标，断言 202 不预写状态，保留上传合并、暂停回执、同源两个 Job 登记检查。[test_indexing.py](../../backend/tests/unit/test_indexing.py) 已覆盖底层替换旧索引，仍须按 [A 验收](#a-验收)核对经 HTTP 受理、去重、重建和实际发布。 | 三个启动 POST 声明 409，抓取可返回两种 `detail`，索引与恢复只返回 `source_crawl_active`。202 和查询结构不变，未完成集合不对外公开 |
| B | [test_api.py](../../backend/tests/integration/test_api.py) 只覆盖结束后回放，不能证明慢端退出。[source-flow.test.ts](../../frontend/tests/integration/console/source-flow.test.ts) 保留事件应用与流尾刷新断言，静默校正和多任务进度按 [B 验收](#b-验收)核对。 | 无差异 |
| C    | [test_source_services.py](../../backend/tests/unit/test_source_services.py) 在同一会话重命名后直接删除。切换工厂前先提交准备数据和重命名，避免测试自身占写锁。[test_source_pipeline.py](../../backend/tests/integration/test_source_pipeline.py) 切换共享删除入口，保留向量、文件和新会话回读断言。                                                      | 条目枚举新增 deleting，核对受影响路由的 409、暂停回执与列表。来源和 Job 枚举不变 |

在 `backend/` 使用隔离配置、临时数据和模拟组件。A 用第一、二组，B 用第一组，C 用第三组。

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
- [URL 列表发现](../../backend/app/ingestion/crawler/crawler.py)达到 `max_pages` 会截断，未发现的项可能仍在配置中。另行核对过期候选选择规则。C 只处理删除执行与领取互斥。
- `DocumentContent` 的 `uselist=False` 没有对应唯一约束。继续对重复正文报错并回滚，增加唯一约束前先查重并决定冲突处理方式。
- 暂留 `SearchHit` 的引用元数据。若改为 Chat 按 Top K 补查，先评估权限、版本一致性和成本。调试信息对外开放前需独立响应模型、权限与脱敏设计。
