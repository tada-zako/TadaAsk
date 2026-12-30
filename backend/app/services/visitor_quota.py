from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta, timezone
from math import ceil

from loguru import logger
from sqlalchemy import delete, text
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.exceptions import ChatPolicyError, VisitorDailyLimitError
from app.db.models import VisitorDailyRequest


BEIJING = timezone(timedelta(hours=8))


def utc_now() -> datetime:
    return datetime.now(UTC)


class VisitorQuota:
    """在独立短事务内按自然日限制访客提问"""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Callable[[], datetime] = utc_now,
    ):
        self.session_factory = session_factory
        self.clock = clock
        self._last_cleanup: date | None = None

    async def accept(self, *, ip: str, limit: int) -> None:
        try:
            async with self.session_factory() as session, session.begin():
                # 先获得 SQLite 写锁，避免等待期间跨过午夜仍使用前一天的额度
                await session.execute(text("BEGIN IMMEDIATE"))
                now = self.clock().astimezone(BEIJING)
                day = now.date()
                table = VisitorDailyRequest
                stmt = (
                    insert(table)
                    .values(day=day, ip=ip, accepted=1)
                    .on_conflict_do_update(
                        index_elements=[table.day, table.ip],
                        set_={"accepted": table.accepted + 1},
                        where=table.accepted < limit,
                    )
                    .returning(table.accepted)
                )
                if await session.scalar(stmt) is None:
                    midnight = datetime.combine(
                        day + timedelta(days=1), time.min, BEIJING
                    )
                    raise VisitorDailyLimitError(
                        retry_after_seconds=ceil((midnight - now).total_seconds()),
                        message="Today's question limit for this network has been reached.",
                    )
        except SQLAlchemyError as exc:
            logger.bind(error_type=type(exc).__name__).error(
                "Visitor quota write failed"
            )
            raise ChatPolicyError() from None

        if self._last_cleanup != day:
            await self._clean_expired(day)

    async def _clean_expired(self, day: date) -> None:
        # 复合主键以日期开头，清理失败不影响已提交的准入或次日计数
        self._last_cleanup = day
        try:
            async with self.session_factory() as session, session.begin():
                await session.execute(
                    delete(VisitorDailyRequest).where(VisitorDailyRequest.day < day)
                )
        except SQLAlchemyError as exc:
            logger.bind(error_type=type(exc).__name__).warning(
                "Visitor quota cleanup failed"
            )
