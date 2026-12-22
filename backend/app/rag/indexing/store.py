from collections.abc import Sequence
from typing import Protocol

from .models import IndexChunk


class IndexStore(Protocol):
    async def list_vector_ids(self, *, source_item_id: int) -> list[str]: ...

    async def delete_chunks(self, *, source_item_id: int) -> None: ...

    async def insert_chunks(
        self,
        *,
        source_item_id: int,
        chunks: Sequence[IndexChunk],
    ) -> None: ...
