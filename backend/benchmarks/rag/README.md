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

## 用内置数据试跑

安装依赖后，在 `backend/` 执行一条命令即可检查建库、检索与计分流程。

```sh
uv run --group benchmark python -m benchmarks.rag smoke
```

`smoke` 先校验内置数据包，再在临时目录建库，用 Fast 检索全部可回答题，退出时清理本次目录。无需 `recall.toml`，不会下载公开数据集或调用查询扩展模型。首次使用时可能联网获取本地分词器、嵌入和重排模型。只想检查数据且不加载模型时用 `validate`。

当前数据包有 8 篇文档，正常完成 9 题并跳过 1 题，扩展调用为 0。终端输出 JSON，失败或未完成时退出码非零。此命令不设分数门槛，也不单独判定全文和向量两路是否正常。如需保存成绩，使用下方的 `recall`。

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

准备好数据包后，在 `benchmarks/rag/recall.toml` 写入以下最小配置，也可复制 [完整示例](recall.example.toml) 后按需修改。相对路径以 `backend/` 为基准。

```toml
[benchmark]
mode = "fast"
```

```sh
uv run --group benchmark python -m benchmarks.rag recall
```

首次运行会建库，之后默认校验并复用索引。每次都为当前选题新建结果目录。可加 `--config benchmarks/rag/recall.toml` 指定其他配置文件。开始评测时，标准错误输出会显示 `run_id` 和结果目录，标准输出保留 JSON。

| 操作 | 命令（省略 `uv run --group benchmark python -m benchmarks.rag`） | 结果 |
| --- | --- | --- |
| 新实验 | `recall` | 保留历史成绩，重新评测选中的可回答题 |
| 中断后继续 | `recall --resume fast-20261226T090000123456Z` | 用实际运行 ID 替换示例，只补未完成题 |
| 重建索引 | `recall --rebuild` | 删除并重建当前工作区，另存新成绩 |

`--resume` 和 `--rebuild` 互斥。续跑只接受单个目录名，需用当前 TOML 提供本次凭据。若中断时还没有完成任何题，直接重新执行 `recall`。

### 迁移旧配置

从 `[benchmark]` 中删除 `run_dir`、`resume` 和 `rebuild_workspace`。例如，原先用 `resume = false` 开新实验，现在直接执行 `recall`。原先用 `rebuild_workspace = true`，现在只在确认可以删除工作区时执行一次 `recall --rebuild`。保留任一旧键都会在修改目录前报错。P5 索引仍可复用，缺少实验指纹的旧成绩可查看，请用 `recall` 开始新实验。

### 工作区与断点续跑

- 默认数据包为 `data/benchmarks/rag/bundles/v1`，工作区为 `data/benchmarks/rag/workspaces/baseline-v1`。其他数据包默认使用 `workspaces/<数据包目录名>`。同名包或多套切分实验可分别设置 `workspace_dir`。数据包、工作区与结果目录须互不嵌套。
- 索引按文档顺序、ID、后缀、内容、嵌入配置、实际切分参数及索引版本校验。省略 `chunk_overlap_tokens` 时默认 150，显式填 0 时按块长的 15% 向下取整。索引不兼容时优先改用新工作区。
- 重建仅允许项目 `data/benchmarks/rag/workspaces/` 下的专用子目录，不允许链接跳转。非空目录必须有 `index.json` 或 `index.json.tmp`。外部工作区可建库和复用。续跑需要已有索引，初始化 SQLite 和全文检索仍需写权限。
- `case_ids` 只控制执行和汇总范围。续跑时会核对全部检查点的索引 UID、模式、有效参数和完整可回答题集的查询及标注证据。缩小再恢复题目范围可以复用成绩。重建索引、更换检索参数、查询扩展模型、有效查询或证据后请开新实验。服务地址、同名模型权重和代码版本变化不会自动识别。
- Adaptive 和 Full 可能调用外部模型并产生费用，运行前请确认授权并配置 `[query_expansion]` 和预算。限速、重试和预算可在续跑时调整。每次启动重新计数，汇总中的模型尝试数仅统计本次，召回指标包含复用成绩。

### 查看成绩

在 `data/benchmarks/rag/runs/<run-id>/` 查看逐题结果 `recall.jsonl`、汇总 `recall-summary.json` 和有调用时的 `model-calls.jsonl`。汇总中的 `parameters` 记录生效的建库、检索、重排和扩展参数，不含密钥或服务地址。检索模式表示请求配置，Adaptive 可能在执行时转入 Full。

Document Recall 按目标文档 ID 计分。Evidence Recall 要求同一文档的单个召回片段包含归一化后的完整标注证据。跨片段的证据可能被计为未命中。
