from typing import Sequence

from sqlalchemy import select, func, update, insert, literal
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Source, SourceItem, DocumentContent, DocumentChunk
from app.db.schemas import (
    SourceInternal,
    SourceUpdate,
    SourceWithItemsCount,
    SourceItemInternal,
    DocumentContentInternal,
)
from app.core.constants import SourceItemProcessStatus, SourceProcessStatus


class SourceCRUD:
    """数据源的 CRUD 操作"""

    def __init__(self, session: AsyncSession):
        self.session = session

    # =====================
    # Source 相关操作
    # =====================
    async def create_source(self, source_data: SourceInternal) -> Source:
        """创建新的数据源记录"""
        data = source_data.model_dump()
        if source_data.web_crawl_config is not None:
            # 避免 AnyHttpUrl 类型字段直接转换为 ORM 对象
            data["web_crawl_config"] = source_data.web_crawl_config.model_dump(
                mode="json"
            )

        new_source = Source(**data)
        self.session.add(new_source)
        await self.session.flush()  # 获取新数据源的 UID
        return new_source

    async def get_source_by_uid(self, source_uid: str) -> Source | None:
        """根据数据源 UID 获取数据源详情"""
        result = await self.session.execute(
            select(Source).where(Source.uid == source_uid)
        )
        return result.scalars().first()

    async def get_sources_by_uids(self, *, source_uids: list[str]) -> Sequence[Source]:
        """根据数据源 UID 列表批量获取数据源详情"""
        if not source_uids:
            return []

        result = await self.session.execute(
            select(Source).where(Source.uid.in_(source_uids))
        )
        return result.scalars().all()

    async def list_sources(
        self, *, limit: int = 10, offset: int = 0
    ) -> Sequence[Source]:
        """获取数据源列表，支持分页"""
        result = await self.session.execute(
            select(Source)
            .offset(offset)
            .limit(limit)
            .order_by(Source.created_at.desc())
        )
        return result.scalars().all()

    async def get_source_by_name(self, source_name: str) -> Source | None:
        """根据数据源名称获取数据源详情"""
        result = await self.session.execute(
            select(Source).where(Source.source_name == source_name)
        )
        return result.scalars().first()

    async def get_sources_with_items_count(
        self, *, limit: int = 5, offset: int = 0
    ) -> list[SourceWithItemsCount]:
        """获取附带数据项数量的数据源列表"""
        result = await self.session.execute(
            select(
                Source,
                func.count(SourceItem.id).label("items_count"),
            )
            .outerjoin(SourceItem, Source.id == SourceItem.source_id)
            .group_by(Source.uid)
            .offset(offset)
            .limit(limit)
            .order_by(Source.created_at.desc())
        )
        source_with_counts = []
        for source, items_count in result.all():
            source.items_count = items_count  # 动态添加 items_count 属性
            source_with_counts.append(SourceWithItemsCount.model_validate(source))

        return source_with_counts

    async def delete_source_by_id(self, source_id: int) -> bool:
        """根据数据源 ID 删除数据源，返回是否删除成功"""
        result = await self.session.execute(
            select(Source).where(Source.id == source_id)
        )
        source = result.scalars().first()
        if source:
            await self.session.delete(source)
            return True
        return False

    async def update_source(
        self,
        *,
        source: Source,
        source_data: SourceUpdate,
        reset_status: SourceProcessStatus | None = None,
    ) -> Source:
        """更新数据源基础信息"""
        data = source_data.model_dump(exclude_unset=True, mode="json")
        for key, value in data.items():
            setattr(source, key, value)

        if reset_status is not None:
            source.status = reset_status

        await self.session.flush()
        # updated_at 由数据库/SQL 表达式更新，返回前显式刷新避免 Pydantic 触发 async lazy load。
        await self.session.refresh(source, attribute_names=["updated_at"])
        return source

    async def update_source_status(
        self, source: Source, new_status: SourceProcessStatus
    ) -> Source:
        """更新数据源的处理状态"""
        source.status = new_status
        return source

    async def count_source_items_by_source_id(self, *, source_id: int) -> int:
        """统计数据源下的数据项数量"""
        result = await self.session.execute(
            select(func.count(SourceItem.id)).where(SourceItem.source_id == source_id)
        )
        return result.scalar_one()

    # =====================
    # SourceItem 相关操作
    # =====================
    async def get_source_item_by_id(self, item_id: int) -> SourceItem | None:
        """根据数据项 ID 获取数据项详情"""
        result = await self.session.execute(
            select(SourceItem).where(SourceItem.id == item_id)
        )
        return result.scalars().first()

    async def get_source_item_by_uid(self, item_uid: str) -> SourceItem | None:
        """根据数据项 UID 获取数据项详情"""
        result = await self.session.execute(
            select(SourceItem).where(SourceItem.uid == item_uid)
        )
        return result.scalars().first()

    async def get_source_item_by_uid_for_source(
        self, source_id: int, item_uid: str
    ) -> SourceItem | None:
        """根据数据项 UID 和数据源 ID 获取数据项详情"""
        result = await self.session.execute(
            select(SourceItem).where(
                SourceItem.uid == item_uid,
                SourceItem.source_id == source_id,
            )
        )
        return result.scalars().first()

    async def get_source_item_by_uid_for_source_uid(
        self, source_uid: str, item_uid: str
    ) -> SourceItem | None:
        """根据数据项 UID 和数据源 UID 获取数据项详情"""
        result = await self.session.execute(
            select(SourceItem)
            .join(Source, Source.id == SourceItem.source_id)
            .where(
                SourceItem.uid == item_uid,
                Source.uid == source_uid,
            )
        )
        return result.scalars().first()

    async def get_source_item_by_item_key(
        self, *, source: Source, item_key: str
    ) -> SourceItem | None:
        """根据 item_key 获取数据项详情"""
        result = await self.session.execute(
            select(SourceItem).where(
                SourceItem.item_key == item_key,
                SourceItem.source_id == source.id,
            )
        )
        return result.scalars().first()

    async def add_source_items(
        self,
        source: Source,
        items_data: list[SourceItemInternal],
    ) -> Sequence[SourceItem]:
        """为指定数据源创建数据项"""
        new_items = []
        for item_data in items_data:
            new_item = SourceItem(
                source_id=source.id,
                **item_data.model_dump(),
            )
            # 避免访问 source.source_items 触发 async ORM 关系懒加载。
            self.session.add(new_item)
            new_items.append(new_item)

        await self.session.flush()  # 获取新数据项的完整字段
        return new_items

    async def upsert_source_item_by_item_key(
        self,
        source: Source,
        item_data: SourceItemInternal,
    ) -> SourceItem:
        """根据 item_key 更新或插入数据项"""
        result = await self.session.execute(
            select(SourceItem).where(
                SourceItem.item_key == item_data.item_key,
                SourceItem.source_id == source.id,
            )
        )
        existing_item = result.scalars().first()

        if existing_item:
            # 更新现有数据项的字段
            for key, value in item_data.model_dump(exclude_unset=True).items():
                setattr(existing_item, key, value)
            return existing_item
        else:
            # 创建新数据项
            new_item = SourceItem(source_id=source.id, **item_data.model_dump())
            self.session.add(new_item)
            await self.session.flush()  # 获取新数据项的完整字段
            return new_item

    async def delete_source_item_by_id(self, item_id: int) -> bool:
        """根据数据项 ID 删除数据项，返回是否删除成功"""
        result = await self.session.execute(
            select(SourceItem).where(SourceItem.id == item_id)
        )
        item = result.scalars().first()
        if item:
            await self.session.delete(item)
            return True
        return False

    async def list_source_items_by_source_id(
        self, *, source_id: int, limit: int = 15, offset: int = 0
    ) -> Sequence[SourceItem]:
        """根据数据源 ID 获取数据项列表"""
        result = await self.session.execute(
            select(SourceItem)
            .where(SourceItem.source_id == source_id)
            .offset(offset)
            .limit(limit)
            .order_by(SourceItem.updated_at.desc())
        )
        return result.scalars().all()

    async def get_source_item_metadata_by_source_id(
        self, *, source_id: int
    ) -> dict[str, dict | None]:
        """按 item_key 返回数据源下全部数据项的元数据"""
        result = await self.session.execute(
            select(SourceItem.item_key, SourceItem.metadata_json).where(
                SourceItem.source_id == source_id
            )
        )
        return dict(result.all())

    async def list_source_items_not_in_item_keys(
        self, *, source_id: int, item_keys: set[str]
    ) -> Sequence[SourceItem]:
        """获取指定 source 下不属于当前 item_key 集合的数据项。"""
        stmt = select(SourceItem).where(SourceItem.source_id == source_id)
        if item_keys:
            stmt = stmt.where(~SourceItem.item_key.in_(list(item_keys)))

        result = await self.session.execute(stmt)
        return result.scalars().all()

    async def list_source_item_filenames_by_source_id(
        self, *, source_id: int
    ) -> Sequence[str]:
        """根据数据源 ID 获取数据项的文件名列表"""
        stmt = select(SourceItem.filename).where(SourceItem.source_id == source_id)

        result = await self.session.execute(stmt)
        filenames = result.scalars().all()
        return [name for name in filenames if name is not None]

    async def list_source_item_storage_keys_by_source_id(
        self, *, source_id: int
    ) -> Sequence[str]:
        """根据数据源 ID 获取本地存储 key 列表"""
        stmt = select(SourceItem.storage_key).where(
            SourceItem.source_id == source_id,
            SourceItem.storage_key.is_not(None),
        )
        result = await self.session.execute(stmt)
        storage_keys = result.scalars().all()
        return [key for key in storage_keys if key is not None]

    async def get_source_items_by_uids_for_source(
        self, source_id: int, item_uids: list[str]
    ) -> Sequence[SourceItem]:
        """基于数据源 ID 和数据项 UID 列表获取数据项详情列表"""
        if not item_uids:
            return []

        result = await self.session.execute(
            select(SourceItem).where(
                SourceItem.source_id == source_id,
                SourceItem.uid.in_(item_uids),
            )
        )
        return result.scalars().all()

    async def update_source_item_status(
        self, source_item: SourceItem, new_status: SourceItemProcessStatus
    ) -> SourceItem:
        """更新数据项的处理状态"""
        source_item.status = new_status
        return source_item

    async def rename_source_item(
        self,
        *,
        source_item: SourceItem,
        title: str,
        filename: str | None = None,
    ) -> SourceItem:
        """更新数据项展示名称，不改变 storage_key 或物理文件"""
        source_item.title = title
        if filename is not None:
            # local file 类型 source 额外修改 filename 字段
            source_item.filename = filename

        await self.session.flush()
        # updated_at 由数据库/SQL 表达式更新，返回前显式刷新避免 Pydantic 触发 async lazy load。
        await self.session.refresh(source_item, attribute_names=["updated_at"])
        return source_item

    async def request_pause_for_items(
        self,
        *,
        source_uid: str,
        item_uids: Sequence[str],
        expected: SourceItemProcessStatus,
        requested: SourceItemProcessStatus,
    ) -> int:
        stmt = (
            update(SourceItem)
            .where(
                SourceItem.source_id
                == select(Source.id).where(Source.uid == source_uid).scalar_subquery(),
                SourceItem.uid.in_(item_uids),
                SourceItem.status == expected,
            )
            .values(status=requested)
            .execution_options(synchronize_session=False)
        )
        result = await self.session.execute(stmt)
        return result.rowcount  # type: ignore[attr-defined]

    async def list_item_statuses(
        self, *, source_uid: str, item_uids: Sequence[str]
    ) -> dict[str, SourceItemProcessStatus]:
        stmt = (
            select(SourceItem.uid, SourceItem.status)
            .join(Source, SourceItem.source_id == Source.id)
            .where(Source.uid == source_uid, SourceItem.uid.in_(item_uids))
        )
        return dict((await self.session.execute(stmt)).tuples().all())

    async def bulk_update_source_items_status(
        self,
        source: Source,
        source_item_uids: list[str],
    ) -> None:
        """
        根据数据源和数据项 UID 列表批量更新数据项的处理状态为 PAUSE_REQUESTED
        """
        stmt = (
            update(SourceItem)
            .where(
                SourceItem.source_id == source.id,
                SourceItem.uid.in_(source_item_uids),
                SourceItem.status == SourceItemProcessStatus.PROCESSING,
            )
            .values(status=SourceItemProcessStatus.PAUSE_REQUESTED)
            .execution_options(synchronize_session=False)
        )
        await self.session.execute(stmt)

    async def claim_source_item_for_ingest(
        self,
        *,
        source_uid: str,
        source_item_uid: str,
        allowed_statuses: Sequence[SourceItemProcessStatus],
    ) -> bool:
        """
        声明 source_item 进入 ingest 流程；
        确保并发请求同一个 source_item_uid 时，
        只有一个请求能成功 claim 到该数据项进行处理
        """
        source_id_stmt = (
            select(Source.id).where(Source.uid == source_uid).scalar_subquery()
        )
        stmt = (
            update(SourceItem)
            .where(
                SourceItem.uid == source_item_uid,
                SourceItem.source_id == (source_id_stmt),
                SourceItem.status.in_(allowed_statuses),
            )
            .values(status=SourceItemProcessStatus.PROCESSING)
        )
        result = await self.session.execute(stmt)
        return result.rowcount == 1  # type: ignore[attr-defined]

    async def get_ingest_state(
        self, *, source_item_id: int, source_item_uid: str
    ) -> tuple[SourceItemProcessStatus, str] | None:
        stmt = select(SourceItem.status, SourceItem.item_hash).where(
            SourceItem.id == source_item_id, SourceItem.uid == source_item_uid
        )
        row = (await self.session.execute(stmt)).one_or_none()
        return (row.status, row.item_hash) if row is not None else None

    async def try_transition_item(
        self,
        *,
        source_item_id: int,
        source_item_uid: str,
        item_hash: str,
        allowed: Sequence[SourceItemProcessStatus],
        status: SourceItemProcessStatus,
    ) -> bool:
        stmt = (
            update(SourceItem)
            .where(
                SourceItem.id == source_item_id,
                SourceItem.uid == source_item_uid,
                SourceItem.item_hash == item_hash,
                SourceItem.status.in_(allowed),
            )
            .values(status=status)
            .execution_options(synchronize_session=False)
        )
        result = await self.session.execute(stmt)
        return result.rowcount == 1  # type: ignore[attr-defined]

    async def update_crawled_item_if_idle(
        self,
        *,
        source_item_id: int,
        item_hash: str,
        allowed: Sequence[SourceItemProcessStatus],
        values: dict[str, object],
    ) -> bool:
        stmt = (
            update(SourceItem)
            .where(
                SourceItem.id == source_item_id,
                SourceItem.item_hash == item_hash,
                SourceItem.status.in_(allowed),
            )
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        result = await self.session.execute(stmt)
        return result.rowcount == 1  # type: ignore[attr-defined]

    async def list_vector_ids_by_source_item_id(
        self, source_item_id: int
    ) -> Sequence[str]:
        """根据数据项 ID 获取关联的向量 ID 列表"""
        result = await self.session.execute(
            select(DocumentChunk.vector_id).where(
                DocumentChunk.source_item_id == source_item_id
            )
        )
        return result.scalars().all()

    async def get_source_and_item_by_uid(
        self, *, source_uid: str, source_item_uid: str
    ) -> tuple[Source, SourceItem] | None:
        """根据数据源 UID 和数据项 UID 获取数据源和数据项详情"""
        result = await self.session.execute(
            select(Source, SourceItem)
            .join(SourceItem, SourceItem.source_id == Source.id)
            .where(
                Source.uid == source_uid,
                SourceItem.uid == source_item_uid,
            )
        )
        row = result.first()
        if row:
            return tuple(row)
        return None

    async def get_source_and_item_with_content_by_uid(
        self, *, source_uid: str, source_item_uid: str
    ) -> tuple[Source, SourceItem] | None:
        """根据数据源 UID 和数据项 UID 获取数据源和数据项详情，包含 document_content"""
        result = await self.session.execute(
            select(Source, SourceItem)
            .join(SourceItem, SourceItem.source_id == Source.id)
            .options(
                selectinload(SourceItem.document_content)
            )  # 级联加载 document_content
            .where(
                Source.uid == source_uid,
                SourceItem.uid == source_item_uid,
            )
        )
        row = result.first()
        if row:
            return tuple(row)
        return None

    # =====================
    # DocumentContent 相关操作
    # =====================
    async def get_document_content(
        self, *, source_item_id: int
    ) -> DocumentContentInternal | None:
        stmt = select(DocumentContent.content, DocumentContent.metadata_json).where(
            DocumentContent.source_item_id == source_item_id
        )
        row = (await self.session.execute(stmt)).one_or_none()
        if row is None:
            return None
        return DocumentContentInternal(
            content=row.content, metadata_json=row.metadata_json
        )

    async def insert_missing_content(
        self,
        *,
        source_item_id: int,
        source_item_uid: str,
        item_hash: str,
        allowed: Sequence[SourceItemProcessStatus],
        data: DocumentContentInternal,
    ) -> bool:
        # 同一条语句校验条目快照和正文缺失条件，避免覆盖并发提交的正文
        existing = (
            select(DocumentContent.id)
            .where(DocumentContent.source_item_id == source_item_id)
            .exists()
        )
        candidate = select(
            SourceItem.id,
            literal(data.content),
            literal(data.metadata_json, type_=DocumentContent.metadata_json.type),
        ).where(
            SourceItem.id == source_item_id,
            SourceItem.uid == source_item_uid,
            SourceItem.item_hash == item_hash,
            SourceItem.status.in_(allowed),
            ~existing,
        )
        stmt = insert(DocumentContent).from_select(
            ["source_item_id", "content", "metadata_json"], candidate
        )
        result = await self.session.execute(stmt)
        return result.rowcount == 1  # type: ignore[attr-defined]

    async def upsert_document_content(
        self,
        source_item: SourceItem,
        content_data: DocumentContentInternal,
    ) -> None:
        """
        更新或插入数据项的 document_content
        """
        stmt = select(DocumentContent).where(
            DocumentContent.source_item_id == source_item.id
        )
        existing_content = (await self.session.scalars(stmt)).one_or_none()

        if existing_content:
            for key, value in content_data.model_dump(exclude_unset=True).items():
                setattr(existing_content, key, value)
        else:
            self.session.add(
                DocumentContent(
                    source_item_id=source_item.id, **content_data.model_dump()
                )
            )
