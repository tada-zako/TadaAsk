# TadaAsk 后端架构升级进度

**Benchmark 单轮优化已在本地分支 `codex/benchmark-run-workflow` 完成。** 从 PR #25 合入后的 `main@06968ccb` 创建分支，先以 `bb4ba0b2` 单独提交 PLAN 和 PROGRESS。未推送。

## 下一会话从这里开始

先读 [AGENTS.md](../../AGENTS.md) 和本地约定。[Benchmark 单轮优化](PLAN.md#benchmark-单轮优化) 已实施，使用方式见 [README](../../backend/benchmarks/rag/README.md)。正式运行前请从本地 TOML 的 `[benchmark]` 移除 `run_dir`、`resume`、`rebuild_workspace`。P5 索引可继续使用，旧检查点缺实验指纹，保留旧成绩并用 `recall` 新开实验即可。后续事项见 [PLAN](PLAN.md#保留的后续事项)，尚未选择下一项。

## Benchmark 单轮优化交付

### 代码与使用方式

- `0ec1e8ea` 新增 [smoke 命令](../../backend/benchmarks/rag/__main__.py)。校验内置数据包后在独立临时目录执行 Fast，和正式评测共用数据加载、适配器及运行器。退出时清理目录，终端报告不含临时路径和运行 ID。异常或未完成时退出码非零。
- `234e1f82` [配置加载](../../backend/benchmarks/rag/runner/config.py) 接收命令行意图。普通运行校验并复用已有索引，按模式和 UTC 微秒时间独占创建新结果目录，运行前向标准错误输出 ID 和路径。[运行器](../../backend/benchmarks/rag/runner/recall.py) 在打开工作区前核对清单、文件和选题。显式重建限项目专用工作区，入口预检并在删除前再次核对路径和工作区标记。
- 同一提交中，[适配器](../../backend/benchmarks/rag/runner/tadaask.py) 复用实际检索选项，按白名单提供建库、检索、重排及扩展参数。汇总写入参数和运行 ID。每条新成绩绑定完整可回答题集、有效查询、证据和参数的指纹。续跑只复用正式索引，检查全部记录的模式、索引 UID 和实验指纹后才允许补题或更新汇总。保留 P5 清单格式和评分口径。
- `cfdf9d02` 更新 README 及 [示例 TOML](../../backend/benchmarks/rag/recall.example.toml)。未改本地 TOML、应用、数据库结构、Web 或前端。仅调整已有运行器测试的替身与旧配置输入，未新增持久测试。

### 验证结果

- 按 [验收命令](PLAN.md#验收与交接) 在 backend 格式化 6 个改动的 Python 文件，应用与测试、指定评测文件的 Ruff 检查均通过。`uv run --no-sync pytest -q -m "not live" benchmarks/tests tests/integration/test_rag_entrypoints.py` 通过 11 项。静态 validate、smoke 和 recall 的帮助输出及 Git 差异检查通过。
- 临时演练在进程内调用真实 CLI，使用隔离 SQLite、FTS、文件存储和模拟模型、内存向量库。两次 Smoke 分别建库 8 篇、完成 9 题、跳过 1 题、扩展调用 0 次。未读正式 TOML，未创建扩展模型，退出后目录均清除。建集合报错时异常传出，模拟 partial 时返回非零。
- 最小 Fast 配置连跑两次，共用索引 UID，结果 ID 不同，首轮文件保持原样。模拟目录名冲突未覆盖成绩。核对标准错误的 ID 和路径、JSON 与落盘汇总，Fast、Adaptive、Full 的扩展参数符合预期，未写入连接地址或凭据。块长 128 且重叠显式为 0 时记录 19，关闭重排时记录为空。
- Full 两题预算 1 时仅完成一题，调整预算后按 ID 续跑仅补一题。缩小选题、改选新题、恢复全量及全部命中均通过。部分、全部、零题重叠三种情况下分别修改召回参数、有效查询、证据，九种组合均拒绝且未新增检索、嵌入或改写原结果。旧检查点、缺清单、重建后的旧 UID 均被拒绝。
- 旧配置、错误 ID、互斥选项、无效或仅不可回答的重建选题、工作区根目录、非空无标记目录、结果或数据包重叠、外部重建和 Windows Junction 跳转均被拒绝。临时标记可识别。外部目录可普通建库及复用。仅在临时根目录执行重建，核对删除目标、新结果目录和历史成绩。Junction 演练因沙箱不允许创建链接，获准后在独立临时目录完成。
- 未运行 Live、全量测试、真实模型、公开数据下载或既有工作区评测。模拟向量库仅验证同进程复用，未验证 Chroma 跨进程持久化、模型质量或性能。服务地址、同名模型权重和代码变化不参与续跑校验。

## P5 迁移与验收

### 分阶段交付

- **P5.1 · `e047702f`** [Web](../../backend/app/main.py) 借用已打开的工作区，复用 [Runtime](../../backend/app/rag/runtime.py) 的分词器、索引器和检索器。全仓核对后清除五组无消费者的状态键、依赖和夹具返回键。模拟组件移至 [helpers](../../backend/tests/helpers.py)。新增[正式生命周期测试](../../backend/tests/integration/test_rag_entrypoints.py)，核对单次构造、缓存路径、实例共享、删除回调和抓取绑定。退出顺序为 Job、向量库、数据库，各一次。Web 组 26 项通过。
- **P5.2 · `35b4d297`** [评测适配器](../../backend/benchmarks/rag/runner/tadaask.py) 通过 Runtime 打开独立工作区，保留业务索引服务、模型控制器和原建库流程。新增两项入口测试，核对真实迁移、原件和正文、条目状态、SQL 与向量 ID、Fast 检索和同实例复用。模拟嵌入失败后条目为 FAILED，无片段、向量或成功清单，不能检索。评测与存储组 18 项通过。
- **P5.3 · `a8cc0d1b`** [原件保存](../../backend/app/services/source_file.py) 由 Web 上传和评测共享。评测先独占创建临时清单，建集合并保存原件，再一次性提交来源和条目。只有逐篇完成计数通过后才原子发布。评测与存储组 18 项、Web 组 28 项通过。
- **P5.4 · `37daad51`** 清单指纹绑定有序文档 ID、后缀、字节摘要及生效的建库配置。复用先核对输入和 SQLite 来源。新建复用原件摘要。[运行器](../../backend/benchmarks/rag/runner/recall.py) 用来源 UID 绑定检查点，全部命中也只读验库。同步更新记录模型、测试替身、入口断言、README 与示例配置。未改本地配置。

### 临时演练

- Web 正式启动后用真实管理员与访客范围解析和 Fast 检索。项目管理员合并公私来源并去重追加项目外来源，全局管理员只取显式来源，访客只取项目内公开来源。均排除未完成条目。管理员无来源返回普通聊天，无效 UID 和访客启用检索但无来源均返回 400。逐项比对引用顺序、条目、片段、摘录和上下文标号。阻塞向量写入后，新会话可见 DELETING，删除仍等待且原件存在。放行后删除完成，索引完成数为零，条目未重新发布。暂停恢复由既有测试覆盖。
- 对隔离 SQLite 记录连接借还和会话退出。建集合和保存时借出数为零。正常提交可见一个来源和一个条目并启动索引。flush 后抛错、延迟外键冲突导致提交失败、保存报错均传播异常，新会话未见业务行，未启动索引。各路径会话均退出、连接归还。阻塞建集合后取消，线程退出才传出取消并关闭资源。仅有临时标记、旧版孤立原件及失败后再次准备均未增加集合或原件写入。旧版仅剩孤立集合时仍无法自动识别。
- 更换同名内容、文档顺序、ID 集合、切分窗口、嵌入模型名均拒绝复用。缺文件报出文档 ID 和原错误。旧清单、损坏 JSON、来源数字 ID 不符、空库只有清单、续跑无清单均被拒绝。失败后不能沿用上次范围。块长 128 时显式 0 与 19 等效，切换模式可复用。
- 部分与全部命中时更改语料、旧版检查点、相同输入另建索引后沿用旧 UID 均停止，没有新增嵌入、查询、检查点或覆盖汇总。重建与非空续跑冲突在删除前被拒绝。Full 预算 1 首次完成两题中的一题并返回 partial，重开只答剩余一题，再次续跑无检索。每次新控制器从零计数。

### 离线对照与最终检查

按 `06968ccb` 版 PLAN 的离线对照步骤，在旧版、P5.2、P5.3、P5.4 分别新建工作区。内置 Smoke 8 篇共 22 个片段，10 题跳过 1 道不可回答题。按逻辑片段键比较，正文、切分位置、分词、元数据、向量和条目映射均通过。每版各模式 9 题的实际分支、候选数、命中顺序、正文、RRF 与重排分数、模型尝试和逐题指标均无差异。下表为均值，保留四位小数。

| 模式 | 模型尝试 | Document Recall @1 / @3 / @5 | Evidence Recall @1 / @3 / @5 |
| --- | ---: | --- | --- |
| Fast | 0 | 0.6111 / 0.8889 / 0.8889 | 0.2778 / 0.3889 / 0.4444 |
| Adaptive | 6 | 0.6111 / 0.8889 / 0.8889 | 0.3889 / 0.3889 / 0.4444 |
| Full | 9 | 0.6111 / 0.8889 / 0.8889 | 0.3889 / 0.3889 / 0.4444 |

- 同进程跨上下文复用没有重复嵌入文档。固定查询两路均有候选，重复查询的片段 ID 一致，Full 缓存命中没有新增调用。关闭重排时 `TadaAsk` 保持 Adaptive，无全文交集时转 Full。
- 临时证据目录为沙箱临时目录下的 `tadaask-p5-cb600d31-4592-45b8-9a49-64ddbfb3e257`，未提交。包含 `openapi.json`、`compare.py`、`web.py`、`tx_final.py`、`reuse.py` 和各版结果。P5.3、P5.4 在此目录首次执行时 Windows 拒绝清单改名，留下临时标记。经授权在新目录重跑，成功结果在 `old`、`p52`、`p53retry`、`p54retry`。未绕开原子发布。
- 按 `06968ccb` 版 PLAN 的 P5 验证命令执行。最终非 Live 两组分别 28、18 项通过，扣除重复的 3 项共 43 项。Smoke validate、改动文件 Ruff 格式化、应用与测试及指定评测文件 Ruff 检查通过。P5.1 和最终版在新进程排序后的 OpenAPI 均与旧版相同。两种导入顺序和 P4 独立读写通过，未加载 Web、服务层和评测。会话工厂组合写法、入口重复装配扫描均无匹配，Git 差异检查通过。
- 未运行全量、Live 或前端测试，未调用真实模型或操作已有数据目录。内存向量库不能证明 Chroma 跨进程持久化、真实召回质量或性能。指纹不检查向量库内部完整性和同名模型权重变化。题目、标准答案、检索参数或查询扩展模型改变时仍须换结果目录。

## P5 规划核对（历史基线 56f488b2）

- PR #24 已合入 [Runtime](../../backend/app/rag/runtime.py) 与查询取消修复。[Web](../../backend/app/main.py) 和 [评测](../../backend/benchmarks/rag/runner/tadaask.py) 仍重复组装读写组件。P5 计划让 Web 借用已有资源，由 Runtime 统一创建分词器供切分和 Chat 计数共用，让评测使用自行打开的上下文。五组底层组件在 [deps.py](../../backend/app/api/deps.py) 有定义，仓库内未发现路由消费者。
- 用户授权在两种评测方案间自行判断。本计划保留 [业务索引服务](../../backend/app/services/indexing/source_item_indexing.py)，复用解析、发布条件和完成计数。原件保存函数放在独立业务模块 `app/services/source_file.py`，评测移除对 `UploadFile` 的直接使用，建集合、保存原件移到写事务外。先验收装配迁移，再调整事务，便于定位差异。
- [评测适配器](../../backend/benchmarks/rag/runner/tadaask.py)当前看到清单就直接复用，无清单才经来源服务查重。[运行器](../../backend/benchmarks/rag/runner/recall.py)全部命中检查点时跳过语料准备。P5.3 先用清单临时文件标记建库中，P5.4 对照建库输入指纹并用来源 UID 绑定检查点。旧清单需重建，旧成绩保留在原目录，新运行换结果目录。模型预算仍按控制器实例计数。
- [Web 夹具](../../backend/tests/conftest.py)绕过正式启动，[评测运行器测试](../../backend/benchmarks/tests/test_rag_recall_runner.py)使用替身。新增测试覆盖 Web 正式启动和退出、评测建库检索和复用、失败不发布清单。新旧结果按 `06968ccb` 版 PLAN 的离线对照步骤单独验收。
- 本轮只核对源码、测试内容和合并记录，整理计划与进度。未运行应用、迁移、测试、模型或 API 生成。以下均为历史交付证据。

## 查询取消的独立修复

以 `9c0ac2c8` 为基线。修复前用两个阻塞的向量查询和一个排队来源复现当时的查询取消问题。主动取消和并行全文检索报错两项测试均失败，线程未放行时工作区上下文已退出。

- `bd94fa01` 在 [HybridSearch](../../backend/app/rag/search/hybrid.py) 中为每个来源复用 `wait_for_storage`，由 `TaskGroup` 取消排队任务并等待在途查询。按来源顺序汇总结果，保留并发上限和单集合失败降级。Runtime 仅更新使用说明。仓库 AGENTS.md 同步记录已有的会话事务规范和本次验证的线程取消约束。
- [两项集成用例](../../backend/tests/integration/test_rag_runtime.py)逐个放行查询，确认两个查询结束时资源均未关闭，第三个来源未启动。随后向量库、数据库依次各关闭一次，调用方收到带原消息的取消或同一个全文异常。[检索单测](../../backend/tests/unit/test_search.py)验证中间集合失败时其他来源仍按输入顺序返回。
- 在 backend 执行 `uv run --no-sync pytest -q -m "not live" tests/unit/test_search.py tests/integration/test_rag_runtime.py tests/integration/test_chat_pipeline.py tests/integration/test_source_pipeline.py`，16 项通过。改动的 5 个 Python 文件已格式化，`ruff check app tests` 和 Git 差异检查通过，会话工厂组合写法扫描无匹配。
- 临时 ASGI 演练通过管理员聊天 SSE 触发 Fast 检索。阻塞模拟向量查询后分别取消 HTTP 请求任务、设置生成取消事件。两条路径均等待放行，前者传出取消，后者返回 cancelled 事件，均未启动模型流且已注销生成任务。首次使用默认自适应模式时模拟模型缺少查询扩展响应，主动停止路径改用 Fast 验收。临时演练未纳入测试集。
- 等待时间取决于底层查询，若存储持续阻塞，取消也会延迟。未验证真实网络断开、持久化 Chroma、真实模型或性能，未运行全量或 Live 测试。

## P4 独立运行与验收

以 `f8ddaf83` 为源码基线，先在 `5fa75952` 提交两份规划文档。原有 `AGENTS.md` 工作区改动未纳入提交。

- `1331a811` 新增 [RAGRuntime](../../backend/app/rag/runtime.py)。`open` 通过现有资源入口打开可写工作区，`from_resources` 借用已初始化的资源。两者共用装配逻辑，索引和检索共享向量库、嵌入实例及全文分词配置。调用方准备集合与已提交的独占目标，完整消费索引进度后按条件发布。
- `5ed2b9ab` 新增[三项离线集成测试](../../backend/tests/integration/test_rag_runtime.py)。临时 SQLite 真实迁移，使用 FTS5、Jieba 和真实切分器。核对四个工厂的构造参数与切分参数 64、8、16。短 Markdown 样本未识别代码语言，跳过 AST 解析，仅核对了 AST 策略配置。
- 独立读写得到一个片段，SQL 与目标集合的向量 ID 一致。同范围 Fast 检索在 PROCESSING 时无命中，按原 UID、版本和状态发布后命中 1 条，正文与章节一致，`raw_fts` 和 `raw_vector` 各 1。空范围无命中、执行模式为空，未增加查询嵌入。
- 自行打开时，正常退出和重排装配失败均先关闭向量库再关闭数据库，各一次，装配失败原异常传出。借用成功和失败均未重新创建数据库或向量库、迁移、初始化 FTS 或提前关闭。失败后原集合仍在，新会话可查询，外层退出才按相同顺序各关闭一次。
- 按 `56f488b2` 版 PLAN 中的 P4 验证命令执行。两个新增文件的 Ruff 格式化和 `ruff check app tests` 通过。非 Live 测试中 Runtime 3 项通过，索引、检索、数据库和来源流水线 14 项通过。两个全新进程分别先导入资源模块和 Runtime，均通过。后者完整执行读写，未加载 `app.main`、`app.api`、`app.services` 或 `benchmarks.rag`。会话工厂组合写法扫描无匹配，Git 差异检查通过。
- 未修改 Web、评测、检索核心、测试夹具或 API，未生成前端类型。未验证查询取消、持久化 Chroma、真实模型质量或性能，未运行全量、Live 或前端测试。

## P4 规划核对（历史基线 f8ddaf83）

| 阶段 | 在 `f8ddaf83` 核对到的行为 |
| --- | --- |
| P1、P2、P3 | [资源入口](../../backend/app/resources.py)已统一数据库、文件与向量存储的生命周期。[混合检索](../../backend/app/rag/search/hybrid.py)和[文档索引](../../backend/app/rag/indexing/indexer.py)均可单独调用，Web 与评测已经复用同一实现。 |
| P3.5 | [业务索引服务](../../backend/app/services/indexing/source_item_indexing.py)分别调用生命周期、正文准备和索引器。调用方在正常消费完进度后才尝试发布，[详情读取](../../backend/app/rag/storage/sqlite_search.py)复核完成状态。会话工厂组合写法扫描无匹配。评测[建库](../../backend/benchmarks/rag/runner/tadaask.py)仍在事务内调用创建来源和上传，涉及外部存储，留到 P5 评估。 |
| P3.6 A、B | PR #22 合入 `d960de72`。[任务管理器](../../backend/app/services/jobs/rag_job_manager.py)按同源任务裁决抓取互斥、分配未完成条目，队列溢出只关闭该订阅。索引服务实例共享 5 个名额。[控制台](../../frontend/src/console/composables/sources/useSourceItemsRuntime.ts)按任务订阅，断流回查并共用定时器。 |
| P3.6 C 及收尾 | PR #23 合入 `f8ddaf83`，含最终复审 `bfa8b15b`。[网页清理](../../backend/app/services/sources/web_crawl.py)按完整 URL 配置选取候选，和手动请求共用[删除服务](../../backend/app/services/sources/deletion.py)。提交删除状态后等待本条目停写，再读清单并清理。[管理员鉴权](../../backend/app/api/admin/endpoints/auth.py)使用短会话，[控制台 Store](../../frontend/src/console/stores/source.ts)逐条记录删除结果。 |
| P4、P5 | 尚无 `RAGRuntime`。[Web](../../backend/app/main.py)、[评测适配器](../../backend/benchmarks/rag/runner/tadaask.py)和[测试夹具](../../backend/tests/conftest.py)仍各自组装组件。现有集成测试不经过新入口，且夹具在导入时加载 `app.main`，需另用独立进程证明无需 Web。 |

规划时仅核对合并记录、源码和现有测试内容，更新两份交接文档。未改代码或测试，未执行应用、测试、迁移、模型调用或 API 生成。下文通过记录均为历史证据，不能作为 P4 验收结果。

**P3.6 历史记录的适用范围。** 最终行为见 [P3.6 最终复审](#p36-最终复审)。前后端同步升级。回退前停止新删除，用新版按原 UID 处理遗留条目，确认 `SELECT COUNT(*) FROM source_items WHERE status = 'DELETING'` 为零。整源竞争和跨域显式续接仍按 `f8ddaf83` 版 PLAN 独立评估。

## P3.6 最终复审

- 以 `528b97b1` 为基线，管理员令牌校验统一使用短会话，DELETE 并回 Source 路由。以下历史记录中独立路由和自动清理的状态限制已取消。
- URL_LIST 按完整配置中的规范化 URL 判断去留，过滤、截断或零发现均不改变保留范围。自动清理与手动删除共用所有状态下的删除流程，移除 `stale` 参数及其额外校验。提交 DELETING 后等待同一实例中该条目停写，再读取清单。正在删除时跳过，遗留 DELETING 可重试。
- 在 backend 运行 `uv run --no-sync ruff format`（仅改动的 7 个 Python 文件）和 `uv run --no-sync ruff check app tests`，均通过。`uv run --no-sync pytest -q -m "not live" tests/unit/test_source_services.py tests/unit/test_ingestion.py tests/unit/test_rag_jobs.py tests/integration/test_api.py tests/integration/test_chat_pipeline.py tests/integration/test_source_pipeline.py tests/integration/test_database.py` 共 15 项通过。URL 截断、零发现及各状态自动清理仅核对代码路径，未新增专项测试。

## P3.6 收尾交付

- 收尾一（`99e1abbd`）以 `0d520b46` 为代码基线，`a1a5d33c` 先提交用户修正的两处会话上下文和收尾文档。提取共享 wait_for_storage，简化删除错误处理，单独挂载 DELETE 并用短会话鉴权。禁用请求级 get_db 的隔离 HTTP 实验得到 200，未认证 401，跨来源和再次删除均 404。重复取消仍等线程退出并传播取消。
- 按 `f8ddaf83` 版 PLAN 的验证与交付 跑第三组加 test_rag_jobs.py，22 passed。test_ingestion.py 和 benchmarks/tests 共 10 passed，benchmarks.rag validate 校验 10 条。Ruff 通过。排序 OpenAPI 与基线仅 DELETE 409 描述不同，端口 8000 运行 pnpm update-api 的生成差异相同。
- 收尾二（`b602b551`）。手动提交 DELETING 后仅等待本条 worker，重新读清单后清理。自动候选仅允许空闲项，不调用等待回调。再次执行上述 22+10 项、数据包校验和 Ruff，均通过。OpenAPI 与收尾一相同。
- 临时 SQLite 开启外键、FTS，使用 HTTP、模拟存储与事件控制。分别阻塞解析、末批嵌入和向量写入，删除时另一条目正常完成，等待中连接借出为 0，重复删除 409，放行后每批完成 1、跳过 1。原行、正文、片段、向量、文件清除，FTS 完整性通过。多批时只写首批，数字 ID 复用后新条目可索引。覆盖暂停请求、完成先提交、遗留处理中无 worker、等名额时先删行及等待取消后重试。自动清理跳过处理中条目，成功和跳过均未等待。
- 实际延迟外键错误下，首次提交失败关闭 1 个会话，未等待或清理。最终回滚保留 deleting，含查证共关闭 4 个会话，提交后模拟回执丢失则查证成功，连接全部归还。注入部分向量写入、向量删除和文件失败，HTTP 500 含错误编号。线程清理中取消仍拒绝重入，原 UID 重试清掉全部 4 个映射。
- 另用已发布条目核对，标记 deleting 后旧向量仍在时混合检索命中从 1 变 0，后来的索引只跳过一次。临时替换运行标记后，旧 worker 只置位自己的 Event，保留新标记。
- 收尾三（`048b5ee7`）。控制台可直接删除处理中或暂停请求中的条目。确认后逐行禁用操作并隐藏进度，批量逐个执行，成功后移除并作废在途查询。失败按来源保留条目名、原因和可用编号，支持刷新、关闭和明确失败后的原 UID 重试。409、网络异常或超时只提示刷新，同一页面保留操作限制，不自动重试。完整重载后若只见持久化 deleting，显示“删除未完成”并可手动重试。
- 按 PLAN 运行前端四个指定文件，12 passed，`pnpm typecheck` 通过。内存加载 Vue、Pinia、Store 和 Runtime 模拟请求，覆盖 GET 先缺行、旧列表晚于 200、混合批次、409、404、响应丢失且回查失败、切页继续执行、回页重试。迟到暂停回执和旧 SSE 未恢复已删除行，另一行保持 80%，断流未覆盖真实错误编号。
- 在根目录扫描 `backend/app`、`backend/benchmarks`、`backend/tests`，未发现 `.begin() as session`。执行 `git diff --check` 通过。只调整既有测试，时序与故障注入为临时实验。未做浏览器端到端、真实网络超时、全量、Live、持久化 Chroma 或性能测试。同步 DELETE 会等待当前不可中断操作，仍限单应用实例、单事件循环。

## P3.6 收尾核对

以下为收尾前核对记录，旧状态与限制仅用于对照。

| 项目 | 当前源码和交付边界 |
| --- | --- |
| A、B 保留 | [管理器](../../backend/app/services/jobs/rag_job_manager.py)按 Job 缓存最近 500 条，每个 SSE 订阅有独立的 100 条队列。溢出时只移除该订阅并 `shutdown()`，读完已入队事件后退出。[控制台](../../frontend/src/console/composables/sources/useSourceItemsRuntime.ts)静默回查。维持现状，避免挤掉其他条目的终态和错误信息。 |
| C 首版限制 | [删除服务](../../backend/app/services/sources/deletion.py)的 `_claim` 排除 PROCESSING、PAUSE_REQUESTED，且在首次事务读取向量 ID。[行权限](../../frontend/src/console/services/sources/source-mappers.ts)同步拒绝删除。[`_write_batch`](../../backend/app/rag/indexing/indexer.py) 通过检查点后仍可能写 SQL 和向量，不能只放开状态。 |
| C 原计划 | 手动先提交 DELETING，等本条目停写后读取最新映射并清理。自动清理仍跳过活跃条目。确认后原行显示“删除中”，收到 200 才移除。失败保留原行，明确显示条目名、原因及可用的错误编号，提供回查和重试。 |

**已确认的删除体验。** 以[收尾交付](#p36-收尾交付)中的第三步为准。前端仅用每条 DELETE 的在途信息控制“删除中”。后端等待停写与清理时共用 DELETING，无需新增 DELETE_REQUESTED。未完成的删除可按原 UID 重试。规划阶段只核对源码和更新规划文档，未修改业务代码、运行测试或生成 API。下文的通过记录对应首版提交。

## 会话与事务复核

- P3.5 的 `6865b142` 已在 API 和索引存储处理同一问题。C 的 `65dfd4f6` 在 `_claim` 和 `_finish` 又使用了 `self.session_factory.begin()`。本次已核对 [SQLAlchemy 2.0.49 的退出顺序](https://github.com/sqlalchemy/sqlalchemy/blob/rel_2_0_49/lib/sqlalchemy/ext/asyncio/session.py#L1784-L1804) 和用户的本地改动。
- 写会话采用 `async with self.session_factory() as session, session.begin():`。事务退出报错时仍须执行外层会话退出。后续交付按 [PLAN 会话规范](PLAN.md#异步会话与事务规范)扫描和验证。历史提交失败实验见 [P3.5 评审收尾结果](#p35-评审收尾结果)。

## P3.6 A 与 B

分支 `codex/fix-rag-jobs` 从 `main@ff08291c` 创建，先提交规划文档 `ddd849a8`。命令组见 `f8ddaf83` 版 PLAN 的验证与交付。

- A（`eb79e745`）抓取独占，索引和恢复独立受理。按未结束 UID 固定跳过范围，普通索引可重建，服务实例共享 5 个名额。202 不预写状态，按任务跟踪进度并合并刷新。后端第一、二组共 19 passed。排序 OpenAPI 相比基线仅三个启动 POST 变化，使用本地 8000 端口运行 pnpm update-api。
- A 隔离 SQLite、HTTP 与模拟向量库实验中，第一项仍 processing，混合批次已完成第二项并写入向量，completed=1、skipped=1。全部重复仅开始、跳过、结束，状态为空。第一项未结束即可重建第二项。跨来源占满五个名额时第六项仅发开始事件并保持 pending，释放后六项全部 completed。
- B（`ebf97f17`）队列关闭后排空，控制台断流立即校正，仍活跃时共用 5 秒定时查询。后端第一组 5 passed，OpenAPI 与 A 完全相同。隔离异步实验中，满载正常结束和溢出均读完 2–101 并退出，快端收到 102，慢端退出时任务仍运行，从 101 回放得到 102，取消后快端退出。
- 内存加载 Runtime，模拟流尾和异常，两个 UID 共用一个 5000 ms 定时器，连续两轮保留 0.8 且无提示、无重连，完成后清除进度和定时器。刷新中受理后迅速结束的任务在下一轮移除。
- A、B 各执行 Ruff 格式化和检查、四个前端文件 12 passed、pnpm typecheck，均通过。未穷举所有排队、暂停、失败、历史回放和切页时序，未做浏览器实测或性能压测。

### 补充验证

- 模拟抓取与 HTTP 请求核对两种 409 detail。两个同源任务中一个取消后仍拒绝抓取，最后一个结束后返回 202。领取前和领取后重复提交均跳过。延迟第二个 runner 到前一个失败、暂停、成功后执行，三次均只跳过一次。暂停恢复 202，其他状态恢复 400。重建复用正文，模拟混合检索命中由 1 变 0，成功发布后恢复 1。
- 回放期间溢出仍连续排空。首次调度前取消后状态为 cancelled，失败时订阅者收到 sync_failed 并退出。模拟查询失败后定时器停止，手动刷新恢复，百分比保留且原流没有重连。

## P3.6 C 删除与领取

`codex/fix-source-item-deletion` 从 `ebf97f17` 创建，实施提交 `65dfd4f6`。手动删除和过期网页共用 [删除服务](../../backend/app/services/sources/deletion.py)。先提交 DELETING，再在事务外清理向量和文件，最后按来源、条目 ID、UID 与状态删除。首版控制台只在读到 deleting 时显示“删除中”。失败后回查，可重试原 DELETE。

- 隔离 SQLite 开启外键和 FTS。首版领取先提交时手动 DELETE 返回 409，收尾后已允许删除。删除先提交时索引跳过，同 UID 删除、重命名、下载均为 409，另一 UID 可同时删除。暂停回执为 deleting。模拟 304、相同正文和变化正文均跳过，元数据与哈希不变。
- 注入首次回滚后保留 completed 和映射。文件、向量、最后事务回滚或清理中取消后保留 deleting 和映射。存储 ValueError 经 HTTP 返回 500。等待外部操作退出期间重入返回 409。重试成功，文件已不存在时 fileDeleted=false，再次请求为 404。最后提交成功后模拟回执丢失，新会话查证后返回成功。
- 使用隔离条目模拟 URL_LIST 清理，向量异常得到带 error_id 的 item_failed，cleanup_failed=1、pruned=0。下次自动跳过，手动可重试。暂停条目自动跳过、手动可删，同批其他三项清理成功。候选 ID 和 key 不匹配时拒绝删除。
- 临时 SQLite 执行 Alembic 至 `9c334119d1f9`，状态列 VARCHAR(15)，无需改表。数据库写入 DELETING，旧枚举读取抛 LookupError，新版重试后遗留计数为零。
- 执行 PLAN 第三组后端测试 19 passed，最终加上 test_rag_jobs.py 共 22 passed。仅格式化变更的 Python 文件，`uv run --no-sync ruff check app tests` 通过。排序 OpenAPI 相比 B 仅条目状态、删除、重命名和下载变化。对本地 8000 端口执行 `pnpm update-api`，四个前端文件 12 passed，`pnpm typecheck` 和 `git diff --check` 通过。
- 仅更新既有测试，额外时序与故障验证为临时实验。未做真实浏览器端到端、全量、Live、真实模型、外部抓取、持久化 Chroma 或性能验证。未穷举多向量部分失败、查证会话自身失败和进程强杀。适用范围为单实例、单事件循环。

以下为实施前的规划与历史记录。

## P3.6 规划核对（实施前）

规划阶段仅更新 PLAN 和 PROGRESS。以下源码描述及决策以 main@ff08291c 为准。

### 规划时源码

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
| P3.6 独立修复 | PR #22、#23 已合并。[待办与复现证据](#待办与复现证据)保留修复前记录，最终行为见 [P3.6 最终复审](#p36-最终复审)。 |
| P4 与查询取消 | PR #24 合入 `56f488b2`。[Runtime 契约](PLAN.md#已交付的-runtime-契约)已完成[独立验收](#p4-独立运行与验收)，[查询取消修复](#查询取消的独立修复)已通过离线验收。 |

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
| P3.6 A · Bug 1 | 管理器内存复现中索引 A 时提交 B 或抓取均拿到 A，只有 A 执行。旧测试明确要求跨类型复用，前端还会按请求预写 processing。 | A 验收时让 1 保持处理中，证明 2 能先写库完成。覆盖重复请求不重跑、主动重建、共享额度、409 文案及刷新期间新任务瞬间结束。 |
| P3.6 B · Bug 4 | 慢端消费首条后积压到 102，读取至 101 时 Job 已结束、订阅集合为空，下一次读取仍等待。从 101 重订可回放 102。 | B 验收时核对慢端退出、快端连续。80% 时断流保持 80%，无断流提示。验证逐行终态、共享查询、健康流及页面退出清理。 |
| P3.6 C · 删除竞争 | 源码审查发现检查与清理之间可被领取。过期网页还有另一条按 ID 删除路径。这是实施前的发现，首版验证见 [C 交付记录](#p36-c-删除与领取)。 | 删除与领取先裁决操作权，再清理外部数据。验证已选定的 `DELETING` 状态、原 UID 重试及升级回退。 |

管理器实验未覆盖真实 HTTP 竞争与浏览器断流。未做全量回归、真实模型召回、外部抓取、持久化 Chroma 故障恢复或进程强杀。Smoke 仅检查数据包。[后续事项](PLAN.md#保留的后续事项)保留租约、正文唯一性与检索边界问题。

## 收尾前的历史交接复核

在 `1dd30669` 和原有 304 注释改动上，按当时计划的定向命令复核该基线。

- 后端两组非 Live 测试分别通过 19 项、5 项。两组均含 `test_api.py`，数量有重叠。`test_rag_jobs.py` 仍断言不同类型复用，当前通过不能证明 Bug 1 已修复。
- 前端 `pnpm test:run` 启动时获取 npm 注册表信息失败。用已安装的 `node node_modules/vitest/vitest.mjs run` 加同一组文件直接执行，4 个文件共 12 项通过。`source-store.test.ts` 仍断言按请求预写 processing。
- 本次未改业务代码，未重新生成 OpenAPI、执行全量回归或演练尚未实施的修复。已检查两份文档中的文件链接、章节锚点、测试路径和历史提交引用。

## 历史资料与更新方式

PLAN.md 记录设计与理由，PROGRESS.md 记录交付与证据。每项完成后更新分支、基线、实际行为、验证命令与结果、未覆盖项和下一步。设计变化同步记录原因。需要查原始细节时在仓库根目录执行以下命令。

```powershell
git show 06968ccb:docs/development/PLAN.md
git show 56f488b2:docs/development/PLAN.md
git show f8ddaf83:docs/development/PLAN.md
git show 4725dd04:docs/development/PLAN.md
git show 4725dd04:docs/development/PROGRESS.md
git show 1dd30669:docs/development/PLAN.md
git show 1dd30669:docs/development/PROGRESS.md
```
