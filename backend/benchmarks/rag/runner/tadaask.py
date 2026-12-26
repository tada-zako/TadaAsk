from __future__ import annotations

import asyncio
import json
import shutil
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Sequence, TypeVar, cast

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from pydantic import BaseModel, Field, ValidationError

from ..models import BenchmarkDocument
from .config import rebuild_target
from .control import ModelCallController, ModelCallLimitReached
from .schemas import (
    BenchmarkSearchMode,
    QueryExpansionConfig,
    RecallRunConfig,
    RetrievalOutcome,
    RetrievedChunk,
)

if TYPE_CHECKING:
    from app.rag.runtime import RAGRuntime
    from app.providers.base import Message, ModelSettings
    from app.providers.factory import FullCompleter
    from app.rag import VectorDatabase
    from app.services.indexing import SourceItemIndexingService
    from app.rag.search import HybridSearch, HybridSearchOptions, SearchSourceRef
    from app.storage import FileStorage


ResultModel = TypeVar("ResultModel", bound=BaseModel)


class _IndexItem(BaseModel):
    id: int = Field(gt=0)
    uid: str = Field(min_length=1)


class _IndexSource(_IndexItem):
    collection_name: str = Field(min_length=1)


class _IndexManifest(BaseModel):
    source: _IndexSource
    documents: dict[str, _IndexItem]
    fingerprint: str = Field(min_length=1)


def _invalid_index(reason: str) -> ValueError:
    return ValueError(f"{reason}. Use a new workspace or run recall --rebuild")


