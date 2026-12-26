from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, SecretStr

from ..models import QuestionType


class BenchmarkSearchMode(StrEnum):
    FAST = "fast"
    ADAPTIVE = "adaptive"
    FULL = "full"


class QueryExpansionConfig(BaseModel):
    """Model connection used by Adaptive and Full retrieval."""

    provider: str
    model: str
    base_url: str | None = None
    api_key: SecretStr | None = Field(default=None, exclude=True)


class AppConfig(BaseModel):
    """TadaAsk indexing settings controlled by the benchmark."""

    chunk_size_tokens: int = 1000
    chunk_overlap_tokens: int = 150
    chunk_window_tokens: int = 200


class SearchConfig(BaseModel):
    """Hybrid search settings applied to every benchmark case."""

    top_k: int = 8
    rerank_enabled: bool = True
    fts_k: int = 30
    vector_k: int = 20
    rerank_k: int = 12


class RecallRunConfig(BaseModel):
    """Operator-controlled configuration for one recall run."""

    bundle_dir: Path
    workspace_dir: Path
    run_dir: Path
    mode: BenchmarkSearchMode
    rebuild_workspace: bool = False
    resume: bool = True
    case_ids: list[str] = Field(default_factory=list)
    requests_per_minute: int = Field(default=20, gt=0)
    max_model_calls_total: int | None = 100
    max_attempts: int = Field(default=3, gt=0)
    retry_base_seconds: float = Field(default=2.0, ge=0, allow_inf_nan=False)

    app: AppConfig = Field(default_factory=AppConfig)
    search: SearchConfig = Field(default_factory=SearchConfig)
    query_expansion: QueryExpansionConfig | None = None


class RetrievedChunk(BaseModel):
    """Stable retrieval result exposed by a benchmark runtime."""

    rank: int
    document_id: str | None
    chunk_id: int
    content: str
    rrf_score: float | None = None
    rerank_score: float | None = None


class RetrievalOutcome(BaseModel):
    """Application-neutral result of one retrieval request."""

    chunks: list[RetrievedChunk]
    model_call_attempts: int = 0


class RetrievalRecord(BaseModel):
    """Completed recall checkpoint for one case and search mode."""

    index_uid: str | None = None
    evaluation_fingerprint: str | None = None
    case_id: str
    dataset: str
    question_type: QuestionType
    mode: BenchmarkSearchMode
    query: str
    gold_document_ids: list[str]
    document_recall: dict[str, float]
    evidence_recall: dict[str, float]
    retrieved: list[RetrievedChunk]
    model_call_attempts: int = 0


class ModelCallRecord(BaseModel):
    """One persistent event in the controlled structured-model call log."""

    case_id: str
    mode: BenchmarkSearchMode
    attempt: int
    status: Literal["started", "succeeded", "failed"]
    timestamp: datetime
    error: str | None = None
