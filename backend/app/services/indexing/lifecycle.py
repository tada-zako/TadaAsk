from collections.abc import Sequence
from dataclasses import dataclass

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.constants import SourceItemProcessStatus as Status
from app.core.exceptions import DocumentPausedException
from app.crud import SourceCRUD
from app.rag.indexing import IndexTarget

from .models import IngestClaim, IngestStateChanged


CLAIMABLE_STATUSES = (Status.PENDING, Status.PAUSED, Status.FAILED)
ACTIVE_STATUSES = (Status.PROCESSING, Status.PAUSE_REQUESTED)
INDEX_BUSY_STATUSES = (*ACTIVE_STATUSES, Status.PAUSED)
CRAWL_REFRESH_STATUSES = (Status.PENDING, Status.FAILED, Status.COMPLETED)


class IngestSourceMissing(LookupError):
    """来源在请求校验后被删除"""


@dataclass(frozen=True, kw_only=True)
class SourceItemLifecycle:
    session_factory: async_sessionmaker[AsyncSession]

    async def claim(
        self, *, source_uid: str, source_item_uid: str, resume_only: bool = False
    ) -> IngestClaim | Status:
        async with self.session_factory() as session, session.begin():
            crud = SourceCRUD(session)
            acquired = await crud.claim_source_item_for_ingest(
                source_uid=source_uid,
                source_item_uid=source_item_uid,
                allowed_statuses=(Status.PAUSED,)
                if resume_only
                else CLAIMABLE_STATUSES,
            )
            pair = await crud.get_source_and_item_by_uid(
                source_uid=source_uid, source_item_uid=source_item_uid
            )
            if pair is None:
                raise LookupError(
                    f"Source item {source_item_uid} not found in {source_uid}"
                )
            source, item = pair
            if not acquired:
                return item.status
            return IngestClaim(
                source_uid=source.uid,
                source_item_uid=item.uid,
                source_type=source.source_type,
                title=item.title,
                storage_key=item.storage_key,
                item_hash=item.item_hash,
                target=IndexTarget(
                    source_item_id=item.id,
                    collection_name=source.collection_name,
                    filename=item.filename,
                    origin_url=item.origin_url,
                ),
            )

    async def request_pause(
        self, *, source_uid: str, source_item_uids: Sequence[str]
    ) -> dict[str, Status]:
        if not source_item_uids:
            return {}
        async with self.session_factory() as session, session.begin():
            crud = SourceCRUD(session)
            count = await crud.request_pause_for_items(
                source_uid=source_uid,
                item_uids=source_item_uids,
                expected=Status.PROCESSING,
                requested=Status.PAUSE_REQUESTED,
            )
            statuses = await crud.list_item_statuses(
                source_uid=source_uid, item_uids=source_item_uids
            )
            if not statuses and await crud.get_source_by_uid(source_uid) is None:
                raise IngestSourceMissing(source_uid)
        logger.bind(
            event="rag.ingest.pause_requested",
            source_uid=source_uid,
            source_item_count=count,
        ).info("Document ingest pause requested")
        return statuses

    async def _transition(
        self, claim: IngestClaim, *, allowed: Sequence[Status], status: Status
    ) -> bool:
        async with self.session_factory() as session, session.begin():
            return await SourceCRUD(session).try_transition_item(
                source_item_id=claim.target.source_item_id,
                source_item_uid=claim.source_item_uid,
                item_hash=claim.item_hash,
                allowed=allowed,
                status=status,
            )

    async def checkpoint(self, claim: IngestClaim) -> None:
        while True:
            async with self.session_factory() as session:
                state = await SourceCRUD(session).get_ingest_state(
                    source_item_id=claim.target.source_item_id,
                    source_item_uid=claim.source_item_uid,
                )
            if state is None:
                raise LookupError(f"Source item {claim.source_item_uid} not found")
            status, item_hash = state
            if item_hash != claim.item_hash or status not in ACTIVE_STATUSES:
                raise IngestStateChanged(status)
            if status == Status.PROCESSING:
                return
            # 确认暂停未命中时重新读取，不能沿用旧状态
            if await self._transition(
                claim, allowed=(Status.PAUSE_REQUESTED,), status=Status.PAUSED
            ):
                logger.bind(
                    event="rag.ingest.item.paused",
                    source_item_uid=claim.source_item_uid,
                ).info("Document ingest paused")
                raise DocumentPausedException(
                    f"Document {claim.source_item_uid} paused by user request"
                )

    async def complete(self, claim: IngestClaim) -> None:
        await self.checkpoint(claim)
        if not await self._transition(
            claim, allowed=(Status.PROCESSING,), status=Status.COMPLETED
        ):
            # 先确认晚到的暂停，即使重读又见处理中也不重复发布
            await self.checkpoint(claim)
            raise IngestStateChanged(Status.PROCESSING)

    async def fail(self, claim: IngestClaim) -> bool:
        return await self._transition(
            claim, allowed=ACTIVE_STATUSES, status=Status.FAILED
        )
