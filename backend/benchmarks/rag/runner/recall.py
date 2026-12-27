import json
import sys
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
        if not self.config.resume:
            self.config.run_dir.mkdir(parents=True, exist_ok=True)
        selected = _select_cases(self.cases, self.config.case_ids)
        target_cases = {
            case.id: case
            for case in selected
            if case.question_type != QuestionType.UNANSWERABLE
        }
        parameters = self.runtime.parameters
        fingerprint = _evaluation_fingerprint(parameters, self.cases)
        records = load_checkpoints(self.results_path, resume=self.config.resume)
        if self.config.resume:
            if not records:
                raise ValueError(
                    "No checkpoints found. Start a new run without --resume"
                )
            await self.runtime.reuse_corpus(
                bundle_dir=self.config.bundle_dir, documents=self.documents
            )
            # 即使本次选题与历史记录没有交集，也要核对整个实验
            if any(
                record.mode != self.config.mode
                or record.index_uid != self.runtime.index_uid
                or record.evaluation_fingerprint != fingerprint
                for record in records
            ):
                raise ValueError(
                    "Incompatible checkpoint. Start a new run without --resume"
                )
        elif target_cases:
            await self.runtime.prepare_corpus(
                bundle_dir=self.config.bundle_dir, documents=self.documents
            )

        completed = {r.case_id: r for r in records if r.case_id in target_cases}
        pending_cases = [
            case for key, case in target_cases.items() if key not in completed
        ]
        stopped_by_limit = False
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
                evaluation_fingerprint=fingerprint,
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
                "run_id": self.config.run_dir.name,
                "parameters": parameters,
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


def _evaluation_fingerprint(
    parameters: dict[str, Any], cases: list[BenchmarkCase]
) -> str:
    from app.utils.cache_keys import stable_hash

    # 全部可回答题决定实验条件，选题和调用预算只影响本次执行
    return stable_hash(
        {
            "parameters": parameters,
            "cases": [
                [
                    case.id,
                    case.expected_standalone_query or case.question,
                    [e.model_dump(mode="json") for e in case.gold_evidence],
                ]
                for case in sorted(cases, key=lambda c: c.id)
                if case.question_type != QuestionType.UNANSWERABLE
            ],
        }
    )


def _select_cases(
    cases: list[BenchmarkCase], case_ids: list[str]
) -> list[BenchmarkCase]:
    selected_ids = set(case_ids)
    if not selected_ids:
        return cases
    if missing_ids := selected_ids.difference(case.id for case in cases):
        raise ValueError(f"unknown benchmark case ids: {sorted(missing_ids)}")
    return [case for case in cases if case.id in selected_ids]


async def run_recall(
    config_path: Path, *, resume_id: str | None = None, rebuild: bool = False
) -> dict[str, Any]:
    config = load_recall_config(config_path, resume_id=resume_id, rebuild=rebuild)
    return await _run_config(config, formal=True)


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


def _start_run(
    config: RecallRunConfig,
    cases: list[BenchmarkCase],
    documents: list[BenchmarkDocument],
) -> None:
    """在打开工作区前核对清单和选题，为新实验独占创建结果目录"""
    selected = _select_cases(cases, config.case_ids)
    document_ids = {d.id for d in documents}
    if (
        not documents
        or len(document_ids) != len(documents)
        or len({c.id for c in cases}) != len(cases)
    ):
        raise ValueError("Expected a non-empty corpus and unique document and case IDs")
    if config.rebuild_workspace and not any(
        c.question_type != QuestionType.UNANSWERABLE for c in selected
    ):
        raise ValueError("Cannot rebuild without an answerable case")
    for case in cases:
        for evidence in case.gold_evidence:
            if evidence.document_id not in document_ids:
                raise ValueError(
                    f"Unknown evidence document {evidence.document_id} for {case.id}"
                )
    for doc in documents:
        path = (config.bundle_dir / doc.relative_path).resolve()
        if not path.is_relative_to(config.bundle_dir) or not path.is_file():
            raise ValueError(f"Invalid or missing document file: {doc.id}")
    if config.resume:
        if not (config.workspace_dir / "index.json").is_file():
            raise ValueError("Missing index.json. Start a new run without --resume")
    else:
        config.run_dir.mkdir(parents=True, exist_ok=False)
    print(
        f"run_id={config.run_dir.name} run_dir={config.run_dir}",
        file=sys.stderr,
        flush=True,
    )


async def _run_config(
    config: RecallRunConfig, *, formal: bool = False
) -> dict[str, Any]:
    from .tadaask import TadaAskRuntime

    cases = load_jsonl(config.bundle_dir / "cases.jsonl", BenchmarkCase)
    documents = load_jsonl(config.bundle_dir / "documents.jsonl", BenchmarkDocument)
    if formal:
        _start_run(config, cases, documents)
    async with TadaAskRuntime.open(config) as runtime:
        return await RecallRunner(
            config=config,
            cases=cases,
            documents=documents,
            runtime=runtime,
        ).run()
