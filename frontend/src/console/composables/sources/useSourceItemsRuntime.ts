import { computed, ref, watch, type ComputedRef } from "vue";

import { translate as t } from "@/console/i18n";
import { getErrorMessage } from "@/console/lib/api-result";
import { normalizeProgress } from "@/console/lib/normalize";
import { formatErrorWithReference } from "@/shared/api/error-reference";
import {
  listActiveSourceJobs,
  loadSourceWorkspace,
  streamRagJobEvents,
  toSourceItemRow,
  toSourceRow,
  type SourceJobViewModel,
  type SourceTone,
} from "@/console/services/source-workspace";
import { JobStartConflict } from "@/console/services/sources/source-jobs";
import { useSourceStore } from "@/console/stores/source";
import type {
  RAGJobCounters,
  RAGJobEvent,
  RAGJobIngestStage,
  SourceUpdatePayload,
} from "@/console/api/sources";

type SourceItemsRuntimeOptions = {
  sourceUid: ComputedRef<string>;
};

const STREAM_HIDE_DELAY_MS = 1200;
const ITEM_PROGRESS_SETTLE_DELAY_MS = 1000;
const TERMINAL_STREAM_EVENTS = new Set<RAGJobEvent["event"]>([
  "sync_complete",
  "sync_failed",
  "sync_paused",
]);
const TERMINAL_ITEM_EVENTS = new Set<RAGJobEvent["event"]>([
  "item_completed",
  "item_failed",
  "item_paused",
  "item_skipped",
  "item_deleted",
]);

/**
 * Source items 页面运行时。
 *
 * 这里集中处理页面临时态和 SSE 事件，避免 progress 穿过 store / workspace mapper。
 */
