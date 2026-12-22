from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import delete, insert, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import DocumentChunk
from app.rag.indexing.models import IndexChunk


def _chunk_values(source_item_id: int, chunk: IndexChunk) -> dict[str, object]:
    return {
        "source_item_id": source_item_id,
        "vector_id": chunk.vector_id,
        "chunk_index": chunk.chunk_index,
        "chunk_hash": chunk.chunk_hash,
        "chunk_content": chunk.content,
        "chunk_tokens": chunk.tokens,
        "chunk_pos": chunk.pos,
        "page_number": chunk.page_number,
        "section_header": chunk.section_header,
        "metadata_json": chunk.metadata,
    }


@dataclass(frozen=True, kw_only=True)
class SQLiteIndexStore:
    session_factory: async_sessionmaker[AsyncSession]

    async def list_vector_ids(self, *, source_item_id: int) -> list[str]:
        async with self.session_factory() as session:
            stmt = select(DocumentChunk.vector_id).where(
                DocumentChunk.source_item_id == source_item_id
            )
            return list(await session.scalars(stmt))

    async def delete_chunks(self, *, source_item_id: int) -> None:
        async with self.session_factory() as session, session.begin():
            await session.execute(
                delete(DocumentChunk).where(
                    DocumentChunk.source_item_id == source_item_id
                )
            )

    async def insert_chunks(
        self,
        *,
        source_item_id: int,
        chunks: Sequence[IndexChunk],
    ) -> None:
        if not chunks:
            return
        rows = [_chunk_values(source_item_id, chunk) for chunk in chunks]
        async with self.session_factory() as session, session.begin():
            await session.execute(insert(DocumentChunk), rows)
