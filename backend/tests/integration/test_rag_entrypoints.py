import asyncio
import json
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import patch

import pytest
from cryptography.fernet import Fernet

from sqlalchemy import select

from app.core.config import Settings
from app.core.constants import RAGJobType, SourceItemProcessStatus as Status
from app.db.models import DocumentChunk, DocumentContent, SourceItem
from benchmarks.rag.models import BenchmarkDocument
from benchmarks.rag.runner.schemas import RecallRunConfig, AppConfig
from benchmarks.rag.runner.tadaask import TadaAskRuntime
from app.main import create_app
from app.rag.runtime import RAGRuntime
from tests.helpers import OfflineWorkspace

pytestmark = pytest.mark.integration


async def test_web_lifespan(tmp_path: Path) -> None:
    workspace = OfflineWorkspace(tmp_path)
    settings = workspace.settings
    settings.database_auto_migrate = True
    settings.provider_api_key_encryption_key = Fernet.generate_key().decode()
    settings.provider_api_key_previous_encryption_keys = ""
    settings.jwt_secret_key = secrets.token_urlsafe()
    settings.admin_username = "offline"
    settings.admin_password = secrets.token_urlsafe()
    settings.log_file_enabled = False
    started = asyncio.Event()

    async def runner(job):
        try:
            started.set()
            yield await asyncio.Future()
        finally:
            workspace.closed.append("job")

    build = RAGRuntime.from_resources

    def assemble_runtime(**kwargs):
        runtime = build(**kwargs)
        workspace.check_assembly(runtime)
        assert runtime.indexer.text_splitter.tokenizer is runtime.embedding_tokenizer
        return runtime

    with (
        workspace.offline(),
        patch("app.main.sync_model_catalog"),
        patch.object(
            RAGRuntime, "from_resources", side_effect=assemble_runtime
        ) as assemble,
    ):
        app = create_app(app_settings=settings)
        async with app.router.lifespan_context(app):
            state = app.state
            assemble.assert_called_once_with(
                settings=settings, resources=state.resources
            )
            indexing = state.source_item_indexing_service
            search = state.hybrid_search_service
            indexer = indexing.indexer
            assert (
                state.token_counter.tokenizer
                is indexer.text_splitter.tokenizer
                is workspace.tokenizer_ctor.return_value
            )
            assert (
                indexer.store.session_factory
                is search.reader.session_factory
                is state.session_factory
            )
            assert state.rag_retrieval_service.hybrid_search_service is search
            deletion = state.source_item_deletion_service
            assert deletion.wait_for_item == indexing.wait_for_item
            assert state.web_crawl_sync_service.deletion is deletion
            job = await state.rag_job_manager.start_job(
                job_type=RAGJobType.WEB_CRAWL_SYNC, source_uid="test", runner=runner
            )
            await asyncio.wait_for(started.wait(), timeout=5)
        assert job.task.done()
        assert workspace.closed == ["job", "vectors", "database"]


def markdown(root: Path, name: str, text: str) -> BenchmarkDocument:
    bundle = root / "bundle"
    bundle.mkdir(exist_ok=True)
    path = bundle / f"{name}.md"
    path.write_text(text, encoding="utf-8")
    return BenchmarkDocument(
        id=name,
        dataset="offline",
        title=name,
        language="en",
        document_format="markdown",
        relative_path=path.name,
    )


@asynccontextmanager
async def open_benchmark(root: Path, workspace: OfflineWorkspace):
    directory = root / "workspace"
    bundle = root / "bundle"
    config = RecallRunConfig(
        bundle_dir=bundle,
        workspace_dir=directory,
        run_dir=root / "run",
        mode="fast",
        app=AppConfig(
            chunk_size_tokens=128, chunk_overlap_tokens=0, chunk_window_tokens=32
        ),
    )

    def settings(**kwargs):
        expected = workspace.settings
        resolved = Settings(
            _env_file=None,
            **kwargs,
            **expected.model_dump(
                include={
                    "file_storage_backend",
                    "vector_store_perf",
                    "embedding_backend",
                    "embedding_model_name",
                    "rerank_backend",
                    "rerank_model_name",
                    "hf_hub_cache_dir",
                    "fastembed_model_cache_dir",
                }
            ),
        )
        assert (
            Path(resolved.sqlite_database_path) == directory / "database" / "sqlite.db"
        )
        assert Path(resolved.upload_folder_path) == directory / "storage"
        assert Path(resolved.chromadb_path) == directory / "vector"
        assert (
            resolved.chunk_size_tokens,
            resolved.chunk_overlap_tokens,
            resolved.chunk_window_tokens,
        ) == (128, 19, 32)
        workspace.settings = resolved
        return resolved

    build = RAGRuntime.from_resources

    def assemble(**kwargs):
        rag = build(**kwargs)
        workspace.check_assembly(rag)
        return rag

    with (
        workspace.offline(),
        patch("app.core.config.Settings", settings),
        patch.object(RAGRuntime, "from_resources", side_effect=assemble) as factory,
    ):
        async with TadaAskRuntime.open(config) as runtime:
            factory.assert_called_once()
            yield runtime
    assert workspace.closed == ["vectors", "database"]


