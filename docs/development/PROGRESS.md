# TadaAsk 后端架构升级进度

**P3.5 已完成实施与离线验证，待人工评审。** P4 暂未开始。

## 下一会话从这里开始

1. 读取 [AGENTS.md](../../AGENTS.md)、适用的本地规则和 [P3.5 详细设计](PLAN.md#p35-文档处理与业务事务)。核对 `git status -sb --untracked-files=all` 和 `git log -6 --oneline --decorate`。
2. 当前分支 `codex/refactor-ingest-lifecycle` 从 P3 分支 `codex/refactor-rag-indexing@4725dd04` 创建。实施时本地 `main` 和本地记录的 `origin/main` 均为 `d28beb24`，尚不含 P3。本轮未合并或推送。用 `git diff 69eff463 1d6f98b4 -- backend frontend` 评审 P3.5 代码。
3. 评审重点为暂停回执与 SSE 的先后顺序、快照条件更新、内容提交与状态竞争。后续优先单独处理[删除与领取竞争](PLAN.md#高优先级后续修复)，P4 的资源装配另行设计。

## P3.5 提交与修改范围

| 提交 | 交付 |
| --- | --- |
| `69eff463` | 实现前单独提交 PLAN.md 与 PROGRESS.md，在此提交采集本地快照 `backend/.pytest_cache/p35-openapi.json`，原 P3 快照保留。 |
| `89de6b21` | [暂停端点](../../backend/app/api/admin/endpoints/source.py) 按原始请求数量检查上限并保序去重。[Lifecycle](../../backend/app/services/indexing/lifecycle.py) 与 [SourceCRUD](../../backend/app/crud/source.py) 在同一事务内更新并回读。[Store](../../frontend/src/console/stores/source.ts) 按 UID 校正回执和缺项。 |
| `25754b31` | 新增[领取快照](../../backend/app/services/indexing/models.py)和[内容服务](../../backend/app/services/indexing/content.py)。本地按需解析并条件插入，网页复用编码和页面事务。 |
| `634d703a` | 切换领取、检查点和终态事务。[编排器](../../backend/app/services/indexing/source_item_indexing.py) 仅持有业务组件和索引器。[网页刷新](../../backend/app/services/sources/web_crawl.py) 按原哈希及状态更新。同步修改包导出、Web、Benchmark、测试装配及已有领取用例。 |
| `1d6f98b4` | 删除无调用方的旧预加载、批量暂停和无条件更新方法，保留来源读取、删除和网页处理所需的 CRUD。 |

**事务实现调整**。注入提交异常时，当前 SQLAlchemy 的 `async_sessionmaker.begin()` 跳过会话退出，失败事件后仍记录到 1 个未关闭的业务会话。改用独立的会话与事务上下文，保留自动提交和回滚，复测未关闭数为 0。已同步修订[事务约定](PLAN.md#数据访问和事务)。

## P3.5 验证记录

### 已有测试与静态检查

- 按[第 7 节](PLAN.md#7-验收与验证)执行。修改前和收尾均通过 32 项后端定向非 Live 测试、10 条 Smoke 数据包校验和 Ruff。三个实施阶段各通过 12 项定向测试。仅适配已有测试及夹具，未新增用例。
- 前端 Store 的 4 项测试与 `pnpm typecheck` 通过。OpenAPI 与 P3.5 快照逐字一致。编排层残留依赖和旧接口扫描无匹配，`git diff --check` 通过。
- 集成测试覆盖上传及索引 Job、SSE 回放、服务层上传到 Fast 检索和删除的完整路径。

### 隔离环境人工核对

以下使用命令行、临时文件 SQLite、模拟组件或内存 Store，未访问生产工作区。

| 场景 | 观察 |
| --- | --- |
| 暂停竞争 | 完成先提交时回执为 COMPLETED。暂停先提交时回执为 PAUSE_REQUESTED，完成更新未命中，检查点确认 PAUSED。重复请求及混合状态返回实际值。 |
| 缺项与回滚 | 通过 ASGI 路由核对删除、跨来源及重复 UID。D、A、B、C 按首次顺序返回，另一会话确认四项已请求暂停，跨来源 X 未变。空请求和全缺均为 200 空列表，来源不存在 404，11 个重复 UID 仍为 400。注入回读错误后四项均回滚。 |
| 前端 | 现有 Vue 与 Pinia 配合模拟请求。单条和完整回执零刷新，部分和全缺各刷新一次，补回查到的条目、移除仍缺失的目标，保留无关条目。刷新失败保留成功回执并记录错误。暂停失败原样抛出，无预写。期间模拟 SSE 更新的完成及暂停状态未回退。 |
| 内容与会话 | 跟踪业务 AsyncSession 的创建和关闭。阻塞文件读取、解析、末批嵌入时活跃数均为 0，另一会话可提交暂停。读取后暂停无缓存，恢复时重新读取。解析中暂停保存正文，恢复不再读取或解析。空正文、章节锚点与页边界回读正确。重复记录报错，非本地缺正文不读文件。 |
| 网页 | 模拟页面新增、正文变化、同哈希完成及失败、三种忙碌状态和 304。304 仅更新抓取元数据，忙碌条目正文未变。注入正文写入错误及重复正文，条目哈希和完成状态均未被覆盖。 |
| 终态 | 完成冲突读到 COMPLETED 或 PAUSED 只计跳过，晚到暂停只计暂停。哈希变化和完成未命中后重读 PROCESSING 均停止。未领取、失败更新零行及失败提交抛错均带 error_id 和空状态。单篇取消仅观察到进度事件。 |
| 索引恢复 | 51 段分两批，末批暂停时进度停在 0.9，恢复后发布 1.0。另用 52 段模拟第二批向量部分写入，SQL 52 行、向量 51 条，P2 详情为 0。重试后两侧 52 个 ID 一致，详情 52 条。 |
| Benchmark | 两个临时工作区并发执行实际 `prepare_corpus`，各自建立两份 Markdown 映射和清单，复用时嵌入调用数均保持 2。第三个工作区模拟嵌入失败，抛错且未生成清单。 |

### 覆盖边界

未做全量回归、浏览器端真实网络与 SSE 竞态、外部抓取、真实模型或语料召回、持久化 Chroma 故障恢复和强杀实验。Smoke 仅校验数据包。保留六种状态及来源 Job 互斥，快照哈希不能识别相同内容的不同执行者。未引入崩溃接管或正文唯一约束，删除竞争仍待独立处理。

## 已完成阶段与后续方向

| 阶段 | 状态与证据 |
| --- | --- |
| P1 配置与资源实例化 | PR #19 合入 `2e1f5dff`。[AppResources](../../backend/app/resources.py) 管理工作区资源，Web、评测和测试各自装配。 |
| P2 抽离混合检索 | PR #20 合入 `d28beb24`。[HybridSearch](../../backend/app/rag/search/hybrid.py) 供 Chat 与 Benchmark 复用。20 项定向测试通过，四条检索路径、过滤和 OpenAPI 已对照。 |
| P3 抽离索引构建 | 已实施并经人工评审，尚未在本地合入主线。核心 `4d12e158`、业务与评测接入 `55969b1e`、清理 `a468dd67`、记录 `4725dd04`。32 项定向非 Live 测试、Smoke 10 条、Ruff 和 OpenAPI 对照通过。 |
| P3.5 文档处理与业务事务 | 已实施，待评审。详见[验证记录](#p35-验证记录)。 |
| P4 / P5 | 待设计。先组装 RAGRuntime，再统一 Web 与 Benchmark 接入。 |

**P3 保留的验证结论**。隔离环境中已对照 50、51、2、1 段连续重建、空文档清理、终态竞争、批间暂停、向量部分写入失败后重试、取消等待与评测清单。未验证真实模型召回、持久化 Chroma 崩溃恢复或进程强杀。强制退出可能留下 `PROCESSING` 或 `PAUSE_REQUESTED`，本阶段不自动接管。

旧版方案与详细验证证据可在仓库根目录按需读取。

```powershell
git show 4725dd04:docs/development/PLAN.md
git show 4725dd04:docs/development/PROGRESS.md
```
