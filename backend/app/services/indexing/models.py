from dataclasses import dataclass

from app.core.constants import SourceType
from app.rag.indexing import IndexTarget


@dataclass(frozen=True, kw_only=True)
class IngestClaim:
    source_uid: str
    source_item_uid: str
    source_type: SourceType
    target: IndexTarget
    title: str
    storage_key: str | None
    item_hash: str
