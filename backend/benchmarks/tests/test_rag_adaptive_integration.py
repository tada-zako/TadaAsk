from pathlib import Path
from typing import Any

import pytest

from app.rag.query_expand import ExpandedQuery, QueryExpander
from benchmarks.rag.runner import BenchmarkSearchMode, ModelCallRecord
from benchmarks.rag.runner.control import ModelCallController
from benchmarks.rag.runner.tadaask import _ControlledCompleter


class FakeAppCompleter:
    model_name = "fake-model"
    provider_name = "fake-provider"

    def __init__(self) -> None:
        self.call_count = 0

    async def complete_structured(
        self,
        *,
        messages: list[Any],
        model_settings: Any,
        schema: type[ExpandedQuery],
    ) -> ExpandedQuery:
        self.call_count += 1
        return schema(
            keywords=["cache"],
            alternative_queries=["persistent cache"],
            hypothetical_document="The response is checkpointed.",
        )


@pytest.mark.asyncio
async def test_query_expander_caches_queries_and_logs_only_actual_calls(
    tmp_path: Path,
) -> None:
    log_path = tmp_path / "model-calls.jsonl"
    delegate = FakeAppCompleter()
    controller = ModelCallController(
        log_path=log_path,
        requests_per_minute=60000,
        max_calls_total=2,
        max_attempts=1,
        retry_base_seconds=0,
    )
    expander = QueryExpander(cache_enabled=True)
    mode = BenchmarkSearchMode.ADAPTIVE
    query = "How is the response cached?"
    first = await expander.expand_query(
        query,
        completer=_ControlledCompleter(
            delegate, controller, case_id="case-1", mode=mode
        ),
    )
    assert first.keywords == ["cache"]
    assert delegate.call_count == controller.total_attempts == 1

    # 同一扩展器命中内存缓存时，不消耗第二个用例的模型调用预算
    second = await expander.expand_query(
        query,
        completer=_ControlledCompleter(
            delegate, controller, case_id="case-2", mode=mode
        ),
    )
    assert second == first
    assert delegate.call_count == controller.total_attempts == 1
    events = [
        ModelCallRecord.model_validate_json(line)
        for line in log_path.read_text(encoding="utf-8").splitlines()
    ]
    assert [(event.case_id, event.mode, event.status) for event in events] == [
        ("case-1", mode, "started"),
        ("case-1", mode, "succeeded"),
    ]
