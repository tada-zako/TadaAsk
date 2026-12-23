# TadaAsk 后端架构升级进度

**核对基线为 `main@ff08291c`。P3.6 A、B 已实施，下一步在独立分支评审 C。**

## P3.6 A 与 B

分支 `codex/fix-rag-jobs` 从 `main@ff08291c` 创建，先提交规划文档 `ddd849a8`。命令组见 [PLAN 验证与交付](PLAN.md#验证与交付)。

- A（`eb79e745`）抓取独占，索引和恢复独立受理。按未结束 UID 固定跳过范围，普通索引可重建，服务实例共享 5 个名额。202 不预写状态，按任务跟踪进度并合并刷新。后端第一、二组共 19 passed。排序 OpenAPI 相比基线仅三个启动 POST 变化，使用本地 8000 端口运行 pnpm update-api。
- A 隔离 SQLite、HTTP 与模拟向量库实验中，第一项仍 processing，混合批次已完成第二项并写入向量，completed=1、skipped=1。全部重复仅开始、跳过、结束，状态为空。第一项未结束即可重建第二项。跨来源占满五个名额时第六项仅发开始事件并保持 pending，释放后六项全部 completed。
- B 队列关闭后排空，控制台断流立即校正，仍活跃时共用 5 秒定时查询。后端第一组 5 passed，OpenAPI 与 A 完全相同。隔离异步实验中，满载正常结束和溢出均读完 2–101 并退出，快端收到 102，慢端退出时任务仍运行，从 101 回放得到 102，取消后快端退出。
- 内存加载 Runtime，模拟流尾和异常，两个 UID 共用一个 5000 ms 定时器，连续两轮保留 0.8 且无提示、无重连，完成后清除进度和定时器。刷新中受理后迅速结束的任务在下一轮移除。
- A、B 各执行 Ruff 格式化和检查、四个前端文件 12 passed、pnpm typecheck，均通过。未穷举所有排队、暂停、失败、历史回放和切页时序，未做浏览器实测或性能压测。

以下为实施前的规划与历史记录。

## P3.6 规划核对

本轮仅更新 PLAN 和 PROGRESS。以下决策已确认，尚未写入实现。没有修改代码或测试，也没有执行 P3.6 行为验收或性能测试。

### 当前源码

- [三个入口](../../backend/app/api/admin/endpoints/source.py)共用来源分组，[管理器](../../backend/app/services/jobs/rag_job_manager.py)仍返回同组旧 Job。[领取](../../backend/app/services/indexing/lifecycle.py)已按条目做条件更新，普通索引尚不允许 COMPLETED。[并发上限](../../backend/app/services/indexing/source_item_indexing.py)仍是每次 `_run_ingest` 各 5 条。
- [Store](../../frontend/src/console/stores/source.ts) 与 [Runtime](../../frontend/src/console/composables/sources/useSourceItemsRuntime.ts)已有任务数组和按 UID 订阅的能力，仍会预写处理状态。跳过事件会触发进度清理，[表格](../../frontend/src/console/components/sources/SourceItemsTablePanel.vue)在没有百分比时可能显示 0%。
- 管理器队列满时仍只移除订阅者。[手动删除](../../backend/app/services/sources/source_item.py)和[过期网页清理](../../backend/app/services/sources/web_crawl.py)仍调用 `delete_source_item_by_id`，[条目枚举](../../backend/app/core/constants.py)尚无 `DELETING`。

### 已确认的 A、B 方案

| 项目 | 交给实施会话的决策 |
| --- | --- |
| A1 启动和提示 | 同源抓取独占，索引和恢复各自新建 Job。启动冲突按 `source_ingest_active` / `source_crawl_active` 返回 409，页面结合操作展示对应文案。 |
| A2 重复提交 | 只在领取时查状态会使排队的重复请求意外重试。改在受理时按各 Job 的 `unfinished_item_uids` 固定跳过范围。全部重复仍新建 Job、返回 202 并报告跳过。条目结束后可单独再次提交。 |
| A3 已完成条目 | 普通索引允许领取 COMPLETED，复用正文和现有重建流程。重建期间暂不可检索，失败后可主动重试。恢复仍限 PAUSED。 |
| A4 共享额度 | 同一索引服务实例内各来源共享 5 个条目名额，实例不跨事件循环复用。暂不按来源轮转，5 为初始值。 |
| A5 多任务刷新 | 202 不预写状态。刷新期间又有 202 则忽略过期结果并再查一轮。新 Job 即使已从活跃列表消失也直接移除，以工作区核对条目结果。 |
| B 静默校正 | SSE 中断不向用户提示。保留最后已知进度，无数值时只显示处理状态。立即回查，仍活跃的断流任务共用 5 秒定时查询。按条目实际结果清理进度，保留其他流及真实业务错误。 |

## P3.5 评审收尾结果

| 提交 | 修改 |
| --- | --- |
| `63e828b6` | 在 `1dd30669` 基础上先提交计划与进度文档。保存本地基线 `backend/.pytest_cache/openapi-63e828b6.json`，19 项定向非 Live 测试和 Ruff 通过。 |
| `6865b142` | [get_db](../../backend/app/api/deps.py) 和 [SQLiteIndexStore](../../backend/app/rag/storage/sqlite_index.py) 的删除、插入操作分开管理会话与事务，保留原提交范围。 |
| `7295c2c2` | 提取[共享编解码](../../backend/app/services/document_codec.py)，网页状态集合移回 [Web Crawl](../../backend/app/services/sources/web_crawl.py)，保留用户修改的 304 注释。[业务异常](../../backend/app/core/exceptions.py) 统一收纳 `IngestClaimConflictError` 与 `IngestSourceMissing`。 |

### 自动检查

两个代码阶段均执行当时 P3.5 计划中的定向测试和索引补充检查。每阶段 19 项后端定向测试、10 项解析与 Benchmark 测试通过，Smoke 数据包 10 条通过。仅格式化本次改动的 Python 文件，`ruff check app tests`、OpenAPI 逐字对照与 `git diff --check` 通过。旧组合写法及旧异常、网页对索引内部模块的两项扫描均无匹配。未新增测试用例。

### 隔离环境人工核对

- 使用临时 SQLite 并确认外键开启。三处入口分别执行正常提交、事务体抛错、延迟外键触发提交失败，共 9 组。每组观察到会话关闭 1 次、连接借出和归还各 1 次。新会话只看到成功写入的变化，失败路径分别向上传播 RuntimeError 和 IntegrityError。另经 DocumentIndexer 触发片段提交失败，仅产生切分与准备进度，向量添加调用为 0。没有证据表明旧写法必然泄漏连接。
- 空正文、带章节锚点及页边界的正文经 JSON 往返一致。模拟网页新增、刷新与 304，核对 304 更新抓取元数据并保留完成状态和正文。PROCESSING、PAUSE_REQUESTED、PAUSED 均跳过正文更新。正文写入异常后回读原哈希、状态和内容不变。
- 模拟哈希变化、状态被改为 COMPLETED、完成更新未命中后重读 PROCESSING，均返回 ITEM_SKIPPED，未调用 fail。请求暂停正常得到 ITEM_PAUSED。领取后条目消失得到带 error_id 的 ITEM_FAILED，状态为空。ASGI 路由中来源原本不存在或校验后被删除均返回 404。

P3.5 评审收尾未涉及前端或 API 结构变更，未运行前端、全量或 Live 测试。未访问外部网页、真实模型或持久化 Chroma。以下 P3.6 复现证据仍为历史记录，当时没有实施或验收这些修复。

## 重构目标与当前位置

目标是在独立进程针对指定工作区完成索引与检索，Web、Benchmark 及未来工具复用同一套核心实现。保留模块化单体，基础设施显式注入，业务权限、会话和任务在上层。决策理由见 [PLAN.md](PLAN.md#关键决策及理由)。

| 阶段 | 代码与证据 |
| --- | --- |
| P1 配置与资源 | PR #19 合入 `2e1f5dff`。[open_resources](../../backend/app/resources.py) 管理数据库、文件与向量存储。入口选择配置，退出时按逆序释放已登记的资源。 |
| P2 混合检索 | PR #20 合入 `d28beb24`。[HybridSearch](../../backend/app/rag/search/hybrid.py) 供 Chat 与评测复用。20 项定向非 Live 测试通过，四条执行路径的顺序、分数和扩展次数一致，已对照空范围、越界过滤、调试隔离、模型预算与 OpenAPI。 |
| P3 索引构建 | 经人工评审，随 PR #21 合入 `ff08291c`。`4d12e158` 抽出 [DocumentIndexer](../../backend/app/rag/indexing/indexer.py)，`55969b1e` 接入 Service 与评测，`a468dd67` 清理旧路径，`4725dd04` 记录结果。32 项定向非 Live 测试、Smoke 10 条、Ruff 和 OpenAPI 对照通过。 |
| P3.5 业务事务 | PR #21 合入 `ff08291c`，包含[主体交付](#p35-主体交付与基线)和[评审收尾](#p35-评审收尾结果)两项修复。 |
| P3.6 独立修复 | [待办与复现证据](#待办与复现证据)涵盖请求冲突、SSE 退出及删除竞争，均待实施。 |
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
| P3.6 A · Bug 1 | 管理器内存复现中索引 A 时提交 B 或抓取均拿到 A，只有 A 执行。旧测试明确要求跨类型复用，前端还会按请求预写 processing。 | [A 验收](PLAN.md#a-验收)让 1 保持处理中，证明 2 能先写库完成。覆盖重复请求不重跑、主动重建、共享额度、409 文案及刷新期间新任务瞬间结束。 |
| P3.6 B · Bug 4 | 慢端消费首条后积压到 102，读取至 101 时 Job 已结束、订阅集合为空，下一次读取仍等待。从 101 重订可回放 102。 | [B 验收](PLAN.md#b-验收)核对慢端退出、快端连续。80% 时断流保持 80%，无断流提示。验证逐行终态、共享查询、健康流及页面退出清理。 |
| P3.6 C · 删除竞争 | 源码审查发现检查与清理之间可被领取。过期网页还有另一条按 ID 删除路径。尚未用双会话验证修复。 | [删除与领取](PLAN.md#c-删除与领取竞争)先裁决操作权，再清理外部数据。验证已选定的 `DELETING` 状态、原 UID 重试及升级回退。 |

管理器实验未覆盖真实 HTTP 竞争与浏览器断流。未做全量回归、真实模型召回、外部抓取、持久化 Chroma 故障恢复或进程强杀。Smoke 仅检查数据包。[后续事项](PLAN.md#保留的后续事项)保留租约、正文唯一性与检索边界问题。

## 收尾前的历史交接复核

在 `1dd30669` 和原有 304 注释改动上，按当时计划的定向命令复核该基线。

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
