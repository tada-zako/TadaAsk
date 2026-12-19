from typing import Protocol

from app.rag.fts import FTSResult
from .models import SearchHit


class SearchReader(Protocol):
    async def semantic_search(
        self, *, query: str, source_item_ids: list[int], limit: int
    ) -> list[FTSResult]: ...

    async def keywords_search(
        self, *, lex_queries: list[str], source_item_ids: list[int], limit: int
    ) -> list[FTSResult]: ...

    async def get_chunk_ids_by_vector_ids(
        self, *, vector_ids: list[str], source_item_ids: list[int]
    ) -> dict[str, int]: ...

    async def get_ranked_results_by_chunk_ids(
        self, *, chunk_ids: list[int], source_item_ids: list[int]
    ) -> list[SearchHit]: ...
