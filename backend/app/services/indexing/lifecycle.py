from collections.abc import Sequence
from dataclasses import dataclass

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.constants import SourceItemProcessStatus as Status
from app.crud import SourceCRUD


ACTIVE_STATUSES = (Status.PROCESSING, Status.PAUSE_REQUESTED)


class IngestSourceMissing(LookupError):
    """来源在请求校验后被删除"""


@dataclass(frozen=True, kw_only=True)
class SourceItemLifecycle:
    session_factory: async_sessionmaker[AsyncSession]

    async def request_pause(
        self, *, source_uid: str, source_item_uids: Sequence[str]
    ) -> dict[str, Status]:
        if not source_item_uids:
            return {}
        async with self.session_factory.begin() as session:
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
