import asyncio
import time
import uuid
from collections.abc import AsyncIterator, Set
from dataclasses import dataclass, field
from functools import partial

from loguru import logger

from app.rag.indexing import DocumentIndexer, IndexProgress, IndexStage
from app.api.schemas import IngestPausedResponse, RAGSyncCounters, RAGSyncEvent
from app.core.constants import (
    SourceItemProcessStatus,
    IngestStage,
    RAGSyncEventType,
)
from app.core.exceptions import DocumentPausedException, IngestClaimConflictError

from .content import DocumentContentService
from .lifecycle import SourceItemLifecycle
from .models import IngestClaim


# 最大并发量
RAG_INGEST_MAX_CONCURRENCY = 5


@dataclass
class WorkerDone:
    """worker 完成对象；用于内部控制并发流程"""

    source_item_uid: str


def _to_index_event(
    progress: IndexProgress, *, source_uid: str, source_item_uid: str
) -> RAGSyncEvent:
    stage = IngestStage.PROCESSING_CHUNKS
    match progress.stage:
        case IndexStage.SPLITTING:
            stage = IngestStage.SPLITTING
            fraction = 0.3
            message = "Splitting document into chunks"
        case IndexStage.PREPARING:
            fraction = 0.5
            message = "Processing document chunks"
        case IndexStage.BATCH_WRITTEN:
            completed = progress.completed_batches
            total = progress.total_batches
            assert total is not None and total > 0
            fraction = 0.5 + completed / total * 0.4
            message = f"Processed chunk batch {completed}/{total}"
    return RAGSyncEvent(
        event=RAGSyncEventType.ITEM_PROGRESS,
        source_uid=source_uid,
        source_item_uid=source_item_uid,
        source_item_status=SourceItemProcessStatus.PROCESSING,
        ingest_stage=stage,
        item_progress=fraction,
        message=message,
    )


def _skipped_event(
    source_uid: str, source_item_uid: str, status: SourceItemProcessStatus | None
) -> RAGSyncEvent:
    return RAGSyncEvent(
        event=RAGSyncEventType.ITEM_SKIPPED,
        source_uid=source_uid,
        source_item_uid=source_item_uid,
        source_item_status=status,
        ingest_stage=IngestStage.SKIPPED,
        message="Document no longer exists before claim"
        if status is None
        else f"Document skipped due to status: {status}",
    )


