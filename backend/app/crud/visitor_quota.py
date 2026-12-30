from datetime import date

from sqlalchemy import delete, text
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import VisitorDailyRequest


class VisitorQuotaCRUD:
    """在调用方的短事务内操作访客日计数"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def acquire_write_lock(self) -> None:
        """作为当前事务的第一条语句取得 SQLite 写锁"""
        await self.session.execute(text("BEGIN IMMEDIATE"))

    async def increment_if_available(self, *, day: date, ip: str, limit: int) -> bool:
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
        return await self.session.scalar(stmt) is not None

    async def delete_before(self, day: date) -> None:
        await self.session.execute(
            delete(VisitorDailyRequest).where(VisitorDailyRequest.day < day)
        )
