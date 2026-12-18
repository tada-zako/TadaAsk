from sqlalchemy import select, and_
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Source, SourceItem, ProjectSourceLink
from app.core.constants import SourceItemProcessStatus


class RAGSearchCRUD:
    """RAG search 相关的 CRUD 操作"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def resolve_visitor_search_sources(self, project_id: int) -> list[Source]:
        """
        根据 project_id 获取当前项目下所有可用于游客搜索的 sources。
        过滤策略：
            - project_id 对应的 source
            - source.is_public = True
            - source 至少有一个 source_item.status = 'completed' 的数据项
            - source_item.status = 'completed'
        """

        stmt = (
            select(Source)
            .join(ProjectSourceLink, ProjectSourceLink.source_id == Source.id)
            .where(
                and_(
                    ProjectSourceLink.project_id == project_id,
                    Source.is_public,
                    Source.source_items.any(
                        SourceItem.status == SourceItemProcessStatus.COMPLETED
                    ),
                )
            )
            .options(
                selectinload(
                    Source.source_items.and_(
                        SourceItem.status == SourceItemProcessStatus.COMPLETED
                    )
                )
            )
        )

        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def resolve_admin_search_sources(
        self, source_uids: list[str]
    ) -> list[Source]:
        """
        根据 source_uids 获取对应的 sources，供 Admin 端搜索使用。
        过滤策略：
            - source.uid 在 source_uids 列表中
            - source 至少有一个 source_item.status = 'completed' 的数据项
            - source_item.status = 'completed'
        """

        stmt = (
            select(Source)
            .where(Source.uid.in_(source_uids))
            .where(
                Source.source_items.any(
                    SourceItem.status == SourceItemProcessStatus.COMPLETED
                )
            )
            .options(
                selectinload(
                    Source.source_items.and_(
                        SourceItem.status == SourceItemProcessStatus.COMPLETED
                    )
                )
            )
        )

        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def resolve_admin_project_sources(self, project_id: int) -> list[Source]:
        """
        根据 project_id 获取当前项目下所有可用于 Admin 搜索的 sources。
        Admin 项目上下文不要求 source.is_public，只要求 source 有已完成的数据项。
        """

        stmt = (
            select(Source)
            .join(ProjectSourceLink, ProjectSourceLink.source_id == Source.id)
            .where(
                and_(
                    ProjectSourceLink.project_id == project_id,
                    Source.source_items.any(
                        SourceItem.status == SourceItemProcessStatus.COMPLETED
                    ),
                )
            )
            .options(
                selectinload(
                    Source.source_items.and_(
                        SourceItem.status == SourceItemProcessStatus.COMPLETED
                    )
                )
            )
        )

        result = await self.session.execute(stmt)
        return list(result.scalars().all())
