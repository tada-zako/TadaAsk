from pathlib import Path

import pytest
from pydantic import BaseModel

from benchmarks.rag.models import (
    BenchmarkCase,
    BenchmarkDocument,
    BenchmarkLanguage,
    DocumentFormat,
    GoldEvidence,
    QuestionType,
)
from benchmarks.rag.runner import (
    BenchmarkSearchMode,
    ModelCallRecord,
    RecallRunConfig,
    RetrievalOutcome,
    RetrievedChunk,
)
from benchmarks.rag.runner.config import load_recall_config
from benchmarks.rag.runner.control import ModelCallController, ModelCallLimitReached
from benchmarks.rag.runner.recall import RecallRunner
from benchmarks.rag.runner.tadaask import RetrievalLimitReached


class FakeRuntime:
    index_uid = "test-index"
    parameters = {
        "index": {},
        "search": {"mode": "fast"},
        "rerank": None,
        "query_expansion": None,
    }
    model_call_attempts = 0

    def __init__(self, limit: int | None = None) -> None:
        self.limit = limit
        self.case_ids: list[str] = []
        self.prepared = False
        self.reused = False

    async def prepare_corpus(
        self, *, bundle_dir: Path, documents: list[BenchmarkDocument]
    ) -> None:
        assert [document.id for document in documents] == ["doc-1"]
        self.prepared = True

    async def reuse_corpus(
        self, *, bundle_dir: Path, documents: list[BenchmarkDocument]
    ) -> None:
        assert [document.id for document in documents] == ["doc-1"]
        self.reused = True

    async def retrieve(
        self,
        *,
        case_id: str,
        query: str,
    ) -> RetrievalOutcome:
        if len(self.case_ids) == self.limit:
            raise RetrievalLimitReached()
        self.case_ids.append(case_id)
        if case_id == "case-1":
            return RetrievalOutcome(chunks=[])
        return RetrievalOutcome(
            chunks=[
                RetrievedChunk(
                    rank=1,
                    document_id="doc-1",
                    chunk_id=1,
                    content="controlled evidence",
                )
            ]
        )


class StructuredResult(BaseModel):
    value: str


class RateLimitError(Exception):
    code = 429


@pytest.mark.asyncio
async def test_recall_runner_resumes_and_scores_only_selected_cases(
    tmp_path: Path,
) -> None:
    bundle_dir = tmp_path / "bundle"
    document = BenchmarkDocument(
        id="doc-1",
        dataset="test",
        title="Document",
        language=BenchmarkLanguage.EN,
        document_format=DocumentFormat.MARKDOWN,
        relative_path="corpus/doc.md",
    )
    cases = [
        BenchmarkCase(
            id=f"case-{index}",
            dataset="test",
            language=BenchmarkLanguage.EN,
            question_type=QuestionType.DIRECT,
            question=f"Question {index}",
            gold_evidence=[
                GoldEvidence(document_id="doc-1", text="controlled evidence")
            ],
        )
        for index in range(2)
    ]
    cases.append(
        BenchmarkCase(
            id="unknown",
            dataset="test",
            language=BenchmarkLanguage.EN,
            question_type=QuestionType.UNANSWERABLE,
            question="Unknown?",
        )
    )

    config = RecallRunConfig(
        bundle_dir=bundle_dir,
        workspace_dir=tmp_path / "workspace",
        run_dir=tmp_path / "run",
        mode=BenchmarkSearchMode.FAST,
        resume=False,
    )

    async def run(runtime: FakeRuntime, config: RecallRunConfig):
        return await RecallRunner(
            config=config, cases=cases, documents=[document], runtime=runtime
        ).run()

    first_runtime = FakeRuntime(limit=1)
    first = await run(first_runtime, config)
    assert first["status"] == "partial"
    assert first["stopped_by_model_call_limit"]
    assert first["completed_case_count"] == first["pending_case_count"] == 1
    assert first["skipped_unanswerable_count"] == 1
    assert first_runtime.case_ids == ["case-0"]
    assert first_runtime.prepared

    config.resume = True
    resumed = FakeRuntime()
    second = await run(resumed, config)
    assert second["status"] == "completed"
    assert second["completed_case_count"] == 2
    assert resumed.reused and not resumed.prepared
    assert resumed.case_ids == ["case-1"]
    assert second["modes"]["fast"]["evidence_recall"]["@5"] == 0.5

    # 缩小范围时只汇总选中题目，恢复全部用例后仍可复用旧结果
    config.case_ids = ["case-1"]
    cached = FakeRuntime()
    subset = await run(cached, config)
    assert subset["status"] == "completed"
    assert subset["completed_case_count"] == subset["target_case_count"] == 1
    assert subset["pending_case_count"] == subset["skipped_unanswerable_count"] == 0
    assert subset["modes"]["fast"]["case_count"] == 1
    assert subset["modes"]["fast"]["document_recall"]["@1"] == 0
    assert subset["modes"]["fast"]["evidence_recall"]["@5"] == 0
    config.case_ids = []
    assert await run(cached, config) == second
    assert cached.case_ids == []
    assert not cached.prepared
    assert cached.reused

    config.case_ids = ["missing"]
    with pytest.raises(ValueError, match="unknown benchmark case ids"):
        await run(cached, config)


@pytest.mark.asyncio
async def test_model_call_controller_retries_logs_and_enforces_total_limit(
    tmp_path: Path,
) -> None:
    log_path = tmp_path / "model-calls.jsonl"
    controller = ModelCallController(
        log_path=log_path,
        requests_per_minute=60000,
        max_calls_total=2,
        max_attempts=2,
        retry_base_seconds=0,
    )
    call_count = 0

    async def invoke() -> StructuredResult:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise RateLimitError()
        return StructuredResult(value="ok")

    mode = BenchmarkSearchMode.ADAPTIVE
    result = await controller.execute(case_id="case-1", mode=mode, invoke=invoke)
    assert result.value == "ok"
    assert controller.total_attempts == 2
    with pytest.raises(ModelCallLimitReached, match="total limit"):
        await controller.execute(case_id="case-2", mode=mode, invoke=invoke)
    assert call_count == 2
    events = [
        ModelCallRecord.model_validate_json(line)
        for line in log_path.read_text(encoding="utf-8").splitlines()
    ]
    assert [(event.attempt, event.status) for event in events] == [
        (1, "started"),
        (1, "failed"),
        (2, "started"),
        (2, "succeeded"),
    ]
    assert events[1].error == "RateLimitError:429"


def test_adaptive_preflight_rejects_missing_api_key(tmp_path: Path) -> None:
    config_path = tmp_path / "recall.toml"
    config_path.write_text(
        """[benchmark]
mode = "adaptive"

[search]
top_k = 5

[query_expansion]
provider = "custom"
model = "model"
base_url = "http://127.0.0.1:8000"
api_key = ""
""",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="api_key is required"):
        load_recall_config(config_path)
