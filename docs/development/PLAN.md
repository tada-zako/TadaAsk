# TadaAsk 后端架构升级计划

**本轮只做 [Benchmark 单轮优化](#benchmark-单轮优化)。** P1 至 P5 已合入 `main@06968ccb`，无需重复迁移。执行前先读 [AGENTS.md](../../AGENTS.md)、本地约定和 [PROGRESS.md 的交接](PROGRESS.md#下一会话从这里开始)。

| 阶段 | 已交付的能力 | 合并记录 |
| --- | --- | --- |
| P1 配置与资源 | [open_resources](../../backend/app/resources.py) 统一管理数据库、文件和向量存储 | `2e1f5dff` |
| P2 混合检索 | [HybridSearch](../../backend/app/rag/search/hybrid.py) 供 Chat 与评测共用 | `d28beb24` |
| P3 索引构建 | [DocumentIndexer](../../backend/app/rag/indexing/indexer.py) 接收解析文档和目标，输出阶段与批次进度 | `ff08291c` |
| P3.5 业务事务 | [正文准备](../../backend/app/services/indexing/content.py)、[领取与状态转换](../../backend/app/services/indexing/lifecycle.py)、[索引编排](../../backend/app/services/indexing/source_item_indexing.py) 分离 | `ff08291c` |
| P3.6 缺陷修复 | [任务管理器](../../backend/app/services/jobs/rag_job_manager.py)按条目分配任务，独立关闭慢订阅。手动删除与网页清理共用[删除服务](../../backend/app/services/sources/deletion.py) | `d960de72`、`f8ddaf83` |
| P4 与查询取消修复 | [RAGRuntime](../../backend/app/rag/runtime.py) 已通过独立读写和资源归属验收。[混合检索](../../backend/app/rag/search/hybrid.py)在取消或全文召回失败时等待在途向量查询退出 | `56f488b2`（PR #24） |
| P5 入口迁移 | [Web](../../backend/app/main.py) 与[评测](../../backend/benchmarks/rag/runner/tadaask.py)共用 Runtime，评测建库与续跑校验已交付 | `06968ccb`（PR #25） |

## 关键决策及理由

目标是在独立 Python 进程打开指定工作区，索引已解析文档、按指定范围检索并释放资源。Web、Benchmark 和未来工具共用核心算法。保留模块化单体、SQLite、Chroma 和现有 ORM。暂不引入 Agent、MCP、插件系统、微服务或独立发行包。

依赖方向保持为入口组装资源，上层服务调用 `app/rag/`。核心算法可依赖显式传入的存储和模型，不反向导入 API、聊天、任务管理或评测。查询扩展影响召回，放在 RAG。多轮改写依赖会话，留在 Chat。

- **资源归入口管理。** 每个工作区显式传入配置和依赖。借用方不关闭外部资源。Web 停止时先等待后台 Job 退出，再关闭向量库和数据库。
- **RAG 负责索引与检索。** [检索模型](../../backend/app/rag/search/models.py)区分授权范围、执行参数与结果。上层[筛选来源](../../backend/app/crud/rag_search.py)，保留管理员与访客的权限差异。空范围短路，[SQLiteSearchReader](../../backend/app/rag/storage/sqlite_search.py) 按范围映射候选，回读详情时复核 `COMPLETED`。保留 RRF 排名、权重、实际执行模式与按次隔离的调试信息。
- **业务层控制发布。** 本地上传仅存原件，首次索引按需解析，网页抓取直接保存正文。缺失和空正文含义不同。重建时先按旧映射清向量再清片段，空文档也清旧。写入先提交 SQL 映射再写向量，失败可按映射清理。恢复复用正文并重建索引。业务层负责暂停检查点、进度、终态提交与 SSE，Chat 负责会话改写和引用快照。
- **评测按文档验收。** 评测负责准备语料与清单，业务索引服务负责解析和发布。`SYNC_COMPLETE` 仅表示流程结束，完成数须等于预期且失败、暂停、跳过都为零才写 `index.json`。保留清单复用、文档映射、模型预算、断点续跑和计分口径。

## 异步会话与事务规范

**自行创建写会话时，外层管理会话，内层管理事务。** 适用于 API、Service、RAG 存储和评测。沿用 [get_db](../../backend/app/api/deps.py) 和 [SQLiteIndexStore](../../backend/app/rag/storage/sqlite_index.py) 的写法，等价的两层嵌套也可以。

```python
async with self.session_factory() as session, session.begin():
    ...  # 短事务内执行数据库写入
```

- 避免 `async with self.session_factory.begin() as session`，包括 `factory.begin()` 等别名。[锁定版本](../../backend/uv.lock) SQLAlchemy 2.0.49 的 [`_AsyncSessionContextManager.__aexit__`](https://github.com/sqlalchemy/sqlalchemy/blob/rel_2_0_49/lib/sqlalchemy/ext/asyncio/session.py#L1784-L1804) 依次等待事务和会话退出。若前者在提交或回滚时抛错，后者会被跳过。分开管理可确保外层仍执行退出。不能据此断言每次都泄漏连接。
- 只读用 `async with factory() as session`。借用调用方的会话时保留原事务归属。已有 `session.begin()` 和 `engine.begin()` 不在禁用范围内。等待 worker、解析、嵌入和外部存储操作均放在业务事务外。
- 后端交付前在仓库根目录运行 `rg -n '\.begin\(\) as session\b' backend/app backend/benchmarks backend/tests`，逐项检查是否为会话工厂。改动会话边界时，用隔离数据库验证正常、事务体出错和提交失败三条路径，检查会话退出、连接归还、异常传播与下一阶段副作用。P3.5 的历史验证见[评审收尾结果](PROGRESS.md#p35-评审收尾结果)。

## 已交付的 Runtime 契约

从 `app.rag.runtime` 导入 [RAGRuntime](../../backend/app/rag/runtime.py)。保留子模块入口，避免 `app.resources` 与 `app.rag` 包初始化时循环导入。公开字段为 `resources`、`indexer`、`searcher` 和 `embedding_tokenizer`。Web 的 TokenCounter 与切分器共用分词器。启动时同步加载模型和分词器，读写共享同一工作区、嵌入实例和全文分词配置。

- `async with RAGRuntime.open(settings=..., migrate=...) as runtime` 自行打开可写工作区。迁移开关只控制 Alembic，两种取值都会初始化 FTS。正常退出或装配失败时由 [open_resources](../../backend/app/resources.py) 先关闭向量库，再关闭数据库。
- `RAGRuntime.from_resources(settings=..., resources=...)` 同步借用已初始化的资源，外层负责关闭。Runtime 不接管调用方创建的任务。
- 首次建源时由调用方创建集合，后续使用原集合。索引目标须已提交、由调用方独占且暂不可检索。条目和集合来自同一工作区的同一来源。正常消费完索引进度后才可按身份、版本和状态发布。提前退出应关闭异步生成器，取消或异常时不发布。
- 取消检索后仍须等待任务退出再释放资源。并行查询取消排队任务，用 [wait_for_storage](../../backend/app/utils/async_tasks.py) 等待已启动的向量操作，按来源顺序收集结果。等待耗时取决于底层存储。

[独立验收](PROGRESS.md#p4-独立运行与验收)和[查询取消修复](PROGRESS.md#查询取消的独立修复)已有交付记录。原实施步骤可用 `git show 56f488b2:docs/development/PLAN.md` 查阅。

[P5 迁移与验收](PROGRESS.md#p5-迁移与验收)已完成。Web 借用工作区，评测自行打开。评测在事务外建集合和保存原件，完整索引后原子发布清单。复用时校验索引指纹和 SQLite 来源，续跑还要核对来源 UID。历史计划见 `git show 06968ccb:docs/development/PLAN.md`。

## Benchmark 单轮优化

**一个阶段交付。** 日常开发用内置 Smoke 快速试跑。正式评测默认复用索引、另存成绩，只有显式指定才续跑或重建。汇总保留生效参数，防止串用不同条件下的成绩。以下路径相对 `backend/`。

只调整 Benchmark 命令入口、配置解析、运行器、使用说明与必要的既有测试。保持下载、构建、静态校验、评分和预算口径不变。不引入实验管理工具，不改 `app/`、数据库、Web 或前端。

### 一条命令试跑

在 [CLI](../../backend/benchmarks/rag/__main__.py) 增加无参数子命令 `smoke`。依赖安装后从 `backend/` 执行 `uv run --group benchmark python -m benchmarks.rag smoke`。它不读取 `recall.toml`，不下载公开数据集，不调用查询扩展模型。仍使用 [Runtime](../../backend/app/rag/runtime.py) 的本地模型配置，首次运行可能联网获取分词器、嵌入和重排模型。在 [README](../../backend/benchmarks/rag/README.md) 将这条命令与无需模型的 `validate` 分开介绍。

在 [recall.py](../../backend/benchmarks/rag/runner/recall.py) 将读取数据包、打开适配器和运行 `RecallRunner` 的逻辑抽成接受 `RecallRunConfig` 的内部异步函数，`run_recall` 和 Smoke 共用。沿用 CLI 的 JSON 输出与标准错误日志，不写临时 TOML。

```python
# 放在由 CLI 通过 asyncio.run 调用的异步函数内，与 validate 共用内置路径
bundle = RESOURCE_ROOT / "smoke"
audit_bundle(bundle, RESOURCE_ROOT / "configs" / "smoke.json")
with TemporaryDirectory(prefix="tadaask-smoke-") as directory:
    root = Path(directory)
    config = RecallRunConfig(
        bundle_dir=bundle, workspace_dir=root / "workspace", run_dir=root / "run",
        mode=BenchmarkSearchMode.FAST, resume=False, rebuild_workspace=False,
    )
    summary = await _run_config(config)
# 成功返回前已退出 Runtime，临时路径不出现在终端报告
```

- 每次重新建库、执行全部可回答题目。只清理本次临时目录，不触碰已有工作区和成绩。终端保留状态、题数、指标和模型尝试数，去掉 `run_id`、`workspace_dir`、`results_path`、`summary_path`。需要持久化时沿用 `recall`。
- 校验、建库、检索异常沿用命令失败路径，未完成时返回非零退出码。内置数据当前应建库 8 篇，完成 9 题、跳过 1 题，扩展调用为 0。数量用于验收，代码从数据包获得。试跑验证流程，不设模型分数门槛，也不表示全文和向量两路都正常。

### 正式评测的启动方式与目录

**命令决定这次做什么，TOML 保存实验参数。** 在 [CLI](../../backend/benchmarks/rag/__main__.py) 给 `recall` 增加 argparse 互斥组，保留 `--config`。以 `backend/` 为工作目录，下表省略 `uv run --group benchmark python -m benchmarks.rag`。

| 命令 | 工作区 | 结果目录 |
| --- | --- | --- |
| `recall` | 首次建库，已有索引按 P5 校验后复用，不兼容就提示 | 新建，执行所有选中的可回答题，保留历史结果 |
| `recall --resume <run-id>` | 校验并复用已有索引，不重建，找不到或不匹配就停止 | 仅使用指定的已有目录，校验后只补待答题 |
| `recall --rebuild` | 明确重建当前评测工作区 | 新建，原成绩仍可查看，旧索引 UID 对应的任务不能继续 |

**配置与兼容。** 在 [配置加载](../../backend/benchmarks/rag/runner/config.py) 集中解析目录。示例的 `[benchmark]` 最小只需 `mode = "fast"`。保留正式评测的 TOML 入口、既有模型校验和相对 `backend/` 解析路径的规则。`smoke` 无需配置文件。

- `bundle_dir` 默认 `data/benchmarks/rag/bundles/v1`，对应工作区沿用原示例 `data/benchmarks/rag/workspaces/baseline-v1`，可直接复用现有索引。保留 `workspace_dir` 作为可选覆盖，适合并存不同切分实验。显式选择其他数据包时，用 `workspaces/<数据包目录名>` 作为默认位置。同名包可显式指定不同工作区，指纹不符时不得自动覆盖。
- 结果统一放在 `data/benchmarks/rag/runs/<run-id>`。新运行用模式和 UTC 时间生成可读 ID，带微秒，正式入口在配置校验通过后、打开适配器前用 `mkdir(parents=True, exist_ok=False)` 独占创建新结果目录，冲突就报错，禁止落入旧目录。ID 就是目录名。正式运行开始前将 ID 和结果目录输出到 stderr，便于中断后找到它。最终汇总也包含 `run_id`（取 `config.run_dir.name`），stdout 仍为 JSON。无需“最近一次”指针、注册表或扫描目录。
- `--resume` 只接受单个目录名。拒绝空值、路径和越界引用，解析后必须是 runs 的直接子目录，且存在非空 `recall.jsonl`。没有完成记录时直接重新 `recall`。续跑沿用当前指定的 TOML，不从结果恢复凭据。无需手工指定 `run_dir`。
- 从 [示例](../../backend/benchmarks/rag/recall.example.toml) 移除 `run_dir`、`rebuild_workspace` 和 `resume`。旧 TOML 含这些键时，一次列出需移除的键及替代命令，停止且不改任何目录。不要静默忽略旧的续跑意图，避免意外重跑消耗模型预算。README 给出迁移示例，不改用户本地 TOML。

**沿用现有内部配置。** 在 `run_recall` 和 `load_recall_config` 原路径参数后增加可选关键字 `resume_id=None, rebuild=False`，由同一个加载入口将 CLI 意图转换为 [RecallRunConfig](../../backend/benchmarks/rag/runner/schemas.py)。保留具体路径和现有两个内部字段，避免将 CLI 逻辑传到检索层。移除 [run_recall](../../backend/benchmarks/rag/runner/recall.py) 中启动前逐个 unlink 结果文件的代码。

```python
# 只从本次命令派生动作，拒绝程序化调用同时传两项
if rebuild and resume_id is not None:
    raise ValueError("Choose either --rebuild or --resume")
resume = resume_id is not None
run_id = resume_id if resume else new_run_id(mode)
run_dir = runs_root / run_id
# 配置对象显式传 resume=resume, rebuild_workspace=rebuild
```

- 在正式入口先验证参数、数据包清单及路径，确保语料、工作区与结果目录互不嵌套。`--rebuild` 进入适配器前复用现有选题逻辑，无效题号或未选中可回答题时提前报错，避免先删索引。`--resume` 在打开 Runtime 前要求正式清单存在，这里的复用指不建库，初始化数据库与 FTS 仍需要可写目录。运行器始终调用 `reuse_corpus`，不得因本次所选题目与历史记录无交集而走新建路径。
- [适配器](../../backend/benchmarks/rag/runner/tadaask.py) 保留唯一的工作区重建位置。两个内部开关同时为真时直接拒绝。仅允许显式 `--rebuild` 删除解析后严格位于本项目 `data/benchmarks/rag/workspaces/` 下的专用子目录。禁止根目录、链接跳转、与数据包或结果目录重叠的目标。非空目标需有 `index.json` 或 `index.json.tmp` 作为工作区标记，无法确认时提示改用新工作区。普通运行和续跑均不可删库。自定义外部工作区仍可正常构建与复用。
- 将旧报错中的 `rebuild_workspace=true`、`resume=false` 和手工切换 `run_dir` 提示更新为对应命令。原有运行预算仍按本次控制器实例计算。

### 正式成绩与续跑

P5 已校验语料和建库参数，检查点也绑定了索引 UID。但同一索引允许调整召回参数。当前运行器按模式和题目 ID 查找成绩，即使改了 `top_k` 或标准证据，也可能跳过检索。因此复用一份生效参数同时服务于汇总与续跑校验，**不改 P5 的索引指纹和 `index.json`**。

**参数从执行位置取。** 在[适配器](../../backend/benchmarks/rag/runner/tadaask.py)中使用现有 `index_options`，保留 `Settings` 解析后的切分量与嵌入信息。将 `retrieve` 里创建的 [HybridSearchOptions](../../backend/app/rag/search/models.py) 改为每次装配构造一次，只读复用。用同一实例的 `model_dump(mode="json")` 取得检索默认值和覆盖值。在 `open` 中将实际生效的重排后端和模型名传给 `_build`，不要并入 `index_options`，否则会使旧索引失效。由适配器向运行器提供一个仅含下列字段的 `parameters` 字典。

| 字段 | 内容 |
| --- | --- |
| `index` | 现有 `index_options`，含版本、策略、切分参数、嵌入后端与模型 |
| `search` | 实际传给检索器的选项，含请求模式、候选数、重排开关及阈值 |
| `rerank` | 启用时取 Settings 中的重排后端、模型名，关闭时为 `None` |
| `query_expansion` | Adaptive 和 Full 使用的提供方与模型名，Fast 为 `None` |

将 `parameters` 写入 `recall-summary.json` 和返回结果。保留原字段与 [Recall@1、3、5 口径](../../backend/benchmarks/rag/runner/results.py)。只采集表中字段，不序列化整个 Settings、TOML、密钥或服务地址。报告记录请求配置，不声称识别了实际分支、远端同名模型的版本或代码变化。此类变化仍需独立结果目录。

**同一次运行只用一套实验条件。** 在 [RetrievalRecord](../../backend/benchmarks/rag/runner/schemas.py) 增加 `evaluation_fingerprint: str | None = None`，允许解析旧 JSONL。按生效参数和完整可回答题集计算一次 [stable_hash](../../backend/app/utils/cache_keys.py)，每条新成绩携带同一值，无需额外的运行清单。使用有效查询和计分证据，按题目 ID 排序。选择不同子集时仍能续跑，即使这次全选了新题，也不会把不同参数下的结果追加到同一目录。

```python
# RecallRunner.run 内，先用原逻辑选出 target_cases
records = load_checkpoints(self.results_path, resume=self.config.resume)
# 完整可回答题集决定兼容性，case_ids 仅控制执行和汇总范围
fingerprint = stable_hash({
    "parameters": self.runtime.parameters,
    "cases": [
        [case.id, case.expected_standalone_query or case.question,
         [e.model_dump(mode="json") for e in case.gold_evidence]]
        for case in sorted(self.cases, key=lambda c: c.id)
        if case.question_type != QuestionType.UNANSWERABLE
    ],
})
if self.config.resume:
    await self.runtime.reuse_corpus(bundle_dir=self.config.bundle_dir, documents=self.documents)
    # 核对本目录全部检查点
    for record in records:
        if (record.mode != self.config.mode or record.index_uid != self.runtime.index_uid
                or record.evaluation_fingerprint != fingerprint):
            raise ValueError("Incompatible checkpoint. Start a new run without --resume")
elif target_cases:
    await self.runtime.prepare_corpus(bundle_dir=self.config.bundle_dir, documents=self.documents)
completed = {r.case_id: r for r in records if r.case_id in target_cases}
pending_cases = [case for key, case in target_cases.items() if key not in completed]
# 写入新记录时传 evaluation_fingerprint=fingerprint
```

- 沿用 `load_checkpoints`，每次最多读一遍。显式续跑却未读到任何有效记录时拒绝继续。先通过所有校验再开始检索、追加记录或覆盖汇总。旧记录缺指纹时拒绝续跑，普通 `recall` 可复用原索引并另存结果。续跑全部命中时仍校验，保持不建库、不重新查询。
- 目录、选题范围、限速、重试和预算不参与指纹。任何可回答题的实际查询或标注证据变动，都须新开实验。缩小选题时只汇总所选题目，保留完整检查点，恢复原选题范围时可复用。

### 验收与交接

先从仓库根目录核对 `git status -sb --untracked-files=all`、`git log -5 --oneline`。规划基线为 `06968ccb`。在 [现有运行器测试](../../backend/benchmarks/tests/test_rag_recall_runner.py) 的 FakeRuntime 补充固定参数，将缺 API Key 的既有用例改用新 TOML 格式，确保仍触发原密钥检查。保留原有断言，尤其是恢复原选题后汇总仍一致。按本地约定，本轮未授权新增测试用例或文件，以下专项检查仅临时演练。

1. 参照[现有入口测试](../../backend/tests/integration/test_rag_entrypoints.py)及 [OfflineWorkspace](../../backend/tests/helpers.py)，用临时目录和模拟构造器在进程内调用真实 CLI 的 `smoke` 分支。核对两次都重新建库并完成，未加载正式 TOML、未创建扩展模型，临时目录退出后清除。另模拟建库失败，确认失败退出。不得直接启动会拉取真实模型的命令做验收。
2. 在隔离目录和模拟组件上跑正式入口。用最小 TOML 连跑两次，同一索引 UID、不同结果目录，首轮成绩保持不变。模拟中途达到预算，通过 stderr 提供的 ID 续跑，只补待答题。更换题目子集、恢复全量、仅调预算均可续跑。检查汇总的有效参数和运行 ID，切分重叠量显式 0 时按块长的 15% 向下取整。
3. 固定索引，分别改召回参数、有效查询或证据，验证部分、全部和零题重叠时都拒绝混用。另核对旧 TOML、旧检查点、错误运行 ID、互斥参数和危险重建路径。失败时原结果不变。只在测试专属临时根目录模拟重建，核对重建目标和新结果目录、旧成绩仍在、旧 UID 不可续跑。不得将真实工作区作为删除演练目标。

在 `backend/` 只格式化实际修改的 Python 文件，再运行下列检查。

```powershell
uv run --no-sync ruff check app tests
uv run --no-sync ruff check benchmarks/rag/__main__.py benchmarks/rag/runner/config.py benchmarks/rag/runner/recall.py benchmarks/rag/runner/schemas.py benchmarks/rag/runner/tadaask.py benchmarks/tests/test_rag_recall_runner.py
uv run --no-sync pytest -q -m "not live" benchmarks/tests tests/integration/test_rag_entrypoints.py
uv run --no-sync python -m benchmarks.rag validate
uv run --no-sync python -m benchmarks.rag smoke --help
uv run --no-sync python -m benchmarks.rag recall --help
```

回根目录检查 `git diff --check HEAD`、`git status -sb --untracked-files=all`。在 [PROGRESS.md](PROGRESS.md) 记录实际改动、定向回归、临时演练及未验证项。未经授权不调用真实模型、运行 Live、操作既有数据、提交或推送。

## 保留的后续事项

- **模型预算按运行实例计数。** [控制器](../../backend/benchmarks/rag/runner/control.py) 每次创建从零开始，符合示例配置的当前执行范围。续跑会追加日志，不从历史日志恢复预算。汇总中的调用数对应本次实例，即使召回指标包含历史检查点。跨运行累计限额留待另评。

- 进程强杀可能留下 PROCESSING、PAUSE_REQUESTED。快照哈希无法区分同一内容的不同执行者。租约、崩溃接管、多进程调度、整源跨存储恢复另行设计。
- `DocumentContent` 的 `uselist=False` 没有对应唯一约束。继续对重复正文报错并回滚，增加唯一约束前先查重并决定冲突处理方式。
- 暂留 `SearchHit` 的引用元数据。若改为 Chat 按 Top K 补查，先评估权限、版本一致性和成本。调试信息对外开放前需独立响应模型、权限与脱敏设计。
