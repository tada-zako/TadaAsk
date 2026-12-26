from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Sequence, TypeVar, cast

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from pydantic import BaseModel

from ..models import BenchmarkDocument
from .control import ModelCallController, ModelCallLimitReached
from .schemas import (
    BenchmarkSearchMode,
    QueryExpansionConfig,
    RecallRunConfig,
    RetrievalOutcome,
    RetrievedChunk,
    SearchConfig,
)

if TYPE_CHECKING:
    from app.rag.runtime import RAGRuntime
    from app.providers.base import Message, ModelSettings
    from app.providers.factory import FullCompleter
    from app.rag import VectorDatabase
    from app.services.indexing import SourceItemIndexingService
    from app.rag.search import HybridSearch, SearchSourceRef
    from app.storage import FileStorage


BACKEND_ROOT = Path(__file__).resolve().parents[3]
DATA_ROOT = BACKEND_ROOT / "data" / "benchmarks" / "rag"
ResultModel = TypeVar("ResultModel", bound=BaseModel)


class RetrievalLimitReached(RuntimeError):
    """Signal that the adapter exhausted its configured model-call budget."""


class _ControlledCompleter:
    """Route App structured completions through benchmark call controls."""

    def __init__(
        self,
        completer: FullCompleter,
        controller: ModelCallController,
        *,
        case_id: str,
        mode: BenchmarkSearchMode,
    ) -> None:
        self._completer = completer
        self._controller = controller
        self._case_id = case_id
        self._mode = mode

    @property
    def model_name(self) -> str:
        return self._completer.model_name

    @property
    def provider_name(self) -> str:
        return self._completer.provider_name

    async def complete_structured(
        self,
        *,
        messages: list[Message],
        model_settings: ModelSettings,
        schema: type[ResultModel],
    ) -> ResultModel:
        async def invoke() -> ResultModel:
            return await self._completer.complete_structured(
                messages=messages,
                model_settings=model_settings,
                schema=schema,
            )

        return await self._controller.execute(
            case_id=self._case_id,
            mode=self._mode,
            invoke=invoke,
        )


