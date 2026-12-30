from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta, timezone
from math import ceil

from loguru import logger
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.exceptions import ChatPolicyError, VisitorDailyLimitError
from app.crud import VisitorQuotaCRUD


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
                quota = VisitorQuotaCRUD(session)
                # 等待写锁可能跨过午夜，取得锁后再确定计数日期
                await quota.acquire_write_lock()
                now = self.clock().astimezone(BEIJING)
                day = now.date()
                if not await quota.increment_if_available(day=day, ip=ip, limit=limit):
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
        # 清理失败不影响已提交的准入或次日计数
        self._last_cleanup = day
        try:
            async with self.session_factory() as session, session.begin():
                await VisitorQuotaCRUD(session).delete_before(day)
        except SQLAlchemyError as exc:
            logger.bind(error_type=type(exc).__name__).warning(
                "Visitor quota cleanup failed"
            )
