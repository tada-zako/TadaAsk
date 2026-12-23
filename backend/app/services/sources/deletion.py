import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.constants import SourceItemProcessStatus as Status
from app.core.exceptions import (
    SourceItemDeleteConflictError,
    SourceItemDeletionError,
    SourceItemMissingError,
)
from app.crud import SourceCRUD
from app.rag import VectorDatabase
from app.storage import FileStorage
from app.utils.async_tasks import wait_for_storage


@dataclass(frozen=True)
class SourceItemDeleteResult:
    deleted_vector_count: int
    file_deleted: bool


@dataclass(frozen=True)
class _DeletionTarget:
    item_id: int
    collection_name: str
    vector_ids: list[str]
    storage_key: str | None


@dataclass(kw_only=True)
class SourceItemDeletionService:
    """手动删除与过期网页清理共享同一实例"""

    session_factory: async_sessionmaker[AsyncSession]
    vector_db: VectorDatabase
    file_storage: FileStorage
    wait_for_item: Callable[[str], Awaitable[None]]
    _active: set[tuple[str, str]] = field(default_factory=set, init=False)

    async def delete_source_item(
        self,
        *,
        source_uid: str,
        source_item_uid: str,
        stale: tuple[int, str] | None = None,
    ) -> SourceItemDeleteResult:
        key = (source_uid, source_item_uid)
        if key in self._active:
            raise SourceItemDeleteConflictError(
                "Source item deletion already in progress"
            )
        self._active.add(key)
        try:
            await self._mark_deleting(*key, stale=stale)
            if stale is None:
                # 当前批次可能还会提交片段映射，等它停写后再读取清单
                await self.wait_for_item(source_item_uid)
            target = await self._load_target(*key)
            file_deleted = await self._cleanup(target)
            await self._finish(source_uid, source_item_uid, target.item_id)
            return SourceItemDeleteResult(len(target.vector_ids), file_deleted)
        except ValueError as exc:
            raise SourceItemDeletionError("Source item deletion failed") from exc
        finally:
            self._active.remove(key)

    async def _mark_deleting(
        self, source_uid: str, item_uid: str, *, stale: tuple[int, str] | None
    ) -> None:
        allowed = (
            tuple(Status)
            if stale is None
            else (Status.PENDING, Status.FAILED, Status.COMPLETED)
        )
        async with self.session_factory() as session, session.begin():
            crud = SourceCRUD(session)
            claimed = await crud.claim_source_item_for_deletion(
                source_uid=source_uid,
                source_item_uid=item_uid,
                allowed=allowed,
                stale=stale,
            )
            if not claimed:
                if stale is None:
                    raise SourceItemMissingError("Source item not found")
                raise SourceItemDeleteConflictError("Stale item is busy or has changed")

    async def _load_target(self, source_uid: str, item_uid: str) -> _DeletionTarget:
        async with self.session_factory() as session:
            crud = SourceCRUD(session)
            pair = await crud.get_source_and_item_by_uid(
                source_uid=source_uid, source_item_uid=item_uid
            )
            if pair is None or pair[1].status != Status.DELETING:
                raise SourceItemDeletionError("Deletion target changed")
            source, item = pair
            ids = await crud.list_vector_ids_by_source_item_id(source_item_id=item.id)
            return _DeletionTarget(
                item.id, source.collection_name, list(ids), item.storage_key
            )

    async def _cleanup(self, target: _DeletionTarget) -> bool:
        if target.vector_ids:
            await wait_for_storage(
                asyncio.to_thread(
                    self.vector_db.delete_data_from_collection,
                    collection_name=target.collection_name,
                    ids=target.vector_ids,
                )
            )
        if target.storage_key:
            return await wait_for_storage(
                self.file_storage.delete_file(key=target.storage_key)
            )
        return False

    async def _finish(self, source_uid: str, item_uid: str, item_id: int) -> None:
        try:
            async with self.session_factory() as session, session.begin():
                deleted = await SourceCRUD(session).finish_source_item_deletion(
                    source_uid=source_uid,
                    source_item_uid=item_uid,
                    item_id=item_id,
                )
                if not deleted:
                    raise SourceItemDeletionError("Deletion target changed")
        except Exception:
            # 提交回执可能丢失，只按原 UID 查证，不再尝试写入
            async with self.session_factory() as session:
                if (
                    await SourceCRUD(session).get_source_item_by_uid(item_uid)
                    is not None
                ):
                    raise
