import asyncio
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.core.config import Settings
from app.core.constants import SearchMode, SourceType
from app.core.constants import SourceItemProcessStatus as Status
from app.crud import SourceCRUD
from app.db import Database
from app.db.models import DocumentChunk, Source, SourceItem
from app.ingestion.models import ParsedDocument, ParsedSection
from app.rag.indexing import IndexStage, IndexTarget
from app.rag.runtime import RAGRuntime
from app.rag.search import HybridSearchOptions, SearchSourceRef
from app.rag.storage import SQLiteSearchReader
from app.resources import open_resources
from tests.helpers import FakeEmbeddingProvider, FakeRerankProvider, FakeVectorDatabase

pytestmark = pytest.mark.integration


class CharacterTokenizer:
    def tokenize(self, text: str) -> list[int]:
        return list(map(ord, text))

    def detokenize(self, tokens: list[int]) -> str:
        return "".join(map(chr, tokens))


class OfflineWorkspace:
    def __init__(self, root: Path) -> None:
        self.settings = Settings(
            _env_file=None,
            sqlite_database_path=str(root / "runtime.sqlite3"),
            upload_folder_path=str(root / "uploads"),
            chromadb_path=str(root / "vectors"),
            file_storage_backend="local",
            vector_store_perf="chromadb",
            embedding_backend="fastembed",
            embedding_model_name="test-embedding",
            rerank_backend="fastembed",
            rerank_model_name="test-rerank",
            hf_hub_cache_dir=str(root / "hf"),
            fastembed_model_cache_dir=str(root / "fastembed"),
            chunk_size_tokens=64,
            chunk_overlap_tokens=8,
            chunk_window_tokens=16,
        )
        self.vectors = FakeVectorDatabase()
        self.embedding = FakeEmbeddingProvider()
        self.closed: list[str] = []

    @contextmanager
    def offline(self) -> Iterator[None]:
        close_database = Database.close
        close_vectors = self.vectors.close

        async def record_database_close(db: Database) -> None:
            self.closed.append("database")
            await close_database(db)

        def record_vector_close() -> None:
            self.closed.append("vectors")
            close_vectors()

        # 保留真实工厂及资源生命周期，只替换外部依赖并记录关闭顺序
        with (
            patch.object(Database, "close", record_database_close),
            patch.object(self.vectors, "close", record_vector_close),
            patch(
                "app.rag.chromadb.ChromaDB", return_value=self.vectors
            ) as self.vector_ctor,
            patch(
                "app.utils.tokenizer.HuggingFaceTokenizer",
                return_value=CharacterTokenizer(),
            ) as self.tokenizer_ctor,
            patch(
                "app.rag.embedding.FastEmbeddingAdapter", return_value=self.embedding
            ) as self.embedding_ctor,
            patch(
                "app.rag.rerank.FastRerankAdapter", return_value=FakeRerankProvider()
            ) as self.rerank_ctor,
        ):
            yield

    def check_assembly(self, runtime: RAGRuntime) -> None:
        settings = self.settings
        self.vector_ctor.assert_called_once_with(Path(settings.chromadb_path))
        self.tokenizer_ctor.assert_called_once_with(
            model_name=settings.embedding_model_name,
            cache_dir=settings.hf_hub_cache_dir,
        )
        self.embedding_ctor.assert_called_once_with(
            model_name=settings.embedding_model_name,
            cache_dir=settings.fastembed_model_cache_dir,
        )
        self.rerank_ctor.assert_called_once_with(
            model_name=settings.rerank_model_name,
            cache_dir=settings.fastembed_model_cache_dir,
        )
        splitter = runtime.indexer.text_splitter
        assert splitter.chunk_tokens == settings.chunk_size_tokens
        assert splitter.overlap_tokens == settings.chunk_overlap_tokens
        assert splitter.window_tokens == settings.chunk_window_tokens
        assert splitter.splitter_strategy == "ast"
        assert runtime.indexer.embedding is runtime.searcher.embedding is self.embedding
        assert runtime.indexer.vector_db is runtime.searcher.vector_db is self.vectors


