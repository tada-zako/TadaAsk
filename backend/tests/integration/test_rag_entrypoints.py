import asyncio
import secrets
from pathlib import Path
from unittest.mock import patch

import pytest
from cryptography.fernet import Fernet

from app.core.constants import RAGJobType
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
