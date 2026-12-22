# TadaAsk 后端架构升级进度

**P3.5 主体已实施并经过人工评审，两项收尾待做。P3.6 已规划，尚未实施。P4、P5 未开始。** 本次交接只更新文档，历史交付与本次基线复核分开记录。

## 下一会话从这里开始

读 [AGENTS.md](../../AGENTS.md)、适用的本地规则、[目标与边界](PLAN.md#目标与范围) 和 [P3.5 评审收尾](PLAN.md#p35-评审收尾)。在仓库根目录先核对分支、未提交改动和历史，避免用缺少 P3 的主线覆盖当前实现。

```powershell
git status -sb --untracked-files=all
git log -8 --oneline --decorate
git diff HEAD -- backend/app/services/sources/web_crawl.py
git diff --stat 69eff463 1d6f98b4 -- backend frontend
```

1. 规划基线为 `codex/refactor-ingest-lifecycle@1dd30669`，从 `codex/refactor-rag-indexing@4725dd04` 创建。当时本地 `main` 与本地记录的 `origin/main` 均在 `d28beb24`。这是本地快照，合并情况以后续 Git 核查为准。交接前 `web_crawl.py` 已有 304 注释改动，保留用户工作区和未提交文档。
2. 沿用包含 P3.5 的工作分支，在 `backend/` 按[验证与交付](PLAN.md#验证与交付)记录 OpenAPI 与定向测试基线。先修改 `get_db` 及 `SQLiteIndexStore` 两个写方法，验证提交异常清理，再处理编解码、网页策略和异常归属。完成后独立记录回归结果。
3. 从包含上述收尾的基线开展 [P3.6](PLAN.md#p36-缺陷修复)。建议 A、B 用 `codex/fix-rag-jobs` 分步验证，C 用 `codex/fix-source-item-deletion` 单独评审。先解决 A、B。C 要在清理前取得删除权，公开枚举变更仍待确认。P4 设计另开会话，不在修复中改装配入口。

## 重构目标与当前位置

目标是在独立进程针对指定工作区完成索引与检索，Web、Benchmark 及未来工具复用同一套核心实现。保留模块化单体，基础设施显式注入，业务权限、会话和任务在上层。决策理由见 [PLAN.md](PLAN.md#关键决策及理由)。

| 阶段 | 代码与证据 |
| --- | --- |
| P1 配置与资源 | PR #19 合入 `2e1f5dff`。[open_resources](../../backend/app/resources.py) 管理数据库、文件与向量存储。入口选择配置，退出时按逆序释放已登记的资源。 |
| P2 混合检索 | PR #20 合入 `d28beb24`。[HybridSearch](../../backend/app/rag/search/hybrid.py) 供 Chat 与评测复用。20 项定向非 Live 测试通过，四条执行路径的顺序、分数和扩展次数一致，已对照空范围、越界过滤、调试隔离、模型预算与 OpenAPI。 |
| P3 索引构建 | 已实施并经人工评审。`4d12e158` 抽出 [DocumentIndexer](../../backend/app/rag/indexing/indexer.py)，`55969b1e` 接入 Service 与评测，`a468dd67` 清理旧路径，`4725dd04` 记录结果。32 项定向非 Live 测试、Smoke 10 条、Ruff 和 OpenAPI 对照通过。 |
| P3.5 业务事务 | [主体交付与基线](#p35-主体交付与基线)已记录，评审后的 Bug 2、3 仍待实施。 |
| P3.6 独立修复 | [待办与复现证据](#待办与复现证据)涵盖请求冲突、SSE 退出及删除竞争。 |
| P4 / P5 | [Web](../../backend/app/main.py) 与 [TadaAskRuntime._build](../../backend/benchmarks/rag/runner/tadaask.py) 仍重复装配，评测建库仍用 Service。先确定 `app/rag/` 内 `RAGRuntime` 的最小接口与资源所有权，再迁入两个调用方，对照 Web 契约和评测语义。 |

## P3.5 主体交付与基线

| 提交 | 交付与解决的问题 |
| --- | --- |
| `69eff463` | 实施前记录计划，并以此提交生成本地 `backend/.pytest_cache/p35-openapi.json`。历史快照不保证存在于新工作区。 |
| `89de6b21` | 暂停改为更新后同事务回读，消除旧 ORM 状态推断窗口。Store 按 UID 校正回执，对缺项补查。 |
| `25754b31` | 抽出 `IngestClaim`、`DocumentContentService`，本地按需解析并条件写入，网页复用正文编码。 |
| `634d703a` | 领取、检查点与终态改为短事务，网页按原哈希和状态更新。同步切换 Web、Benchmark 与测试装配。注入提交错误后发现会话遗漏退出，业务层已改成独立的会话和事务上下文。 |
| `1d6f98b4` | 清除旧预加载、批量暂停和无条件更新 CRUD，保留网页与删除所需操作。 |

据 `1dd30669` 的交付记录，32 项后端定向非 Live 测试、4 项前端 Store 测试和 10 条 Smoke 数据包校验通过。`pnpm typecheck`、Ruff 和 `git diff --check` 通过。OpenAPI 与 `69eff463` 一致。以下为当时隔离环境中的人工对照，不代表自动化覆盖。

- 暂停与完成分别先提交时，回执及终态与数据库一致。跨来源、全缺、重复 UID、回读回滚、局部刷新失败以及晚到回执未覆盖终态均已核对。
- 阻塞读取、解析、末批嵌入时业务会话数为 0。已落库正文可跨暂停复用，读取后尚未解析则需重读。网页 304 仅更新元数据，重复正文或写入异常未覆盖旧内容。
- 51 段末批暂停停在 0.9，恢复完成才到 1.0。52 段模拟向量部分写入时 SQL 52 行、向量 51 条、检索详情 0 条，重试后两侧 52 个 ID 一致。
- 两个临时工作区分别执行 `prepare_corpus` 并复用清单，嵌入调用数未增加。另一个工作区模拟嵌入失败，未生成成功清单。

## 待办与复现证据

| 顺序 | 已观察到的问题 | 下一次验收重点 |
| --- | --- | --- |
| P3.5 · Bug 2 | `634d703a` 的注入实验中业务会话未关闭数从 1 降到 0。评审另用 SQLite 延迟外键触发提交异常，SQLAlchemy 2.0.49 下组合写法调用 `close` 0 次，分层写法 1 次，两者均观察到连接归还。尚无连接池泄漏证据。 | [三处剩余入口](PLAN.md#p35-评审收尾)逐条验证成功、事务体异常、提交失败与释放。 |
| P3.5 · Bug 3 | `web_crawl.py` 反向引用 `indexing.content` 和 `indexing.lifecycle`。异常分散在模型与生命周期文件，无已证实的循环导入。 | 网页不再导入索引内部模块，编码兼容，领取冲突仍跳过，暂停和 404 语义保持。 |
| P3.6 A · Bug 1 | 管理器内存复现中索引 A 时提交 B 或抓取均拿到 A，只有 A 执行。旧测试明确要求跨类型复用，前端还会按请求预写 processing。 | [同源任务冲突](PLAN.md#a-同源任务冲突)只复用等价请求，其余合格请求返回 409。检查端到端响应和前端状态。 |
| P3.6 B · Bug 4 | 慢端消费首条后积压到 102，读取至 101 时 Job 已结束、订阅集合为空，下一次读取仍等待。从 101 重订可回放 102。 | [慢订阅者](PLAN.md#b-慢订阅者退出与恢复)在限定时间内退出，不丢队首、不阻塞快端，前端能恢复或校正。 |
| P3.6 C · 删除竞争 | 源码审查发现检查与清理之间可被领取。过期网页还有另一条按 ID 删除路径。尚未用双会话验证修复。 | [删除与领取](PLAN.md#c-删除与领取竞争)先裁决操作权，再清理外部数据。`DELETING` 是提案，需核对兼容性。 |

管理器实验未覆盖真实 HTTP 竞争与浏览器断流。未做全量回归、真实模型召回、外部抓取、持久化 Chroma 故障恢复或进程强杀。Smoke 仅检查数据包。[后续事项](PLAN.md#保留的后续事项)保留租约、正文唯一性与检索边界问题。

## 本次交接复核

在 `1dd30669` 和原有 304 注释改动上，按[计划中的定向命令](PLAN.md#验证与交付)复核当前基线。

- 后端两组非 Live 测试分别通过 19 项、5 项。两组均含 `test_api.py`，数量有重叠。`test_rag_jobs.py` 仍断言不同类型复用，当前通过不能证明 Bug 1 已修复。
- 前端 `pnpm test:run` 启动时获取 npm 注册表信息失败。用已安装的 `node node_modules/vitest/vitest.mjs run` 加同一组文件直接执行，4 个文件共 12 项通过。`source-store.test.ts` 仍断言按请求预写 processing。
- 本次未改业务代码，未重新生成 OpenAPI、执行全量回归或演练尚未实施的修复。已检查两份文档中的文件链接、章节锚点、测试路径和历史提交引用。

## 历史资料与更新方式

PLAN.md 记录设计与理由，PROGRESS.md 记录交付与证据。每项完成后更新分支、基线、实际行为、验证命令与结果、未覆盖项和下一步。设计变化同步记录原因。需要查原始细节时在仓库根目录执行以下命令。

```powershell
git show 4725dd04:docs/development/PLAN.md
git show 4725dd04:docs/development/PROGRESS.md
git show 1dd30669:docs/development/PLAN.md
git show 1dd30669:docs/development/PROGRESS.md
```
