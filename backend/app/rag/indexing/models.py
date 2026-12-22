from dataclasses import dataclass
from enum import StrEnum


@dataclass(frozen=True, kw_only=True)
class IndexTarget:
    source_item_id: int
    collection_name: str
    filename: str | None = None
    origin_url: str | None = None


class IndexStage(StrEnum):
    SPLITTING = "splitting"
    PREPARING = "preparing"
    BATCH_WRITTEN = "batch_written"


@dataclass(frozen=True, kw_only=True)
class IndexProgress:
    stage: IndexStage
    total_batches: int | None = None
    completed_batches: int = 0


@dataclass(frozen=True, kw_only=True)
class IndexChunk:
    vector_id: str
    chunk_index: int
    chunk_hash: str
    content: str
    tokens: str
    pos: int
    page_number: int | None = None
    section_header: str | None = None
    metadata: dict[str, str | int | None] | None = None