async def run_round_trip(root: Path) -> None:
    workspace = OfflineWorkspace(root)
    with workspace.offline():
        async with RAGRuntime.open(
            settings=workspace.settings, migrate=True
        ) as runtime:
            workspace.check_assembly(runtime)
            sessions = runtime.resources.database.session_factory
            collection = "guides"
            runtime.resources.vector_db.create_collection(collection)

            # 只对独占的新条目直接设置处理中状态
            async with sessions() as session, session.begin():
                source = Source(
                    source_name="Guides",
                    collection_name=collection,
                    source_type=SourceType.LOCAL_FILE,
                )
                session.add(source)
                await session.flush()
                item = SourceItem(
                    source_id=source.id,
                    item_key="guide.md",
                    title="Guide",
                    filename="guide.md",
                    item_hash="version-1",
                    status=Status.PROCESSING,
                )
                session.add(item)
                await session.flush()
                item_uid, item_hash = item.uid, item.item_hash
                target = IndexTarget(
                    source_item_id=item.id,
                    collection_name=collection,
                    filename=item.filename,
                )
                scope = SearchSourceRef(
                    id=source.id,
                    uid=source.uid,
                    collection_name=collection,
                    source_item_ids=[item.id],
                )

            document = ParsedDocument(
                text="orbitguide deployment",
                title="Guide",
                source_type="markdown",
                sections=[ParsedSection(start=0, header="Deployment")],
            )
            assert collection in workspace.vectors.collections
            stages = [
                progress.stage
                async for progress in runtime.indexer.index(
                    target=target, document=document
                )
            ]
            assert stages == [
                IndexStage.SPLITTING,
                IndexStage.PREPARING,
                IndexStage.BATCH_WRITTEN,
            ]
            async with sessions() as session:
                chunk = (await session.scalars(select(DocumentChunk))).one()
                assert chunk.source_item_id == target.source_item_id
                assert list(workspace.vectors.collections) == [collection]
                assert list(workspace.vectors.collections[collection]) == [
                    chunk.vector_id
                ]

            options = HybridSearchOptions(mode=SearchMode.FAST, top_k=1)

            async def search(sources: list[SearchSourceRef]):
                return await runtime.searcher.search(
                    query="orbitguide",
                    sources=sources,
                    options=options,
                    enable_debug=True,
                )

            assert (await search([scope])).hits == []
            async with sessions() as session, session.begin():
                published = await SourceCRUD(session).try_transition_item(
                    source_item_id=target.source_item_id,
                    source_item_uid=item_uid,
                    item_hash=item_hash,
                    allowed=(Status.PROCESSING,),
                    status=Status.COMPLETED,
                )
                if not published:
                    raise RuntimeError("Index target changed before publication")

            result = await search([scope])
            assert result.execution_mode == SearchMode.FAST
            (hit,) = result.hits
            assert hit.source_item_id == target.source_item_id
            assert hit.content == document.text
            assert hit.section_header == "Deployment"
            assert result.debug is not None
            assert result.debug.candidate_counts["raw_fts"] == 1
            assert result.debug.candidate_counts["raw_vector"] == 1

            calls = len(workspace.embedding.query_calls)
            empty = await search([])
            assert empty.hits == []
            assert empty.execution_mode is None
            assert len(workspace.embedding.query_calls) == calls
            assert workspace.closed == []
        assert workspace.closed == ["vectors", "database"]


async def test_runtime_round_trip(tmp_path: Path) -> None:
    await run_round_trip(tmp_path)


