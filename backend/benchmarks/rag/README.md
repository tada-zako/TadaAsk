# TadaAsk RAG Benchmark

TadaAsk 内置的 RAG 召回评测工具，支持数据准备、静态校验和进程内检索评测。以下命令都在 `backend/` 目录下执行。

## 本地校验

```sh
uv sync --group dev --group benchmark
uv run --group benchmark python -m benchmarks.rag validate
uv run --group benchmark pytest benchmarks/tests -m "not live"
```

- `validate` 默认校验内置的 [Smoke 数据集](resources/smoke/) 是否内容完全（文档、证据引用和预设统计），不会建立数据库、不会调用模型。
- `pytest` 需要显式指定 `benchmarks/tests`，后端默认测试命令不会执行 `benchmarks` 内置的测试集。

## 快速试跑

想确认 `benchmarks` 建库、检索、计分链路能跑通，可以直接运行内置数据：

```sh
uv run --group benchmark python -m benchmarks.rag smoke
```

`smoke` 会先校验内置数据（8 篇文档、9 道可回答题），在临时目录里以 Fast 模式跑完，退出后自动清理。
**首次运行**会下载本地分词、嵌入和重排模型。结果直接以 JSON 输出到终端。

> 这个命令只用来验证流程能跑通，不设分数门槛，也不会保存成绩。只想检查数据完整性、不想加载模型的话用 `validate`。

## 构建基准数据包

```sh
uv run --group benchmark python -m benchmarks.rag download
uv run --group benchmark python -m benchmarks.rag build
uv run --group benchmark python -m benchmarks.rag validate --bundle data/benchmarks/rag/bundles/v1 --config benchmarks/rag/resources/configs/baseline-v1.json
```

- `download` 会联网下载 [CMRC 2018](https://github.com/ymcui/cmrc2018)、[SQuAD 2.0](https://rajpurkar.github.io/SQuAD-explorer/) 和 [TechQA-RAG-Eval](https://huggingface.co/datasets/nvidia/TechQA-RAG-Eval)。
- `build` 将公开数据集和内置用例合并到 `data/benchmarks/rag/bundles/v1/`；需要覆盖旧数据包时加 `--overwrite`。
- `validate` 指定数据包和 Baseline v1 配置做数据完整性静态校验。

## 运行召回评测

准备好数据包后，在 `benchmarks/rag/recall.toml` 里写上最小配置即可（也可以复制 [recall.example.toml](recall.example.toml) 按需修改）。相对路径都以 `backend/` 为基准。

```toml
[benchmark]
mode = "fast"
```

```sh
uv run --group benchmark python -m benchmarks.rag recall
```

首次运行会建库，之后 recall 命令会默认复用已有索引记录；每次运行都会新建一个独立的结果目录，启动时会打印 `run_id` 和目录路径。
可以使用 `--config <path>` 指定其他配置文件。

| 场景           | 命令（省略 `uv run --group benchmark python -m benchmarks.rag`） | 说明                           |
| -------------- | ---------------------------------------------------------------- | ------------------------------ |
| 新跑一轮测试   | `recall`                                                         | 会复用索引记录，但新建结果目录 |
| 继续中断的测试 | `recall --resume <run-id>`                                       | 只补跑之前没有执行完的题       |
| 重建索引并重跑 | `recall --rebuild`                                               | 删除并重建工作区，新建结果目录 |

- `--resume` 和 `--rebuild` 不能同时使用。
- `--resume` 只接受 `runs/` 下的单个目录名，需要用当前 TOML 提供本次所需的模型凭据。

### 旧配置迁移

toml 文件中的 `[benchmark]` 下相关字段 `run_dir`、`resume` 或 `rebuild_workspace` 已经过时，请删除：这些键现在会直接报错拦截。

### 工作区与续跑规则

- **默认目录**：默认创建的数据包 `data/benchmarks/rag/bundles/v1`，工作区 `data/benchmarks/rag/workspaces/baseline-v1`（其他数据包默认使用 `workspaces/<数据包目录名>`）。数据包、工作区、结果目录不能互相嵌套。
- **索引复用**：按文档（顺序、ID、后缀、内容）、嵌入配置、实际切分参数和索引版本校验指纹。注意 `chunk_overlap_tokens` 省略时默认 `150`，显式填 `0` 会按块长的 15% 向下取整。指纹不兼容时，优先换个新的 `workspace_dir`。
- **重建限制**：`--rebuild` 只允许删除 `data/benchmarks/rag/workspaces/` 下的子目录，且非空目录里必须有 `index.json` 或 `index.json.tmp`，避免误删无关目录。外部工作区仍可正常建库和复用。
- **续跑校验**：要求工作区里已有 `index.json`，并核对所有检查点的索引 UID、检索模式、生效参数和完整可回答题集。`case_ids`、限速、重试和预算修改不会计入指纹计算，在续跑时调整。如果更换了检索参数、扩展模型或重建索引，推荐直接重新运行测试。
  > 续跑时模型预算会重新从零计数，汇总里的模型尝试次数**只算本次**，召回指标则包含复用成绩。
  Adaptive 和 Full 模式可能调用外部模型并**产生费用**，运行前请确认 `[query_expansion]` 和预算配置。

### 查看成绩

结果保存在 `data/benchmarks/rag/runs/<run-id>/`：

- `recall.jsonl`：逐题结果
- `recall-summary.json`：汇总分数，其中的 `parameters` 记录本次生效的建库、检索、重排和扩展参数（不含密钥或服务地址）
- `model-calls.jsonl`：有调用扩展模型时的调用日志
