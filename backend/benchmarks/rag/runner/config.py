import tomllib
from datetime import UTC, datetime
from itertools import combinations
from pathlib import Path

from .schemas import BenchmarkSearchMode, RecallRunConfig


BACKEND_ROOT = Path(__file__).resolve().parents[3]
DATA_ROOT = BACKEND_ROOT / "data" / "benchmarks" / "rag"


def _run_directory(mode: BenchmarkSearchMode, resume_id: str | None) -> Path:
    root = (DATA_ROOT / "runs").resolve()
    if resume_id is None:
        return root / f"{mode.value}-{datetime.now(UTC):%Y%m%dT%H%M%S%fZ}"

    if (
        not resume_id
        or resume_id in (".", "..")
        or any(ch in resume_id for ch in "/\\:")
        or resume_id.endswith((" ", "."))
    ):
        raise ValueError("--resume requires a single run directory name")
    directory = root / resume_id
    if directory.resolve() != directory or directory.parent != root:
        raise ValueError("--resume must refer to a direct child of runs")
    for name in ("recall.jsonl", "recall-summary.json", "model-calls.jsonl"):
        if (directory / name).is_symlink():
            raise ValueError("Cannot resume through a linked result file")
    checkpoint = directory / "recall.jsonl"
    if not checkpoint.is_file() or not checkpoint.stat().st_size:
        raise ValueError("No checkpoints found. Start a new run without --resume")
    return directory


def _check_directories(bundle: Path, workspace: Path, results: Path) -> None:
    for left, right in combinations((bundle, workspace, results), 2):
        if left.is_relative_to(right) or right.is_relative_to(left):
            raise ValueError(
                "Bundle, workspace and results directories must be separate"
            )


def rebuild_target(config: RecallRunConfig) -> Path:
    """删除前核对真实路径和工作区标记，拒绝经链接跳转的目标"""
    root = DATA_ROOT / "workspaces"
    target = config.workspace_dir.absolute()
    if (
        target == root
        or not target.is_relative_to(root)
        or target.resolve() != target
        or ".." in target.parts
    ):
        raise ValueError(
            "Only dedicated directories below data/benchmarks/rag/workspaces may be rebuilt"
        )
    _check_directories(config.bundle_dir.resolve(), target, config.run_dir.resolve())
    if not target.exists():
        return target
    if not target.is_dir():
        raise ValueError("Expected a benchmark workspace directory")
    markers = (target / "index.json", target / "index.json.tmp")
    if any(target.iterdir()) and not any(
        marker.is_file() and not marker.is_symlink() for marker in markers
    ):
        raise ValueError("Unrecognized benchmark workspace. Choose a new workspace_dir")
    return target


def load_recall_config(
    path: Path, *, resume_id: str | None = None, rebuild: bool = False
) -> RecallRunConfig:
    """从 TOML 读取实验参数，仅由本次命令决定是否重建或续跑"""
    if rebuild and resume_id is not None:
        raise ValueError("Choose either --rebuild or --resume")
    with path.open("rb") as handle:
        raw = tomllib.load(handle)

    benchmark = raw["benchmark"]
    legacy = sorted({"resume", "rebuild_workspace", "run_dir"}.intersection(benchmark))
    if legacy:
        raise ValueError(
            f"Remove {', '.join(legacy)} from [benchmark]. "
            "Use recall for a new run, recall --resume <run-id> to continue "
            "or recall --rebuild to rebuild"
        )

    mode = BenchmarkSearchMode(benchmark["mode"])
    default_bundle = DATA_ROOT / "bundles" / "v1"
    bundle = (BACKEND_ROOT / benchmark.get("bundle_dir", default_bundle)).resolve()
    name = "baseline-v1" if bundle == default_bundle.resolve() else bundle.name
    requested_workspace = BACKEND_ROOT / benchmark.get(
        "workspace_dir", DATA_ROOT / "workspaces" / name
    )
    workspace = requested_workspace.resolve()
    if rebuild and workspace != requested_workspace:
        raise ValueError("Cannot rebuild through a link or indirect path")
    run_dir = _run_directory(mode, resume_id)
    _check_directories(bundle, workspace, run_dir.parent)
    config = RecallRunConfig.model_validate(
        {
            **benchmark,
            "bundle_dir": bundle,
            "workspace_dir": workspace,
            "run_dir": run_dir,
            "resume": resume_id is not None,
            "rebuild_workspace": rebuild,
            "app": raw.get("app", {}),
            "search": raw.get("search", {}),
            "query_expansion": raw.get("query_expansion"),
        }
    )
    if rebuild:
        # 正式入口先拒绝不安全的目录，删除前还需按当时的文件系统状态核对
        rebuild_target(config)
    if config.search.top_k < 5:
        raise ValueError("search.top_k must be at least 5 for Recall@5")
    if config.mode == BenchmarkSearchMode.FAST:
        return config

    query_expansion = config.query_expansion
    if query_expansion is None:
        raise ValueError(
            "query_expansion.provider and query_expansion.model are required "
            "for adaptive/full recall"
        )
    if query_expansion.base_url and "PORT" in query_expansion.base_url.upper():
        raise ValueError("query_expansion.base_url still contains a placeholder")
    if query_expansion.provider != "ollama" and (
        query_expansion.api_key is None
        or not query_expansion.api_key.get_secret_value()
    ):
        raise ValueError("query_expansion.api_key is required by this provider")
    return config