async def test_benchmark_build_search_and_reuse(tmp_path: Path) -> None:
    workspace = OfflineWorkspace(tmp_path)
    documents = [
        markdown(tmp_path, "guide", "orbitguide deployment"),
        markdown(tmp_path, "other", "other content"),
    ]
    path = tmp_path / "workspace" / "index.json"
    async with open_benchmark(tmp_path, workspace) as runtime:
        await runtime.prepare_corpus(
            bundle_dir=tmp_path / "bundle", documents=documents
        )
        manifest = json.loads(path.read_text(encoding="utf-8"))
        assert len(manifest["fingerprint"]) == 64
        assert runtime.index_uid == manifest["source"]["uid"]
        async with runtime._session_factory() as session:
            items = (await session.scalars(select(SourceItem))).all()
            assert len(items) == 2
            assert manifest["documents"] == {
                Path(item.filename).stem: {"id": item.id, "uid": item.uid}
                for item in items
            }
            assert set(manifest["documents"]) == {"guide", "other"}
            for item in items:
                assert item.status == Status.COMPLETED
                assert await runtime._file_storage.exists(item.storage_key)
            contents = (await session.scalars(select(DocumentContent))).all()
            assert {row.source_item_id for row in contents if row.content} == {
                item.id for item in items
            }
            ids = set(await session.scalars(select(DocumentChunk.vector_id)))
            assert len(ids) == 2
            assert ids == set(
                workspace.vectors.collections[manifest["source"]["collection_name"]]
            )
        result = await runtime.retrieve(case_id="first", query="orbitguide")
        first = result.chunks[0]
        assert (first.rank, first.document_id, first.content) == (
            1,
            "guide",
            "orbitguide deployment",
        )
        calls = len(workspace.embedding.document_calls)
        assert calls > 0
        modified = path.stat().st_mtime_ns
        with (
            patch.object(
                workspace.vectors,
                "create_collection",
                wraps=workspace.vectors.create_collection,
            ) as create,
            patch.object(
                runtime._file_storage,
                "save_file",
                wraps=runtime._file_storage.save_file,
            ) as save,
        ):
            await runtime.prepare_corpus(
                bundle_dir=tmp_path / "bundle", documents=documents
            )
            create.assert_not_called()
            save.assert_not_called()
        assert len(workspace.embedding.document_calls) == calls
        assert path.stat().st_mtime_ns == modified
        assert await runtime.retrieve(case_id="again", query="orbitguide") == result
        assert runtime.model_call_attempts == result.model_call_attempts == 0


async def test_benchmark_index_failure(tmp_path: Path) -> None:
    workspace = OfflineWorkspace(tmp_path)
    document = markdown(tmp_path, "guide", "orbitguide deployment")
    async with open_benchmark(tmp_path, workspace) as runtime:
        with patch.object(
            workspace.embedding,
            "embed_documents",
            side_effect=RuntimeError("offline failure"),
        ) as embed:
            with pytest.raises(RuntimeError, match="Rebuild the workspace"):
                await runtime.prepare_corpus(
                    bundle_dir=tmp_path / "bundle", documents=[document]
                )
            embed.assert_called_once()
        async with runtime._session_factory() as session:
            assert (
                await session.scalars(select(SourceItem.status))
            ).one() == Status.FAILED
            assert (await session.scalars(select(DocumentChunk))).all() == []
        assert list(workspace.vectors.collections.values()) == [{}]
        assert not (tmp_path / "workspace" / "index.json").exists()
        assert (tmp_path / "workspace" / "index.json.tmp").is_file()
        with pytest.raises(RuntimeError, match="has not been prepared"):
            await runtime.retrieve(case_id="failed", query="orbitguide")
