from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field

from app.core.constants import SearchMode
from app.rag.query_expand import ExpandedQuery


@dataclass(frozen=True)
class SearchSourceRef:
    id: int
    uid: str
    collection_name: str
    source_item_ids: list[int]


class HybridSearchOptions(BaseModel):
    mode: SearchMode = SearchMode.ADAPTIVE
    top_k: int = Field(default=8, ge=1)
    rerank_enabled: bool = True
    fts_k: int = Field(default=30, ge=0)
    vector_k: int = Field(default=20, ge=0)
    rerank_k: int = Field(default=12, ge=0)
    max_alternative_queries: int = Field(default=2, ge=0, le=10)
    max_keywords: int = Field(default=5, ge=0, le=20)

    rrf_k: int = 60
    vector_search_concurrency: int = 6
    min_candidates: int = 5
    min_common_overlap: int = 1
    min_rerank_overlap: int = 0
    min_rerank_score: float | None = 0.1
    min_rrf_score: float | None = None


@dataclass
class SearchHit:
    chunk_id: int
    vector_id: str
    content: str
    source_id: int
    source_uid: str
    source_name: str
    source_item_id: int
    source_item_uid: str
    title: str
    filename: str | None
    origin_url: str | None = None
    page_number: int | None = None
    section_header: str | None = None
    metadata: dict[str, Any] | None = None
    rrf_score: float | None = None
    rerank_score: float | None = None


@dataclass(frozen=True)
class RawSearchConfidence:
    hit_count: int
    common_overlap_count: int
    rerank_overlap_count: int


@dataclass
class SearchDebugInfo:
    expanded_queries: ExpandedQuery | None = None
    candidate_counts: dict[str, int] = field(default_factory=dict)
    latency_ms: dict[str, float] = field(default_factory=dict)
    confidence: RawSearchConfidence | None = None


@dataclass
class SearchResult:
    hits: list[SearchHit]
    execution_mode: SearchMode | None
    debug: SearchDebugInfo | None = None