def _read_document(bundle_dir: Path, document: BenchmarkDocument) -> bytes:
    try:
        return (bundle_dir / document.relative_path).read_bytes()
    except OSError as exc:
        raise OSError(f"Cannot read benchmark document {document.id}: {exc}") from exc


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
        index_options: dict[str, str | int],
        mode: BenchmarkSearchMode,
        search: HybridSearchOptions,
        rerank: dict[str, str] | None,
        query_expansion: dict[str, str] | None,
        session_factory: async_sessionmaker[AsyncSession],
        vector_db: VectorDatabase,
        file_storage: FileStorage,
        indexing_service: SourceItemIndexingService,
        search_service: HybridSearch,
        completer: FullCompleter | None,
        model_calls: ModelCallController | None,
    ) -> None:
        self._workspace_dir = workspace_dir
        self._index_options = index_options
        self._mode = mode
        self._search = search
        self.parameters = {
            "index": index_options,
            "search": search.model_dump(mode="json"),
            "rerank": rerank,
            "query_expansion": query_expansion,
        }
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
        from app.core.constants import SearchMode
        from app.rag.runtime import RAGRuntime
        from app.rag.search import HybridSearchOptions

        if config.rebuild_workspace and config.resume:
            raise ValueError("Choose either --rebuild or --resume")
        # 只覆盖当前工作区配置，不修改进程环境或其他实例
        settings = Settings(
            sqlite_database_path=str(config.workspace_dir / "database" / "sqlite.db"),
            upload_folder_path=str(config.workspace_dir / "storage"),
            chromadb_path=str(config.workspace_dir / "vector"),
            **config.app.model_dump(),
        )
        # 仅记录影响建库的有效配置，解析、分块或存储规则不兼容时递增版本
        index_options: dict[str, str | int] = {
            "version": 1,
            "embedding_backend": settings.embedding_backend,
            "embedding_model_name": settings.embedding_model_name,
            "chunk_size_tokens": settings.chunk_size_tokens,
            "chunk_overlap_tokens": settings.chunk_overlap_tokens,
            "chunk_window_tokens": settings.chunk_window_tokens,
            "splitter_strategy": "ast",
        }
        search = HybridSearchOptions(
            mode=SearchMode(config.mode.value), **config.search.model_dump()
        )
        rerank = (
            {
                "backend": settings.rerank_backend,
                "model_name": settings.rerank_model_name,
            }
            if search.rerank_enabled
            else None
        )
        if config.rebuild_workspace:
            target = rebuild_target(config)
            if target.exists():
                shutil.rmtree(target)
        async with RAGRuntime.open(settings=settings, migrate=True) as rag:
            yield cls._build(config, rag, index_options, search, rerank)

    @classmethod
    def _build(
        cls,
        config: RecallRunConfig,
        rag: RAGRuntime,
        index_options: dict[str, str | int],
        search: HybridSearchOptions,
        rerank: dict[str, str] | None,
    ) -> "TadaAskRuntime":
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
            expansion = None
        else:
            model_calls = ModelCallController(
                log_path=config.run_dir / "model-calls.jsonl",
                requests_per_minute=config.requests_per_minute,
                max_calls_total=config.max_model_calls_total,
                max_attempts=config.max_attempts,
                retry_base_seconds=config.retry_base_seconds,
            )
            model = cast(QueryExpansionConfig, config.query_expansion)
            completer = cls._create_completer(model)
            expansion = {"provider": model.provider, "model": model.model}
        return cls(
            workspace_dir=config.workspace_dir,
            index_options=index_options,
            mode=config.mode,
            search=search,
            rerank=rerank,
            query_expansion=expansion,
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
        """返回当前控制器实例已尝试的模型调用次数"""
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

    @property
    def index_uid(self) -> str:
        if self._source_ref is None:
            raise RuntimeError("benchmark corpus has not been prepared")
        return self._source_ref.uid

    def _fingerprint(
        self, documents: Sequence[BenchmarkDocument], hashes: list[str]
    ) -> str:
        from app.utils.cache_keys import stable_hash

        return stable_hash(
            {
                "options": self._index_options,
                "documents": [
                    [doc.id, Path(doc.relative_path).suffix.lower(), digest]
                    for doc, digest in zip(documents, hashes, strict=True)
                ],
            }
        )

    def _clear_corpus(self) -> None:
        self._source_ref = None
        self._document_id_by_source_item_uid.clear()

    def _bind_corpus(self, index: _IndexManifest) -> None:
        from app.rag.search import SearchSourceRef

        self._document_id_by_source_item_uid = {
            item.uid: doc_id for doc_id, item in index.documents.items()
        }
        self._source_ref = SearchSourceRef(
            id=index.source.id,
            uid=index.source.uid,
            collection_name=index.source.collection_name,
            source_item_ids=[item.id for item in index.documents.values()],
        )

    async def prepare_corpus(
        self, *, bundle_dir: Path, documents: Sequence[BenchmarkDocument]
    ) -> None:
        if (self._workspace_dir / "index.json").exists():
            await self.reuse_corpus(bundle_dir=bundle_dir, documents=documents)
            return
        self._clear_corpus()
        index = await self._materialize_index(
            bundle_dir=bundle_dir, documents=documents
        )
        self._bind_corpus(index)

    async def reuse_corpus(
        self, *, bundle_dir: Path, documents: Sequence[BenchmarkDocument]
    ) -> None:
        """续跑只校验已有索引，缺失时不得新建"""
        from app.crud import SourceCRUD
        from app.utils import calculate_file_hash

        self._clear_corpus()
        path = self._workspace_dir / "index.json"
        try:
            index = _IndexManifest.model_validate_json(path.read_bytes(), strict=True)
        except FileNotFoundError as exc:
            raise _invalid_index("Missing benchmark index.json") from exc
        except OSError as exc:
            raise _invalid_index(f"Cannot read benchmark index.json: {exc}") from exc
        except ValidationError as exc:
            if any(error["loc"] == ("fingerprint",) for error in exc.errors()):
                raise _invalid_index(
                    "Missing or invalid benchmark index fingerprint"
                ) from exc
            raise _invalid_index("Invalid benchmark index.json") from exc

        if len(documents) != len(index.documents) or set(index.documents) != {
            doc.id for doc in documents
        }:
            raise _invalid_index("Benchmark document IDs changed")
        items = index.documents.values()
        if len({item.uid for item in items}) != len(items) or len(
            {item.id for item in items}
        ) != len(items):
            raise _invalid_index("Duplicate benchmark item mapping")

        def digest(doc: BenchmarkDocument) -> str:
            return calculate_file_hash(_read_document(bundle_dir, doc))

        hashes = [await asyncio.to_thread(digest, doc) for doc in documents]
        if self._fingerprint(documents, hashes) != index.fingerprint:
            raise _invalid_index("Benchmark index fingerprint mismatch")

        async with self._session_factory() as session:
            source = await SourceCRUD(session).get_source_by_uid(index.source.uid)
            if (
                source is None
                or source.id != index.source.id
                or source.collection_name != index.source.collection_name
            ):
                raise _invalid_index("Benchmark index source missing or mismatched")
        self._bind_corpus(index)

    async def _materialize_index(
        self,
        *,
        bundle_dir: Path,
        documents: Sequence[BenchmarkDocument],
    ) -> _IndexManifest:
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
        incomplete = (
            "Incomplete benchmark index. Rebuild the workspace with "
            "recall --rebuild or use a new workspace"
        )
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
            content = await asyncio.to_thread(_read_document, bundle_dir, doc)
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
            source_ref = _IndexSource(
                id=source.id, uid=source.uid, collection_name=source.collection_name
            )
            item_by_document = {
                doc.id: _IndexItem(id=row.id, uid=row.uid)
                for doc, row in zip(documents, rows, strict=True)
            }

        final_counters = None
        async for event in self._indexing_service.ingest_source_items(
            source_uid=source_ref.uid,
            source_item_uids=[item.uid for item in item_by_document.values()],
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
                f"counters={final_counters}. Rebuild the workspace with "
                "recall --rebuild or use a new workspace"
            )

        index = _IndexManifest(
            source=source_ref,
            documents=item_by_document,
            fingerprint=self._fingerprint(
                documents, [item.item_hash for item in items]
            ),
        )
        pending.write_text(
            json.dumps(index.model_dump(), ensure_ascii=True, indent=2, sort_keys=True)
            + "\n",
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
                options=self._search,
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
