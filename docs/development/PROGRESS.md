# TadaAsk 后端架构升级进度

**P3.5 已纳入计划，设计完成，尚未实施。** 当前恢复位置为 [第 6 节第 1 步](PLAN.md#6-实施顺序)，先固定本阶段基线。P4 暂未开始。

## 下一会话从这里开始

1. 读取 [AGENTS.md](../../AGENTS.md)、适用的本地规则和 [P3.5 详细设计](PLAN.md#p35-文档处理与业务事务)。核对 `git status -sb --untracked-files=all`、`git log -5 --oneline --decorate`，保留文档及无关改动。
2. 设计时 `HEAD` 为 `codex/refactor-rag-indexing@4725dd04`，本地 `main` 和本地记录的 `origin/main` 均为 `d28beb24`，尚不含 P3。收到实施指令后，若 P3 已合并则从包含 P3 的主线开始，否则从当前 P3 分支继续。建议新建 `git switch -c codex/refactor-ingest-lifecycle`，已有实施分支则直接接续。核对当前代码含 [DocumentIndexer](../../backend/app/rag/indexing/indexer.py) 和 P3 的业务条件更新，且能读到这版计划。
3. 按[验证命令](PLAN.md#7-验收与验证)在 `backend/` 先采集 `.pytest_cache/p35-openapi.json`，记录实际提交和回归结果。已有同名快照先核对来源，避免覆盖旧基线。首批实施[批量暂停](PLAN.md#批量暂停)和[前端 Store 校正](PLAN.md#前端-store-校正)，同步验证前后端，再统一内容读写、切换状态与编排，最后清理旧接口。
4. 每次交接记下实际分支、提交、已完成步骤、改动文件、回归与未覆盖项。若要新增测试，先说明场景并取得确认。保持 P3 的索引和跨存储恢复规则，P4 单独设计。

## P3.5 已确认的事实

- [暂停请求](../../backend/app/services/indexing/source_item_indexing.py) 仍依据预读的 ORM 对象推断状态。已用两个临时 SQLite 会话复现，暂停方先读到 `PROCESSING`，完成方提交成功，暂停方返回 `PAUSE_REQUESTED`，数据库实际为 `COMPLETED`。P3 的条件更新保护了数据库终态，回执仍需修正。
- [本地上传](../../backend/app/services/sources/file_upload.py) 保留原文件，首次索引才写正文。[网页](../../backend/app/services/sources/web_crawl.py) 已在页面事务中保存同格式正文。两者继续使用不同的生成时机，复用同一编码规则。数据库当前没有对 `document_contents.source_item_id` 的唯一约束，本阶段不迁移历史数据。
- 设计基线已执行第 7 节第一组后端定向非 Live 测试，12 项通过。当时在内存中生成的 OpenAPI 与本地 `.pytest_cache/p3-openapi.json` 一致。尚未采集 P3.5 专用快照或执行完整基线命令。这些结果不覆盖新增的暂停语义和 Store 校正。

## P3.5 新增决策与待办

- **批量暂停采用 Best Effort**。保留来源校验、上限和去重。缺失及跨来源 UID 省略，其余条目按实际状态返回。有效来源无匹配返回 `200 []`，来源不存在仍为 404。数据库异常仍回滚整批。索引与恢复沿用严格校验。
- **前端只改 [Store 的 pauseItems](../../frontend/src/console/stores/source.ts#L199)**。取消整批预写暂停中状态，按 UID 回填，缺项时刷新一次。核对请求失败、刷新失败和 SSE 先到的处理。保留 OpenAPI 数据结构和现有页面，不增加批量暂停按钮。以上两项均待实施。
- **[删除与领取竞争](PLAN.md#高优先级后续修复)** 列为 P3.5 之后的高优先级独立修复。删除向量前必须解决与领取的互斥，并设计部分清理失败后的恢复。本阶段不改删除流程。

## 已完成阶段与后续方向

| 阶段 | 状态与证据 |
| --- | --- |
| P1 配置与资源实例化 | PR #19 合入 `2e1f5dff`。[AppResources](../../backend/app/resources.py) 管理工作区资源，Web、评测和测试各自装配。 |
| P2 抽离混合检索 | PR #20 合入 `d28beb24`。[HybridSearch](../../backend/app/rag/search/hybrid.py) 供 Chat 与 Benchmark 复用。20 项定向测试通过，四条检索路径、过滤和 OpenAPI 已对照。 |
| P3 抽离索引构建 | 已实施并经人工评审，尚未在本地合入主线。核心 `4d12e158`、业务与评测接入 `55969b1e`、清理 `a468dd67`、记录 `4725dd04`。32 项定向非 Live 测试、Smoke 10 条、Ruff 和 OpenAPI 对照通过。 |
| P3.5 文档处理与业务事务 | 设计就绪，含批量暂停与前端 Store 校正。下一步见[交接步骤](#下一会话从这里开始)。 |
| P4 / P5 | 待设计。先组装 RAGRuntime，再统一 Web 与 Benchmark 接入。 |

**P3 保留的验证结论**。隔离环境中已对照 50、51、2、1 段连续重建、空文档清理、终态竞争、批间暂停、向量部分写入失败后重试、取消等待与评测清单。未验证真实模型召回、持久化 Chroma 崩溃恢复或进程强杀。强制退出可能留下 `PROCESSING` 或 `PAUSE_REQUESTED`，本阶段不自动接管。

旧版方案与详细验证证据可在仓库根目录按需读取。

```powershell
git show 4725dd04:docs/development/PLAN.md
git show 4725dd04:docs/development/PROGRESS.md
```
