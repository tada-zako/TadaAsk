# TadaAsk RAG Benchmark

在 `backend/` 下执行以下命令。工具支持准备数据、静态校验和进程内检索评测。评测跳过不可回答的问题，衡量文档和证据召回率，不评价最终回答。

## 本地校验

```sh
uv sync --group dev --group benchmark
uv run --group benchmark python -m benchmarks.rag validate
uv run --group benchmark pytest benchmarks/tests -m "not live"
```

`validate` 默认检查仓库内的 [Smoke 数据](resources/smoke/)，无需下载公开数据或调用模型。后端默认测试目录不包含 `benchmarks/tests/`，需单独运行。

## 构建基准数据包

`download` 会联网下载 [CMRC 2018](https://github.com/ymcui/cmrc2018)、[SQuAD 2.0](https://rajpurkar.github.io/SQuAD-explorer/) 和 [TechQA-RAG-Eval](https://huggingface.co/datasets/nvidia/TechQA-RAG-Eval)。`build` 将这些来源与人工用例组合到 `data/benchmarks/rag/bundles/v1/`。仅在确认替换现有数据包时使用 `build --overwrite`。

```sh
uv run --group benchmark python -m benchmarks.rag download
uv run --group benchmark python -m benchmarks.rag build
uv run --group benchmark python -m benchmarks.rag validate --bundle data/benchmarks/rag/bundles/v1 --config benchmarks/rag/resources/configs/baseline-v1.json
```

## 运行召回评测

将 [recall.example.toml](recall.example.toml) 复制为同目录的 `recall.toml`，保留已有本地配置。相对路径以 `backend/` 为基准。不要提交凭据、下载数据或逐题记录。

- 首次运行可选择 `fast`，用 `case_ids` 限定样本。运行会构建或复用索引，需要本地嵌入模型，启用重排时还需要重排模型。
- `adaptive` 和 `full` 可能调用外部模型并产生费用。运行前确认授权，配置 `[query_expansion]` 和调用预算。
- 修改 `[app]` 后，将 `rebuild_workspace` 设为 `true` 前先确认工作目录可删除。切换实验配置时使用独立的 `run_dir`，仅在继续同一实验时复用检查点。

```sh
uv run --group benchmark python -m benchmarks.rag recall --config benchmarks/rag/recall.toml
```

在 `run_dir` 查看逐题结果 `recall.jsonl` 和汇总 `recall-summary.json`。Document Recall 按目标文档 ID 计分，Evidence Recall 要求同一文档的单个召回片段包含归一化后的完整标注证据。跨片段的证据可能被计为未命中。
