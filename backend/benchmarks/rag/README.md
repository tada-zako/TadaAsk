# TadaAsk RAG Benchmark

TadaAsk 内置的 RAG 召回评测工具，支持数据准备、静态校验和进程内检索评测。以下命令均在 `backend/` 目录下执行。

## 本地校验

```sh
uv sync --group dev --group benchmark
uv run --group benchmark python -m benchmarks.rag validate
uv run --group benchmark pytest benchmarks/tests -m "not live"
```

- `validate` 默认校验内置的 [Smoke 数据集](resources/smoke/)，检查文档文件、证据引用和配置中预设的统计值，并输出汇总结果。此步骤不构建索引，也不调用模型。
- `pytest` 运行 `benchmarks/tests/` 下的工具测试，排除标记为 `live` 的用例。后端应用默认只执行 `tests/` 下的测试，不会执行 `benchmarks` 内置的测试集，因此需要显式指定目录。

## 构建基准数据包

```sh
uv run --group benchmark python -m benchmarks.rag download
uv run --group benchmark python -m benchmarks.rag build
uv run --group benchmark python -m benchmarks.rag validate --bundle data/benchmarks/rag/bundles/v1 --config benchmarks/rag/resources/configs/baseline-v1.json
```

- `download` 会联网下载 [CMRC 2018](https://github.com/ymcui/cmrc2018)、[SQuAD 2.0](https://rajpurkar.github.io/SQuAD-explorer/) 和 [TechQA-RAG-Eval](https://huggingface.co/datasets/nvidia/TechQA-RAG-Eval)。
- `build` 将公开数据集与内置用例合并到 `data/benchmarks/rag/bundles/v1/`。仅在确认要替换现有数据包时使用 `build --overwrite`。
- `validate` 通过 `--bundle` 指定新构建的数据包，并按 `--config` 指定的 Baseline v1 配置进行校验。

## 运行召回评测

将 [recall.example.toml](recall.example.toml) 复制到同目录的 `recall.toml`，并修改相关配置。相对路径以 `backend/` 为基准。

### 配置文件注意事项

- 首次运行可选择 `fast`。评测会跳过不可回答的用例，`case_ids` 只限定参与评测的用例，不缩小索引范围。
- 首次构建索引需要本地嵌入模型，启用重排时还需要重排模型。请将数据包、工作区和结果放在三个互不嵌套的目录里。
- `chunk_overlap_tokens` 省略时默认 `150`，显式填 `0` 会按块长的 15% 向下取整。
- 更换题目、标准答案、检索参数或扩展模型不参与索引校验，请换新 `run_dir` 避免混用成绩。
- 重建索引或遇到旧版检查点（无索引 UID）时请换新 `run_dir`；已有检查点且同时开启重建与续跑时，程序会在删库前中止。
- 续跑时模型调用预算会重新从零计数，汇总中的调用次数仅统计本次运行（召回指标包含复用成绩）。

**工作区与断点续跑**：

- **`workspace_dir`（索引记录存储路径）**：测评脚本会按语料（顺序、ID、后缀、内容）、嵌入配置、实际切分参数和索引版本校验指纹。移动数据包或切换检索模式可复用历史索引结果；校验失败（如旧版缺少指纹、建库中断、输入变更）时请换新目录，或设 `rebuild_workspace = true` 重建（用完改回 `false`）。
- **`run_dir`（测评结果路径）**：`resume = true` 续跑当前模式和选中题目，并绑定当前索引 UID；`resume = false` 会清空该目录的结果，但不触发重建索引。


> **注意**：`adaptive` 和 `full` 可能调用外部模型并产生费用。运行前请确认授权，配置 `[query_expansion]` 和调用预算。

```sh
uv run --group benchmark python -m benchmarks.rag recall --config benchmarks/rag/recall.toml
```

在 `run_dir` 查看逐题结果 `recall.jsonl` 和汇总 `recall-summary.json`。Document Recall 按目标文档 ID 计分，Evidence Recall 要求同一文档的单个召回片段包含归一化后的完整标注证据。跨片段的证据可能被计为未命中。