async def test_runtime_borrows_resources(tmp_path: Path) -> None:
    workspace = OfflineWorkspace(tmp_path)
    settings = workspace.settings
    with workspace.offline():
        async with open_resources(
            settings.database_config(), settings.storage_config(), migrate=True
        ) as resources:
            resources.vector_db.create_collection("existing")
            with (
                patch.object(Database, "__init__", return_value=None) as create,
                patch.object(Database, "migrate") as migrate,
                patch.object(Database, "initialize_fts") as initialize_fts,
            ):
                runtime = RAGRuntime.from_resources(
                    settings=settings, resources=resources
                )
                assert runtime.resources is resources
                workspace.check_assembly(runtime)
                error = RuntimeError("rerank unavailable")
                workspace.rerank_ctor.side_effect = error
                with pytest.raises(RuntimeError) as caught:
                    RAGRuntime.from_resources(settings=settings, resources=resources)
                assert caught.value is error
                create.assert_not_called()
                migrate.assert_not_called()
                initialize_fts.assert_not_called()
                workspace.vector_ctor.assert_called_once()
            assert workspace.closed == []
            assert "existing" in workspace.vectors.collections
            async with resources.database.session_factory() as session:
                assert (await session.scalars(select(Source))).all() == []
        assert workspace.closed == ["vectors", "database"]


async def test_runtime_closes_resources_on_assembly_error(tmp_path: Path) -> None:
    workspace = OfflineWorkspace(tmp_path)
    error = RuntimeError("rerank unavailable")
    with workspace.offline():
        workspace.rerank_ctor.side_effect = error
        with pytest.raises(RuntimeError) as caught:
            async with RAGRuntime.open(settings=workspace.settings, migrate=True):
                pytest.fail("装配失败时不应进入使用方代码")
        assert caught.value is error
        assert workspace.closed == ["vectors", "database"]


@pytest.mark.parametrize("fts_failure", [False, True], ids=["cancel", "fts-error"])
async def test_search_drains_active_queries_before_close(
    tmp_path: Path, fts_failure: bool
) -> None:
    workspace = OfflineWorkspace(tmp_path)
    loop = asyncio.get_running_loop()
    started = {name: asyncio.Event() for name in ("first", "second")}
    release = {name: threading.Event() for name in started}
    finished = asyncio.Event()
    closed_at_exit: dict[str, list[str]] = {}
    error = RuntimeError("FTS failed")
    fail_fts = asyncio.Event()

    def query_collection(*, collection_name, **kwargs):
        loop.call_soon_threadsafe(started[collection_name].set)
        if release[collection_name].wait(timeout=10):
            closed_at_exit[collection_name] = workspace.closed.copy()
            loop.call_soon_threadsafe(finished.set)
        return []

    async def semantic_search(*args, **kwargs):
        if fts_failure:
            await fail_fts.wait()
            raise error
        return []

    async def run_search():
        async with RAGRuntime.open(
            settings=workspace.settings, migrate=True
        ) as runtime:
            await runtime.searcher.search(
                query="deployment",
                sources=[
                    SearchSourceRef(
                        id=i, uid=name, collection_name=name, source_item_ids=[i]
                    )
                    for i, name in enumerate(["first", "second", "queued"], 1)
                ],
                options=HybridSearchOptions(
                    mode=SearchMode.FAST, vector_search_concurrency=2
                ),
            )

    with (
        workspace.offline(),
        patch.object(
            workspace.vectors, "query_collection", side_effect=query_collection
        ) as query,
        patch.object(SQLiteSearchReader, "semantic_search", semantic_search),
    ):
        task = asyncio.create_task(run_search())
        try:
            async with asyncio.timeout(5):
                for event in started.values():
                    await event.wait()
            if fts_failure:
                fail_fts.set()
            else:
                task.cancel("search stopped")
            done, _ = await asyncio.wait({task}, timeout=0.1)
            assert not done
            # 只放行一个查询，另一个仍占用向量库，排队来源不应再启动
            release["first"].set()
            await asyncio.wait_for(finished.wait(), timeout=5)
            done, _ = await asyncio.wait({task}, timeout=0.1)
            assert not done
            assert workspace.closed == []
            release["second"].set()
            if fts_failure:
                with pytest.raises(RuntimeError) as caught:
                    await task
                assert caught.value is error
            else:
                with pytest.raises(asyncio.CancelledError, match="search stopped"):
                    await task
            assert closed_at_exit == {"first": [], "second": []}
            assert query.call_count == 2
            assert workspace.closed == ["vectors", "database"]
        finally:
            fail_fts.set()
            task.cancel()
            for gate in release.values():
                gate.set()
            await asyncio.gather(task, return_exceptions=True)
