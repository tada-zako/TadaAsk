import asyncio
from collections.abc import Coroutine
from dataclasses import dataclass, field
from typing import Any

from loguru import logger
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


async def _wait_for_cleanup[T](operation: Coroutine[Any, Any, T]) -> T:
    # 线程中的存储操作无法中途停止，取消时仍须保留该条目的执行权
    task = asyncio.create_task(operation)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not task.cancelled() and (error := task.exception()) is not None:
            logger.opt(exception=error).error("Item cleanup failed during cancellation")
        raise


@dataclass(kw_only=True)
class SourceItemDeletionService:
    """手动删除与过期网页清理共享同一实例"""

    session_factory: async_sessionmaker[AsyncSession]
    vector_db: VectorDatabase
    file_storage: FileStorage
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
            target = await self._claim(source_uid, source_item_uid, stale)
            if target.vector_ids:
                await _wait_for_cleanup(
                    asyncio.to_thread(
                        self.vector_db.delete_data_from_collection,
                        collection_name=target.collection_name,
                        ids=target.vector_ids,
                    )
                )
            file_deleted = False
            if target.storage_key:
                try:
                    file_deleted = await _wait_for_cleanup(
                        self.file_storage.delete_file(key=target.storage_key)
                    )
                except FileNotFoundError:
                    pass
            await self._finish(source_uid, source_item_uid, target.item_id)
            return SourceItemDeleteResult(len(target.vector_ids), file_deleted)
        except (SourceItemMissingError, SourceItemDeleteConflictError):
            raise
        except Exception as exc:
            raise SourceItemDeletionError("Source item deletion failed") from exc
        finally:
            self._active.remove(key)

    async def _claim(
        self, source_uid: str, item_uid: str, stale: tuple[int, str] | None
    ) -> _DeletionTarget:
        allowed = [Status.PENDING, Status.FAILED, Status.COMPLETED]
        if stale is None:
            allowed.extend((Status.PAUSED, Status.DELETING))
        async with self.session_factory() as session, session.begin():
            crud = SourceCRUD(session)
            claimed = await crud.claim_source_item_for_deletion(
                source_uid=source_uid,
                source_item_uid=item_uid,
                allowed=allowed,
                stale=stale,
            )
            pair = await crud.get_source_and_item_by_uid(
                source_uid=source_uid, source_item_uid=item_uid
            )
            if pair is None:
                raise SourceItemMissingError("Source item not found")
            if not claimed:
                raise SourceItemDeleteConflictError(
                    "Source item is busy or has changed"
                )
            source, item = pair
            ids = await crud.list_vector_ids_by_source_item_id(source_item_id=item.id)
            return _DeletionTarget(
                item.id, source.collection_name, list(ids), item.storage_key
            )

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
