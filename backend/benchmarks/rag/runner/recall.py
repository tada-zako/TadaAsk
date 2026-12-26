import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any


from ..bundle import audit_bundle, load_jsonl
from ..models import BenchmarkCase, BenchmarkDocument, QuestionType
from .config import load_recall_config
from .results import (
    append_checkpoint,
    load_checkpoints,
    score_retrieval,
    summarize_records,
)
from .schemas import BenchmarkSearchMode, RecallRunConfig, RetrievalRecord
from .tadaask import RetrievalLimitReached

if TYPE_CHECKING:
    from .tadaask import TadaAskRuntime


class RecallRunner:
    """Run deterministic recall batches against an injected RAG runtime."""

    def __init__(
        self,
        *,
        config: RecallRunConfig,
        cases: list[BenchmarkCase],
        documents: list[BenchmarkDocument],
        runtime: "TadaAskRuntime",
    ) -> None:
        self.config = config
        self.cases = cases
        self.documents = documents
        self.runtime = runtime
        self.results_path = config.run_dir / "recall.jsonl"
        self.summary_path = config.run_dir / "recall-summary.json"

    async def run(self) -> dict[str, Any]:
        """Execute one recoverable batch and write aggregate run state."""
        self.config.run_dir.mkdir(parents=True, exist_ok=True)
        selected = self._select_cases()
        target_cases = {
            case.id: case
            for case in selected
            if case.question_type != QuestionType.UNANSWERABLE
        }
        # 保留完整检查点文件，仅统计当前模式和选中用例的最新结果
        completed: dict[str, RetrievalRecord] = {}
        for record in load_checkpoints(self.results_path, resume=self.config.resume):
            if record.mode == self.config.mode and record.case_id in target_cases:
                completed[record.case_id] = record
        pending_cases = [
            case for key, case in target_cases.items() if key not in completed
        ]
        stopped_by_limit = False
        if completed:
            await self.runtime.reuse_corpus(
                bundle_dir=self.config.bundle_dir, documents=self.documents
            )
            if any(
                record.index_uid != self.runtime.index_uid
                for record in completed.values()
            ):
                raise ValueError(
                    "Checkpoints belong to another index. Use a new run_dir or resume=false"
                )
        elif pending_cases:
            await self.runtime.prepare_corpus(
                bundle_dir=self.config.bundle_dir,
                documents=self.documents,
            )

        for case in pending_cases:
            try:
                outcome = await self.runtime.retrieve(
                    case_id=case.id,
                    query=case.expected_standalone_query or case.question,
                )
            except RetrievalLimitReached:
                stopped_by_limit = True
                break

            document_recall, evidence_recall = score_retrieval(
                case=case,
                chunks=outcome.chunks,
            )
            record = RetrievalRecord(
                index_uid=self.runtime.index_uid,
                case_id=case.id,
                dataset=case.dataset,
                question_type=case.question_type,
                mode=self.config.mode,
                query=case.expected_standalone_query or case.question,
                gold_document_ids=sorted(
                    {evidence.document_id for evidence in case.gold_evidence}
                ),
                document_recall=document_recall,
                evidence_recall=evidence_recall,
                retrieved=outcome.chunks,
                model_call_attempts=outcome.model_call_attempts,
            )
            append_checkpoint(self.results_path, record)
            completed[case.id] = record

        pending_count = len(target_cases) - len(completed)
        status = "completed" if pending_count == 0 else "partial"

        summary = summarize_records(list(completed.values()), self.config.mode)
        summary.update(
            {
                "status": status,
                "target_case_count": len(target_cases),
                "completed_case_count": len(completed),
                "pending_case_count": pending_count,
                "skipped_unanswerable_count": len(selected) - len(target_cases),
                "model_call_attempts": self.runtime.model_call_attempts,
                "stopped_by_model_call_limit": stopped_by_limit,
                "results_path": str(self.results_path),
                "workspace_dir": str(self.config.workspace_dir),
            }
        )
        self.summary_path.write_text(
            json.dumps(summary, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        return {**summary, "summary_path": str(self.summary_path)}

    def _select_cases(self) -> list[BenchmarkCase]:
        selected_ids = set(self.config.case_ids)
        if selected_ids:
            known_ids = {case.id for case in self.cases}
            if missing_ids := selected_ids.difference(known_ids):
                raise ValueError(f"unknown benchmark case ids: {sorted(missing_ids)}")
            return [case for case in self.cases if case.id in selected_ids]
        return self.cases


async def run_recall(config_path: Path) -> dict[str, Any]:
    """Run one in-process TadaAsk recall benchmark batch."""
    config = load_recall_config(config_path)

    # 全新运行不复用之前的检查点和调用日志
    if not config.resume:
        for path in (
            config.run_dir / "recall.jsonl",
            config.run_dir / "model-calls.jsonl",
            config.run_dir / "recall-summary.json",
        ):
            path.unlink(missing_ok=True)

    return await _run_config(config)


async def run_smoke(resource_root: Path) -> dict[str, Any]:
    """用内置数据包试跑完整检索流程，退出后仅保留终端报告"""
    bundle = resource_root / "smoke"
    audit_bundle(bundle, resource_root / "configs" / "smoke.json")
    with TemporaryDirectory(prefix="tadaask-smoke-") as directory:
        root = Path(directory)
        config = RecallRunConfig(
            bundle_dir=bundle,
            workspace_dir=root / "workspace",
            run_dir=root / "run",
            mode=BenchmarkSearchMode.FAST,
            resume=False,
            rebuild_workspace=False,
        )
        summary = await _run_config(config)
    for key in ("run_id", "workspace_dir", "results_path", "summary_path"):
        summary.pop(key, None)
    return summary


async def _run_config(config: RecallRunConfig) -> dict[str, Any]:
    from .tadaask import TadaAskRuntime

    cases = load_jsonl(config.bundle_dir / "cases.jsonl", BenchmarkCase)
    documents = load_jsonl(config.bundle_dir / "documents.jsonl", BenchmarkDocument)
    async with TadaAskRuntime.open(config) as runtime:
        return await RecallRunner(
            config=config,
            cases=cases,
            documents=documents,
            runtime=runtime,
        ).run()