class TadaAskRuntime:
    """TadaAsk adapter consumed by the recall execution layer."""

    def __init__(
        self,
        *,
        workspace_dir: Path,
        mode: BenchmarkSearchMode,
        search: SearchConfig,
        session_factory: async_sessionmaker[AsyncSession],
        vector_db: VectorDatabase,
        file_storage: FileStorage,
        indexing_service: SourceItemIndexingService,
        search_service: HybridSearch,
        completer: FullCompleter | None,
        model_calls: ModelCallController | None,
    ) -> None:
        self._workspace_dir = workspace_dir
        self._mode = mode
        self._search = search
        self._session_factory = session_factory
        self._vector_db = vector_db
        self._file_storage = file_storage
        self._indexing_service = indexing_service
        self._search_service = search_service
        self._completer = completer
        self._model_calls = model_calls
        self._source_ref: SearchSourceRef | None = None
        self._document_id_by_source_item_uid: dict[str, str] = {}

    @classmethod
    @asynccontextmanager
    async def open(cls, config: RecallRunConfig) -> AsyncIterator["TadaAskRuntime"]:
        from app.core.config import Settings
        from app.rag.runtime import RAGRuntime

        if config.rebuild_workspace and config.workspace_dir.exists():
            config.workspace_dir.relative_to(DATA_ROOT)
            if config.workspace_dir == DATA_ROOT:
                raise ValueError("benchmark workspace must be below the RAG data root")
            shutil.rmtree(config.workspace_dir)
        # 只覆盖当前工作区配置，不修改进程环境或其他实例
        settings = Settings(
            sqlite_database_path=str(config.workspace_dir / "database" / "sqlite.db"),
            upload_folder_path=str(config.workspace_dir / "storage"),
            chromadb_path=str(config.workspace_dir / "vector"),
            **config.app.model_dump(),
        )
        config.run_dir.mkdir(parents=True, exist_ok=True)
        async with RAGRuntime.open(settings=settings, migrate=True) as rag:
            yield cls._build(config, rag)

    @classmethod
    def _build(cls, config: RecallRunConfig, rag: RAGRuntime) -> "TadaAskRuntime":
        from app.ingestion.parser import create_default_file_parser_factory
        from app.services.indexing import (
            DocumentContentService,
            SourceItemLifecycle,
            SourceItemIndexingService,
        )

        resources = rag.resources
        sessions = resources.database.session_factory
        indexing_service = SourceItemIndexingService(
            lifecycle=SourceItemLifecycle(session_factory=sessions),
            contents=DocumentContentService(
                session_factory=sessions,
                file_storage=resources.file_storage,
                file_parser_factory=create_default_file_parser_factory(),
            ),
            indexer=rag.indexer,
        )
        if config.mode == BenchmarkSearchMode.FAST:
            model_calls = None
            completer = None
        else:
            model_calls = ModelCallController(
                log_path=config.run_dir / "model-calls.jsonl",
                requests_per_minute=config.requests_per_minute,
                max_calls_total=config.max_model_calls_total,
                max_attempts=config.max_attempts,
                retry_base_seconds=config.retry_base_seconds,
            )
            completer = cls._create_completer(
                cast(QueryExpansionConfig, config.query_expansion)
            )
        return cls(
            workspace_dir=config.workspace_dir,
            mode=config.mode,
            search=config.search,
            session_factory=sessions,
            vector_db=resources.vector_db,
            file_storage=resources.file_storage,
            indexing_service=indexing_service,
            search_service=rag.searcher,
            completer=completer,
            model_calls=model_calls,
        )

    @property
    def model_call_attempts(self) -> int:
        """Return persisted model attempts for the current run directory."""
        return self._model_calls.total_attempts if self._model_calls is not None else 0

    @staticmethod
    def _create_completer(config: QueryExpansionConfig) -> FullCompleter:
        """Create an App FullCompleter from operator-managed model settings."""
        from app.db.schemas import ModelProfileRead, ProviderWithModelInternalRead
        from app.providers.factory import completer_factory

        now = datetime.now(UTC)
        provider_with_model = ProviderWithModelInternalRead(
            uid="rag-benchmark-provider",
            name=config.provider,
            base_url=config.base_url,
            api_key=config.api_key,
            created_at=now,
            updated_at=now,
            model_profile=ModelProfileRead(
                uid="rag-benchmark-query-expansion-model",
                model=config.model,
                created_at=now,
                updated_at=now,
            ),
        )
        return completer_factory(provider_with_model)

    async def prepare_corpus(
        self,
        *,
        bundle_dir: Path,
        documents: Sequence[BenchmarkDocument],
    ) -> None:
        """Reuse a prepared App index or materialize the controlled corpus."""
        from app.rag.search import SearchSourceRef

        index_path = self._workspace_dir / "index.json"
        if index_path.is_file():
            index = json.loads(index_path.read_text(encoding="utf-8"))
        else:
            index = await self._materialize_index(
                bundle_dir=bundle_dir,
                documents=documents,
            )

        self._document_id_by_source_item_uid = {
            str(item["uid"]): document_id
            for document_id, item in index["documents"].items()
        }
        self._source_ref = SearchSourceRef(
            id=index["source"]["id"],
            uid=index["source"]["uid"],
            collection_name=index["source"]["collection_name"],
            source_item_ids=[item["id"] for item in index["documents"].values()],
        )

    async def _materialize_index(
        self,
        *,
        bundle_dir: Path,
        documents: Sequence[BenchmarkDocument],
    ) -> dict[str, Any]:
        """Create Source/SourceItems through App services and index the corpus."""
        from app.core.constants import RAGSyncEventType, SourceType
        from app.crud import SourceCRUD
        from app.db.schemas import SourceInternal
        from app.services.source_file import store_source_file
        from app.utils.async_tasks import wait_for_storage

        source_data = SourceInternal(
            source_name="TadaAsk RAG benchmark", source_type=SourceType.LOCAL_FILE
        )
        if len({doc.id for doc in documents}) != len(documents):
            raise ValueError("Duplicate benchmark document id")
        incomplete = "Incomplete benchmark index. Rebuild the workspace before retrying"
        async with self._session_factory() as session:
            if await SourceCRUD(session).get_source_by_name(source_data.source_name):
                raise RuntimeError(incomplete)

        # 旧版可能在提交前失败，只留下原件
        storage_dir = self._workspace_dir / "storage"
        if storage_dir.is_dir() and any(storage_dir.iterdir()):
            raise RuntimeError(incomplete)

        # 独占创建临时清单，失败时保留标记，阻止在残缺工作区继续建库
        pending = self._workspace_dir / "index.json.tmp"
        try:
            pending.touch(exist_ok=False)
        except FileExistsError as exc:
            raise RuntimeError(incomplete) from exc

        await wait_for_storage(
            asyncio.to_thread(
                self._vector_db.create_collection,
                collection_name=source_data.collection_name,
            )
        )
        items = []
        for doc in documents:
            path = bundle_dir / doc.relative_path
            content = await asyncio.to_thread(path.read_bytes)
            item = await wait_for_storage(
                store_source_file(
                    file_storage=self._file_storage,
                    filename=f"{doc.id}{path.suffix.lower()}",
                    content=content,
                )
            )
            items.append(item)

        async with self._session_factory() as session, session.begin():
            crud = SourceCRUD(session)
            source = await crud.create_source(source_data=source_data)
            rows = await crud.add_source_items(source=source, items_data=items)
            source_ref = {
                "id": source.id,
                "uid": source.uid,
                "collection_name": source.collection_name,
            }
            item_by_document = {
                doc.id: {"id": row.id, "uid": row.uid}
                for doc, row in zip(documents, rows, strict=True)
            }

        final_counters = None
        async for event in self._indexing_service.ingest_source_items(
            source_uid=str(source_ref["uid"]),
            source_item_uids=[str(item["uid"]) for item in item_by_document.values()],
        ):
            if event.event == RAGSyncEventType.SYNC_COMPLETE:
                final_counters = event.counters

        expected = len(documents)
        if (
            final_counters is None
            or final_counters.completed != expected
            or final_counters.failed
            or final_counters.paused
            or final_counters.skipped
        ):
            raise RuntimeError(
                f"benchmark document indexing incomplete: expected={expected}, "
                f"counters={final_counters}. Rebuild the workspace before retrying"
            )

        index = {"source": source_ref, "documents": item_by_document}
        pending.write_text(
            json.dumps(index, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        pending.replace(self._workspace_dir / "index.json")
        return index

    async def retrieve(
        self,
        *,
        case_id: str,
        query: str,
    ) -> RetrievalOutcome:
        """Run App Hybrid Search and map results to the benchmark protocol."""
        if self._source_ref is None:
            raise RuntimeError("benchmark corpus has not been prepared")

        from app.core.constants import SearchMode
        from app.rag.search import HybridSearchOptions

        attempts_before = self.model_call_attempts
        completer = (
            _ControlledCompleter(
                self._completer,
                self._model_calls,
                case_id=case_id,
                mode=self._mode,
            )
            if self._completer is not None and self._model_calls is not None
            else None
        )
        try:
            results = await self._search_service.search(
                query=query,
                sources=[self._source_ref],
                options=HybridSearchOptions(
                    mode=SearchMode(self._mode.value),
                    top_k=self._search.top_k,
                    rerank_enabled=self._search.rerank_enabled,
                    fts_k=self._search.fts_k,
                    vector_k=self._search.vector_k,
                    rerank_k=self._search.rerank_k,
                ),
                completer=completer,
            )
        except ModelCallLimitReached as exc:
            raise RetrievalLimitReached from exc

        chunks = [
            RetrievedChunk(
                rank=rank,
                document_id=self._document_id_by_source_item_uid.get(
                    result.source_item_uid
                ),
                chunk_id=result.chunk_id,
                content=result.content,
                rrf_score=result.rrf_score,
                rerank_score=result.rerank_score,
            )
            for rank, result in enumerate(results.hits, start=1)
        ]
        return RetrievalOutcome(
            chunks=chunks,
            model_call_attempts=self.model_call_attempts - attempts_before,
        )