@dataclass(frozen=True, kw_only=True)
class SourceItemIndexingService:
    lifecycle: SourceItemLifecycle
    contents: DocumentContentService
    indexer: DocumentIndexer
    _semaphore: asyncio.Semaphore = field(
        default_factory=lambda: asyncio.Semaphore(RAG_INGEST_MAX_CONCURRENCY),
        init=False,
        repr=False,
        compare=False,
    )

    _running: dict[str, asyncio.Event] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )

    async def wait_for_item(self, uid: str) -> None:
        """仅等待本实例中该 UID 当前的索引任务停写，无任务时立即返回

        不取消任务，也不阻止后续任务启动。删除方须先提交 DELETING 阻止新的索引认领。
        """
        if (done := self._running.get(uid)) is not None:
            await done.wait()

    async def request_pause_ingest(
        self, *, source_uid: str, source_item_uids: list[str]
    ) -> list[IngestPausedResponse]:
        statuses = await self.lifecycle.request_pause(
            source_uid=source_uid, source_item_uids=source_item_uids
        )
        return [
            IngestPausedResponse(
                source_uid=source_uid,
                source_item_uid=uid,
                process_status=statuses[uid],
                message="Ingest pause requested, waiting for checkpoint"
                if statuses[uid] == SourceItemProcessStatus.PAUSE_REQUESTED
                else "No running ingest to pause",
            )
            for uid in source_item_uids
            if uid in statuses
        ]

    def resume_source_items(
        self,
        *,
        source_uid: str,
        source_item_uids: list[str],
        skip_uids: Set[str] = frozenset(),
    ) -> AsyncIterator[RAGSyncEvent]:
        return self._run_ingest(
            source_uid=source_uid,
            source_item_uids=source_item_uids,
            skip_uids=skip_uids,
            resume_only=True,
        )

    def ingest_source_items(
        self,
        *,
        source_uid: str,
        source_item_uids: list[str],
        skip_uids: Set[str] = frozenset(),
    ) -> AsyncIterator[RAGSyncEvent]:
        return self._run_ingest(
            source_uid=source_uid,
            source_item_uids=source_item_uids,
            skip_uids=skip_uids,
            resume_only=False,
        )

    async def _run_ingest(
        self,
        *,
        source_uid: str,
        source_item_uids: list[str],
        skip_uids: Set[str] = frozenset(),
        resume_only: bool,
    ) -> AsyncIterator[RAGSyncEvent]:
        ingest_log = logger.bind(source_uid=source_uid)
        ingest_log.bind(
            event="rag.ingest.started",
            source_item_count=len(source_item_uids),
        ).info("Document ingest run started")
        queue: asyncio.Queue[RAGSyncEvent | WorkerDone] = asyncio.Queue()

        # 输出开始事件
        yield RAGSyncEvent(
            event=RAGSyncEventType.SYNC_START,
            source_uid=source_uid,
            ingest_stage=IngestStage.LOADING,
            sync_progress=0.0,
            message="Document ingestion started",
        )

        async def worker(source_item_uid: str) -> None:
            """单个文档 ingest worker"""
            async with self._semaphore:
                with logger.contextualize(
                    source_uid=source_uid,
                    source_item_uid=source_item_uid,
                ):
                    # 领取前登记，删除方提交状态后即可等待本次写入退出
                    done = self._running[source_item_uid] = asyncio.Event()
                    try:
                        async for event in self._process_single_document(
                            source_uid=source_uid,
                            source_item_uid=source_item_uid,
                            resume_only=resume_only,
                        ):
                            await queue.put(event)
                    finally:
                        if self._running.get(source_item_uid) is done:
                            del self._running[source_item_uid]
                        done.set()
                        await queue.put(WorkerDone(source_item_uid=source_item_uid))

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
        completed = 0
        try:
            # 等待 worker 处理完成，同时输出事件
            while completed < len(tasks):
                event = await queue.get()

                if isinstance(event, WorkerDone):
                    completed += 1
                    continue

                if event.event == RAGSyncEventType.ITEM_COMPLETED:
                    counters.completed += 1
                    counters.indexed += 1
                elif event.event == RAGSyncEventType.ITEM_PAUSED:
                    counters.paused += 1
                elif event.event == RAGSyncEventType.ITEM_FAILED:
                    counters.failed += 1
                elif event.event == RAGSyncEventType.ITEM_SKIPPED:
                    counters.skipped += 1

                yield event
        finally:
            # 任务退出时先等待所有 worker 收尾，再由入口释放共享资源
            for task in tasks:
                if not task.done():
                    task.cancel()

            await asyncio.gather(*tasks, return_exceptions=True)

        ingest_log.bind(
            event="rag.ingest.completed",
            completed_count=counters.completed,
            failed_count=counters.failed,
        ).info("Document ingest run completed")

        # 发送处理队列结束事件
        yield RAGSyncEvent(
            event=RAGSyncEventType.SYNC_COMPLETE,
            source_uid=source_uid,
            ingest_stage=IngestStage.COMPLETED,
            sync_progress=1.0,
            counters=counters,
            message="Document ingest run completed",
        )

    async def _process_single_document(
        self,
        *,
        source_uid: str,
        source_item_uid: str,
        resume_only: bool = False,
    ) -> AsyncIterator[RAGSyncEvent]:
        claim = None
        try:
            result = await self.lifecycle.claim(
                source_uid=source_uid,
                source_item_uid=source_item_uid,
                resume_only=resume_only,
            )
            if not isinstance(result, IngestClaim):
                yield _skipped_event(source_uid, source_item_uid, result)
                return
            claim = result
            item_started_at = time.perf_counter()
            logger.bind(event="rag.ingest.item.started").info("Document ingest started")
            checkpoint = partial(self.lifecycle.checkpoint, claim)
            await checkpoint()
            yield RAGSyncEvent(
                event=RAGSyncEventType.ITEM_PROGRESS,
                source_uid=source_uid,
                source_item_uid=source_item_uid,
                source_item_status=SourceItemProcessStatus.PROCESSING,
                ingest_stage=IngestStage.LOADING,
                item_progress=0.01,
                message="Loading document",
            )
            document = await self.contents.load(claim)
            cached = document is not None
            if document is None:
                yield RAGSyncEvent(
                    event=RAGSyncEventType.ITEM_PROGRESS,
                    source_uid=source_uid,
                    source_item_uid=source_item_uid,
                    source_item_status=SourceItemProcessStatus.PROCESSING,
                    ingest_stage=IngestStage.PARSING,
                    item_progress=0.15,
                    message="Parsing document",
                )
                document = await self.contents.prepare_missing(
                    claim, checkpoint=checkpoint
                )
            await checkpoint()
            logger.bind(content_source="cached" if cached else "parsed").info(
                "Document content prepared"
            )
            async for progress in self.indexer.index(
                target=claim.target, document=document, checkpoint=checkpoint
            ):
                yield _to_index_event(
                    progress, source_uid=source_uid, source_item_uid=source_item_uid
                )
            await self.lifecycle.complete(claim)
        except DocumentPausedException:
            yield RAGSyncEvent(
                event=RAGSyncEventType.ITEM_PAUSED,
                source_uid=source_uid,
                source_item_uid=source_item_uid,
                source_item_status=SourceItemProcessStatus.PAUSED,
                ingest_stage=IngestStage.PAUSED,
                message="Document ingest paused",
            )
        except IngestClaimConflictError as conflict:
            yield _skipped_event(source_uid, source_item_uid, conflict.status)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            yield await self._failure_event(source_uid, source_item_uid, claim, exc)
        else:
            logger.bind(
                event="rag.ingest.item.completed",
                duration_ms=round((time.perf_counter() - item_started_at) * 1000, 3),
            ).info("Document ingest completed")
            yield RAGSyncEvent(
                event=RAGSyncEventType.ITEM_COMPLETED,
                source_uid=source_uid,
                source_item_uid=source_item_uid,
                source_item_status=SourceItemProcessStatus.COMPLETED,
                ingest_stage=IngestStage.COMPLETED,
                item_progress=1.0,
                message="Document ingest completed",
            )

    async def _failure_event(
        self,
        source_uid: str,
        source_item_uid: str,
        claim: IngestClaim | None,
        exc: Exception,
    ) -> RAGSyncEvent:
        error_id = uuid.uuid4().hex
        log = logger.bind(event="rag.ingest.item.failed", error_id=error_id)
        log.opt(exception=exc).error("Document ingest failed")
        failed_status = None
        if claim is not None:
            try:
                if await self.lifecycle.fail(claim):
                    failed_status = SourceItemProcessStatus.FAILED
            except Exception:
                log.exception("Could not persist document failure")
        return RAGSyncEvent(
            event=RAGSyncEventType.ITEM_FAILED,
            source_uid=source_uid,
            source_item_uid=source_item_uid,
            source_item_status=failed_status,
            ingest_stage=IngestStage.FAILED,
            message="Document ingest failed",
            error="Document ingest failed",
            error_id=error_id,
        )
