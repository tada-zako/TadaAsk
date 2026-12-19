from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.constants import SourceItemProcessStatus
from app.db.models import DocumentChunk, Source, SourceItem
from app.rag.fts import FTSProvider, FTSResult
from app.rag.search.models import SearchHit


@dataclass(frozen=True, kw_only=True)
class SQLiteSearchReader:
    session_factory: async_sessionmaker[AsyncSession]
    fts_provider: FTSProvider

    async def semantic_search(
        self, *, query: str, source_item_ids: list[int], limit: int
    ) -> list[FTSResult]:
        if not source_item_ids:
            return []
        async with self.session_factory() as session:
            return await self.fts_provider.semantic_search(
                session=session,
                user_query=query,
                source_item_ids=source_item_ids,
                limit=limit,
            )

    async def keywords_search(
        self, *, lex_queries: list[str], source_item_ids: list[int], limit: int
    ) -> list[FTSResult]:
        if not source_item_ids or not lex_queries:
            return []
        async with self.session_factory() as session:
            return await self.fts_provider.keywords_search(
                session=session,
                lex_queries=lex_queries,
                source_item_ids=source_item_ids,
                limit=limit,
            )

    async def get_chunk_ids_by_vector_ids(
        self, *, vector_ids: list[str], source_item_ids: list[int]
    ) -> dict[str, int]:
        if not source_item_ids or not vector_ids:
            return {}
        stmt = select(DocumentChunk.vector_id, DocumentChunk.id).where(
            DocumentChunk.vector_id.in_(vector_ids),
            DocumentChunk.source_item_id.in_(source_item_ids),
        )
        async with self.session_factory() as session:
            rows = await session.execute(stmt)
            return dict(rows.all())

    async def get_ranked_results_by_chunk_ids(
        self, *, chunk_ids: list[int], source_item_ids: list[int]
    ) -> list[SearchHit]:
        if not source_item_ids or not chunk_ids:
            return []
        stmt = (
            select(
                DocumentChunk.id.label("chunk_id"),
                DocumentChunk.vector_id,
                DocumentChunk.chunk_content.label("content"),
                DocumentChunk.page_number,
                DocumentChunk.section_header,
                DocumentChunk.metadata_json.label("metadata"),
                SourceItem.id.label("source_item_id"),
                SourceItem.uid.label("source_item_uid"),
                SourceItem.title,
                SourceItem.filename,
                SourceItem.origin_url,
                Source.id.label("source_id"),
                Source.uid.label("source_uid"),
                Source.source_name,
            )
            .join(SourceItem, DocumentChunk.source_item_id == SourceItem.id)
            .join(Source, SourceItem.source_id == Source.id)
            .where(
                DocumentChunk.id.in_(chunk_ids),
                SourceItem.id.in_(source_item_ids),
                SourceItem.status == SourceItemProcessStatus.COMPLETED,
            )
        )

        async with self.session_factory() as session:
            rows = await session.execute(stmt)
            row_map = {row["chunk_id"]: row for row in rows.mappings()}
            # 按融合排名恢复顺序，跳过已不可见的片段
            return [SearchHit(**row_map[cid]) for cid in chunk_ids if cid in row_map]