export function useSourceItemsRuntime(options: SourceItemsRuntimeOptions) {
  const sourceStore = useSourceStore();
  // ------ 响应式变量 ------
  const searchQuery = ref("");
  const selectedItemUids = ref<string[]>([]);
  const progressByItemUid = ref<
    Record<string, { jobUid: string; progress: number }>
  >({});
  const notice = ref("");
  const refreshError = ref("");
  function createPage() {
    return {
      uid: options.sourceUid.value,
      controller: new AbortController(),
      polling: new Set<string>(),
      timer: undefined as ReturnType<typeof setTimeout> | undefined,
      refreshing: false,
      pending: false,
    };
  }
  let page = createPage();
  let crawlUid: string | undefined;
  const syncProgressBySourceUid = ref<Record<string, number>>({});
  const syncMessageBySourceUid = ref<Record<string, string | null>>({});
  const syncErrorBySourceUid = ref<Record<string, string | null>>({});
  const syncCountersBySourceUid = ref<Record<string, RAGJobCounters | null>>(
    {},
  );
  const syncStageBySourceUid = ref<Record<string, RAGJobIngestStage | null>>(
    {},
  );
  const syncVisibleBySourceUid = ref<Record<string, boolean>>({});
  const syncJobTypeBySourceUid = ref<
    Record<string, SourceJobViewModel["jobType"] | null>
  >({});

  const controllersByJobUid = new Map<string, AbortController>();
  const syncHideTimersBySourceUid = new Map<
    string,
    ReturnType<typeof setTimeout>
  >();
  const progressClearTimersByItemUid = new Map<
    string,
    ReturnType<typeof setTimeout>
  >();

  // ------ 计算属性 -----
  const source = computed(() => sourceStore.getSource(options.sourceUid.value));
  const sourceRow = computed(() =>
    source.value ? toSourceRow(source.value) : null,
  );
  const rawItems = computed(() =>
    sourceStore.getSourceItems(options.sourceUid.value),
  );
  const deletions = computed(() =>
    Object.entries(sourceStore.deletionByItemUid).filter(
      ([, entry]) => entry.sourceUid === options.sourceUid.value,
    ),
  );
  const deletionErrors = computed(() =>
    deletions.value.filter(([, entry]) => entry.error),
  );

  // 观察当前来源的回执，切页后仍由 Store 继续执行已确认的请求
  watch(
    () =>
      deletions.value
        .filter(([, entry]) => entry.phase === "pending")
        .map(([uid]) => uid),
    (pending, previous) => {
      if (
        page.controller.signal.aborted ||
        page.uid !== options.sourceUid.value
      )
        return;
      for (const uid of previous) {
        if (pending.includes(uid)) continue;
        if (page.refreshing) page.pending = true;
        if (sourceStore.deletionByItemUid[uid]) void refresh(page);
      }
    },
    { flush: "sync" },
  );

  const rows = computed(() => {
    const currentSource = source.value;

    if (!currentSource) {
      return [];
    }

    return rawItems.value.map((item) => {
      const row = toSourceItemRow(
        item,
        currentSource.sourceType,
        progressByItemUid.value[item.uid]?.progress ?? null,
      );
      if (sourceStore.isDeleting(item.uid)) {
        const uncertain =
          sourceStore.deletionByItemUid[item.uid].phase === "unknown";
        return {
          ...row,
          status: "deleting" as const,
          statusLabel: t(
            uncertain
              ? "sources.service.deletion.unconfirmed"
              : "sources.service.itemStatus.deleting",
          ),
          statusTone: "warning" as const,
          progress: null,
          showProgress: false,
          canIndex: false,
          canPause: false,
          canResume: false,
          canRename: false,
          canDelete: false,
          canDownload: false,
        };
      }
      return syncJob.value
        ? { ...row, canIndex: false, canResume: false }
        : row;
    });
  });

  const filteredRows = computed(() => {
    const query = searchQuery.value.trim().toLowerCase();

    if (!query) {
      return rows.value;
    }

    return rows.value.filter((row) => {
      const values =
        source.value?.sourceType === "web_crawl"
          ? [row.title, row.originUrl, row.displayOrigin]
          : [row.title, row.filename, row.displayOrigin];

      return values.some((value) => value?.toLowerCase().includes(query));
    });
  });
  const activeJobs = computed(
    () => sourceStore.activeJobsBySourceUid[options.sourceUid.value] ?? [],
  );
  const syncJob = computed(
    () =>
      activeJobs.value.find((job) => job.jobType === "web_crawl_sync") ?? null,
  );
  const syncVisible = computed(
    () =>
      source.value?.sourceType === "web_crawl" &&
      (Boolean(syncJob.value) ||
        (syncVisibleBySourceUid.value[options.sourceUid.value] === true &&
          syncJobTypeBySourceUid.value[options.sourceUid.value] ===
            "web_crawl_sync")),
  );
  const syncProgress = computed(
    () => syncProgressBySourceUid.value[options.sourceUid.value] ?? null,
  );
  const syncStage = computed(
    () => syncStageBySourceUid.value[options.sourceUid.value] ?? null,
  );
  const syncMessage = computed(
    () =>
      syncErrorBySourceUid.value[options.sourceUid.value] ??
      syncMessageBySourceUid.value[options.sourceUid.value] ??
      "Waiting for sync events.",
  );
  const syncCounters = computed(
    () => syncCountersBySourceUid.value[options.sourceUid.value] ?? null,
  );
  const syncBadgeLabel = computed(
    () => syncJob.value?.statusLabel ?? sourceRow.value?.statusLabel ?? "Idle",
  );
  const syncBadgeTone = computed<SourceTone>(
    () => syncJob.value?.statusTone ?? sourceRow.value?.statusTone ?? "muted",
  );

  const ingestCount = computed(
    () => activeJobs.value.filter((j) => j.jobType !== "web_crawl_sync").length,
  );

  async function loadWorkspace() {
    if (page.controller.signal.aborted) page = createPage();
    sourceStore.errorMessage = null;
    await refresh(page);
  }

  async function refresh(current: typeof page) {
    const {
      uid,
      controller: { signal },
    } = current;
    if (signal.aborted) return;
    if (current.refreshing) {
      current.pending = true;
      return;
    }
    clearTimeout(current.timer);
    current.refreshing = true;
    if (!source.value) sourceStore.isLoading = true;
    try {
      do {
        current.pending = false;
        try {
          const jobs = (await listActiveSourceJobs()).filter(
            (j) => j.sourceUid === uid,
          );
          if (signal.aborted || current.pending) continue;
          const before = new Map(
            rawItems.value.map((item) => [item.uid, item]),
          );
          const previousSource = source.value;
          const workspace = await loadSourceWorkspace(uid);
          if (signal.aborted || current.pending) continue;
          // 只覆盖请求期间没有被事件或本地操作更新的行
          const latest = new Map(
            rawItems.value.map((item) => [item.uid, item]),
          );
          const items = workspace.sourceItemRows.flatMap(
            ({ sourceItem: item }) => {
              const currentItem = latest.get(item.uid);
              latest.delete(item.uid);
              if (before.get(item.uid) === currentItem) return [item];
              return currentItem ? [currentItem] : [];
            },
          );
          // 前 100 条可能截断，缺席不能代替删除回执
          const changed = [...latest.values()].filter((item) => {
            const phase = sourceStore.deletionByItemUid[item.uid]?.phase;
            if (phase === "missing") return false;
            if (phase === "pending" || phase === "failed") return true;
            if (phase === "unknown" || phase === "busy")
              return workspace.sourceItemRows.length >= 100;
            return before.get(item.uid) !== item;
          });
          if (previousSource === source.value)
            sourceStore.upsertSource(workspace.source);
          sourceStore.setSourceItems(uid, [...changed, ...items]);
          sourceStore.activeJobsBySourceUid[uid] = jobs;
          reconcileJobs(jobs);
          refreshError.value = "";
        } catch (error) {
          if (!signal.aborted && !current.pending)
            refreshError.value = getErrorMessage(
              error,
              t("sources.service.errors.loadSource"),
            );
        }
      } while (current.pending && !signal.aborted);
    } finally {
      current.refreshing = false;
      if (!signal.aborted) {
        sourceStore.isLoading = false;
        if (!refreshError.value && current.polling.size) {
          current.timer = setTimeout(() => void refresh(current), 5000);
        }
      }
    }
  }

  function reconcileJobs(jobs: SourceJobViewModel[]) {
    const live = new Set(jobs.map((j) => j.jobUid));
    for (const [id, controller] of controllersByJobUid) {
      if (!live.has(id)) {
        controller.abort();
        controllersByJobUid.delete(id);
      }
    }
    for (const [uid, owner] of Object.entries(progressByItemUid.value)) {
      const status = rawItems.value.find((i) => i.uid === uid)?.status;
      if (
        !live.has(owner.jobUid) ||
        (status !== "processing" && status !== "pause_requested")
      )
        clearItemProgress(uid);
    }
    if (crawlUid && !live.has(crawlUid)) {
      scheduleHideSyncPanel(page.uid);
      crawlUid = undefined;
    }
    for (const id of page.polling) if (!live.has(id)) page.polling.delete(id);
    jobs.forEach(connectJob);
  }

  async function updateSource(input: SourceUpdatePayload): Promise<void> {
    await sourceStore.updateSource(options.sourceUid.value, input);
  }

  async function deleteSource(): Promise<void> {
    const current = page;
    await sourceStore.deleteSource(current.uid);
    if (current === page) clearSourceRuntimeState();
  }

  async function uploadFiles(files: File[]): Promise<void> {
    await sourceStore.uploadItems(options.sourceUid.value, files);
  }

  async function startJob(
    request: (uid: string, signal: AbortSignal) => Promise<SourceJobViewModel>,
  ) {
    const current = page;
    const { signal } = current.controller;
    notice.value = "";
    try {
      const job = await request(current.uid, signal);
      if (signal.aborted) return;
      if (current.refreshing) current.pending = true;
      connectJob(job);
    } catch (error) {
      if (signal.aborted) return;
      notice.value =
        error instanceof TypeError
          ? t("sources.service.jobs.unknown")
          : getErrorMessage(error, t("sources.service.errors.loadJobs"));
      if (error instanceof JobStartConflict || error instanceof TypeError)
        await refresh(current);
    }
  }

  function syncCrawl() {
    return startJob((uid, signal) => sourceStore.syncWebCrawl(uid, signal));
  }
  function indexItems(ids: string[]) {
    return startJob((uid, signal) => sourceStore.indexItems(uid, ids, signal));
  }
  function resumeItems(ids: string[]) {
    return startJob((uid, signal) => sourceStore.resumeItems(uid, ids, signal));
  }

  async function pauseItems(itemUids: string[]): Promise<void> {
    await sourceStore.pauseItems(options.sourceUid.value, itemUids);
  }

  async function renameItem(itemUid: string, title: string): Promise<void> {
    await sourceStore.renameItem(options.sourceUid.value, itemUid, title);
  }

  async function deleteItems(itemUids: string[]): Promise<void> {
    for (const uid of itemUids) clearItemProgress(uid);
    selectedItemUids.value = selectedItemUids.value.filter(
      (uid) => !itemUids.includes(uid),
    );
    await sourceStore.deleteItems(page.uid, itemUids);
  }

  async function downloadItem(itemUid: string): Promise<void> {
    await sourceStore.downloadItem(options.sourceUid.value, itemUid);
  }

  function setSelection(itemUids: string[]): void {
    selectedItemUids.value = itemUids;
  }

  function pruneSelection(): void {
    const validItemUids = new Set(rows.value.map((row) => row.uid));
    selectedItemUids.value = selectedItemUids.value.filter((uid) =>
      validItemUids.has(uid),
    );
  }

  function resetForSourceChange(sourceUid: string): void {
    clearSourceRuntimeState(sourceUid);
    selectedItemUids.value = [];
  }

  /**
   * 清空 source item workspace 当前相关的暂存数据，并断开 SSE 连接
   */
  function clearSourceRuntimeState(sourceUid = options.sourceUid.value): void {
    page.controller.abort();
    clearTimeout(page.timer);
    page.polling.clear();
    sourceStore.isLoading = false;
    notice.value = refreshError.value = "";
    for (const c of controllersByJobUid.values()) c.abort();
    controllersByJobUid.clear();
    crawlUid = undefined;
    clearSyncHideTimer(sourceUid);
    for (const uid of Object.keys(progressByItemUid.value))
      clearItemProgress(uid);
    deleteRefKey(syncProgressBySourceUid, sourceUid);
    deleteRefKey(syncMessageBySourceUid, sourceUid);
    deleteRefKey(syncErrorBySourceUid, sourceUid);
    deleteRefKey(syncCountersBySourceUid, sourceUid);
    deleteRefKey(syncStageBySourceUid, sourceUid);
    deleteRefKey(syncVisibleBySourceUid, sourceUid);
    deleteRefKey(syncJobTypeBySourceUid, sourceUid);
  }

  function connectJob(job: SourceJobViewModel) {
    if (page.polling.has(job.jobUid) || controllersByJobUid.has(job.jobUid))
      return;
    if (job.jobType === "web_crawl_sync" && crawlUid !== job.jobUid) {
      crawlUid = job.jobUid;
      deleteRefKey(syncProgressBySourceUid, job.sourceUid);
      deleteRefKey(syncCountersBySourceUid, job.sourceUid);
      deleteRefKey(syncStageBySourceUid, job.sourceUid);
      deleteRefKey(syncMessageBySourceUid, job.sourceUid);
      deleteRefKey(syncErrorBySourceUid, job.sourceUid);
      showSyncPanel(job);
    }
    const controller = new AbortController();
    controllersByJobUid.set(job.jobUid, controller);
    void consumeJobStream(job, controller, page);
  }

  async function consumeJobStream(
    job: SourceJobViewModel,
    controller: AbortController,
    current: typeof page,
  ) {
    const { signal } = controller;
    try {
      const stream = await streamRagJobEvents(job.jobUid, { signal });
      for await (const event of stream) {
        if (signal.aborted) return;
        applyJobEvent(event, job);
      }
    } catch {
      // 连接中断与正常流尾都需要回查服务端状态
    } finally {
      if (controllersByJobUid.get(job.jobUid) === controller)
        controllersByJobUid.delete(job.jobUid);
      if (!signal.aborted) {
        current.polling.add(job.jobUid);
        await refresh(current);
      }
    }
  }

  /**
   * 基于 SSE 响应的 rag job event 更新响应式变量
   */
  function applyJobEvent(event: RAGJobEvent, job: SourceJobViewModel): void {
    const sourceUid = event.sourceUid;
    const itemUid = event.sourceItemUid ?? event.sourceItem?.uid ?? null;
    const itemStatus =
      event.sourceItemStatus ?? event.sourceItem?.status ?? null;

    if (!sourceUid) {
      return;
    }

    const crawl = job.jobType === "web_crawl_sync";
    const owner = itemUid ? progressByItemUid.value[itemUid] : undefined;
    if (!crawl) {
      if (event.event === "item_skipped") return;
      if (
        event.event === "sync_complete" &&
        job.sourceItemUids.length > 0 &&
        event.counters?.skipped === job.sourceItemUids.length &&
        rawItems.value.some(
          (item) =>
            job.sourceItemUids.includes(item.uid) &&
            item.status !== "deleting" &&
            !sourceStore.isDeleting(item.uid),
        )
      )
        notice.value = t("sources.service.jobs.skipped");
      if (event.error)
        notice.value = formatErrorWithReference(event.error, {
          errorId: event.errorId ?? undefined,
        });
      if (
        owner &&
        owner.jobUid !== job.jobUid &&
        TERMINAL_ITEM_EVENTS.has(event.event)
      )
        return;
    }
    if (event.sourceStatus)
      sourceStore.patchSourceStatus(sourceUid, event.sourceStatus);
    if (crawl) {
      if (event.message) {
        setRefKey(syncMessageBySourceUid, sourceUid, event.message);
      }

      if (event.error) {
        setRefKey(
          syncErrorBySourceUid,
          sourceUid,
          formatErrorWithReference(event.error, {
            errorId: event.errorId ?? undefined,
          }),
        );
      }

      if (event.ingestStage) {
        setRefKey(syncStageBySourceUid, sourceUid, event.ingestStage);
      }

      if (event.counters) {
        setRefKey(syncCountersBySourceUid, sourceUid, event.counters);
      }

      if (event.syncProgress != null)
        setSyncProgress(sourceUid, event.syncProgress);
      if (TERMINAL_STREAM_EVENTS.has(event.event))
        scheduleHideSyncPanel(sourceUid);
    }

    const status = rawItems.value.find((item) => item.uid === itemUid)?.status;
    if (itemUid && (sourceStore.isDeleting(itemUid) || (!crawl && !status)))
      return;
    if (status === "deleting" && event.event !== "item_deleted") return;
    if (!(status === "pause_requested" && itemStatus === "processing")) {
      if (event.sourceItem)
        sourceStore.patchSourceItem(sourceUid, event.sourceItem);
      if (itemUid && itemStatus)
        sourceStore.patchSourceItemStatus(sourceUid, itemUid, itemStatus);
    }
    if (
      !crawl &&
      itemUid &&
      event.event === "item_progress" &&
      event.itemProgress != null
    ) {
      clearItemProgressTimer(itemUid);
      progressByItemUid.value[itemUid] = {
        jobUid: job.jobUid,
        progress: event.itemProgress,
      };
    }

    if (event.event === "item_deleted" && itemUid) {
      // 后端清理旧 source item
      sourceStore.removeSourceItemFromState(sourceUid, itemUid);
      clearItemProgress(itemUid);
      // 移除 selected 记录
      selectedItemUids.value = selectedItemUids.value.filter(
        (uid) => uid !== itemUid,
      );
      return;
    }

    if (
      itemUid &&
      owner?.jobUid === job.jobUid &&
      TERMINAL_ITEM_EVENTS.has(event.event)
    ) {
      scheduleClearItemProgress(itemUid, job.jobUid);
    }
  }

  function showSyncPanel(job: SourceJobViewModel): void {
    if (job.jobType !== "web_crawl_sync") {
      return;
    }

    clearSyncHideTimer(job.sourceUid);
    setRefKey(syncJobTypeBySourceUid, job.sourceUid, job.jobType);
    setRefKey(syncVisibleBySourceUid, job.sourceUid, true);

    if (!syncMessageBySourceUid.value[job.sourceUid]) {
      setRefKey(
        syncMessageBySourceUid,
        job.sourceUid,
        t("sources.service.jobs.syncStarted"),
      );
    }
  }

  function scheduleHideSyncPanel(sourceUid: string): void {
    clearSyncHideTimer(sourceUid);

    syncHideTimersBySourceUid.set(
      sourceUid,
      setTimeout(() => {
        setRefKey(syncVisibleBySourceUid, sourceUid, false);
        syncHideTimersBySourceUid.delete(sourceUid);
      }, STREAM_HIDE_DELAY_MS),
    );
  }

  function clearItemProgress(itemUid: string): void {
    clearItemProgressTimer(itemUid);
    deleteRefKey(progressByItemUid, itemUid);
  }

  /**
   * 设置 progress 清空计时器
   */
  function scheduleClearItemProgress(itemUid: string, jobUid: string): void {
    clearItemProgressTimer(itemUid);

    progressClearTimersByItemUid.set(
      itemUid,
      setTimeout(() => {
        if (progressByItemUid.value[itemUid]?.jobUid === jobUid)
          deleteRefKey(progressByItemUid, itemUid);
        progressClearTimersByItemUid.delete(itemUid);
      }, ITEM_PROGRESS_SETTLE_DELAY_MS),
    );
  }

  function setSyncProgress(sourceUid: string, progress: number | null): void {
    const value = normalizeProgress(progress);

    if (value === null) {
      deleteRefKey(syncProgressBySourceUid, sourceUid);
      return;
    }

    setRefKey(syncProgressBySourceUid, sourceUid, value);
  }

  function clearSyncHideTimer(sourceUid: string): void {
    const timer = syncHideTimersBySourceUid.get(sourceUid);

    if (timer) {
      clearTimeout(timer);
      syncHideTimersBySourceUid.delete(sourceUid);
    }
  }

  function clearItemProgressTimer(itemUid: string): void {
    const timer = progressClearTimersByItemUid.get(itemUid);

    if (timer) {
      clearTimeout(timer);
      progressClearTimersByItemUid.delete(itemUid);
    }
  }

  return {
    activeJobs,
    deletionErrors,
    ingestCount,
    notice,
    refreshError,
    clearSourceRuntimeState,
    deleteItems,
    deleteSource,
    downloadItem,
    filteredRows,
    indexItems,
    loadWorkspace,
    pauseItems,
    pruneSelection,
    renameItem,
    resetForSourceChange,
    resumeItems,
    rows,
    searchQuery,
    selectedItemUids,
    setSelection,
    source,
    sourceRow,
    syncBadgeLabel,
    syncBadgeTone,
    syncCounters,
    syncCrawl,
    syncMessage,
    syncProgress,
    syncStage,
    syncVisible,
    updateSource,
    uploadFiles,
  };
}

function setRefKey<T>(
  target: { value: Record<string, T> },
  key: string,
  value: T,
): void {
  target.value = {
    ...target.value,
    [key]: value,
  };
}

function deleteRefKey<T>(
  target: { value: Record<string, T> },
  key: string,
): void {
  const next = { ...target.value };
  delete next[key];
  target.value = next;
}
