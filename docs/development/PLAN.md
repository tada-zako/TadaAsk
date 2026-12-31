# TadaAsk 上线与分发 · L2 访问与费用控制

**执行目标**　让个人维护者能暂停访客问答，按日限制匿名访客的提问次数，并给这台 TadaAsk 的全部在线模型调用设一笔人民币日预算。访客继续使用正常的带引用问答，管理员可以核对费用。默认自托管安装维持原有问答和模型配置。取消接口的来源与归属校验对所有部署生效。

基线为 `main@c4df5633`。从 [PROGRESS.md](PROGRESS.md) 确认接手位置，再按本文件执行。L2.1 和 L2.4 的取消路径已在本地实现，其余设计按交接记录推进。数值用于隔离验证，尚未批准实际消费。

## 范围与实施顺序

| 单元 | 交付 | 主要改动 | 完成依据 |
| --- | --- | --- | --- |
| [L2.1](#l21) | 暂停、内存短期限流和持久日次数 | Settings、访客依赖、SQLite | 同 IP 跨会话和项目共享次数，重启不重置，暂停后仍可取消 |
| [L2.2](#l22) | 统一输入输出限制，处理 DeepSeek 审核终态 | 模型参数、上下文、引用快照、DeepSeek 适配器 | 实际发出的消息和限制一致，拒答不留残文 |
| [L2.3](#l23) | 实例级日预算、逐次预留与结算 | Provider 装配、调用边界、独立账本 | 访客、项目管理员和全局管理员共用额度，重试和异常不会漏记或重复退款 |
| [L2.4](#l24) | 访客提示、取消隔离和回归验收 | CORS、生成注册表、HTTP/SSE、Widget | 关闭、耗尽、拒答和取消各有可恢复的终态，普通部署兼容 |

- L1 在 `codex/l1-docs-site` 独立制作静态站，首页展示产品和使用效果，正文兼作使用部署指南与索引语料，完成即可发布。L2 不读写站点代码，不接入文档站，不要求 L1 合并。用已有本地组件和模拟服务验证。两线完成后再细化 L3 选型与部署准备、L4 真实接入与验证、L5 短片与分发。
- 只保留一套 Chat。`normal` 对应新限制未启用，`demo` 对应部署时组合限制，`paused` 对应关闭访客入口。这些是操作场景，无需新增模式枚举或复制编排。保留现有模型选择、Fast/Adaptive/Full、改写、重排、思考、标题和历史压缩。辅助调用照样计费。
- **应用不实现峰谷开关、日历或定时任务。** 首发可全天提供问答。需要限时再由部署层只拦截新访客流，保留 OPTIONS、取消和维护入口。记账日界线只用于额度重置。
- **不开发 Admin Console 用量展示、统计 API 或通用计费后台。** 本机保留最少的可核对记录与汇总日志，实账看供应商。管理员聊天仍受金额限制。普通管理操作、资料导入、本地嵌入与重排不扣这笔钱。独立进程运行的 benchmarks、其他实例与站外使用同一 Key 的费用不在此账本内。

## 入口与配置

在 [Settings](../../backend/app/core/config.py) 和 [示例环境文件](../../backend/.env.example) 中按单元逐步增加可选配置。[启动装配](../../backend/app/main.py) 创建策略、时钟与持久化服务，[依赖](../../backend/app/api/deps.py) 为每个请求组装不可变参数。对照现有 [Compose](../../compose.yaml) 的 `backend/.env` 加载路径，不向前端传递密钥、日预算或费率。未实现的限制不能提前出现在可启用的配置中。

| 拟议环境变量 | 省略时 | 本地演练值 | 作用 |
| --- | --- | --- | --- |
| `VISITOR_CHAT_ENABLED` | `true` | `false` 验证暂停 | 只控制新的访客问答 |
| `VISITOR_REQUESTS_PER_IP_PER_DAY` | 不限日次数 | `20` | 单实例、同 IP 每自然日获准提问数 |
| `VISITOR_MAX_INPUT_TOKENS` | 现有上下文策略 | `8192` | 每次访客模型调用最终输入的本地估算上限 |
| `VISITOR_MAX_OUTPUT_TOKENS` | 现有生成参数 | `1024` | 每次访客模型调用的输出上限 |
| `DEEPSEEK_VISITOR_SAFETY_LEVEL` | 不附加参数 | `high` | 仅官方 DeepSeek 访客请求，首版只接受显式 `high` |
| `LLM_DAILY_BUDGET_CNY` | 不记账、不限制 Provider | `5.00` | 本实例所有在线 LLM 调用共享的日预算 |

- 缺省与非法值分开处理。限次及 token 数为正整数，金额用十进制文本精确解析，要求有限、正值、至多两位小数且转换后能安全入库。空串、零、负数、未知等级及溢出在加载配置时报错。临时停访客使用显式开关。`VISITOR_RATE_LIMIT_ENABLED` 只控制原内存限流，不解除已配置的日次数或金额限制。
- 日次数和金额使用相同的服务端时钟，首版固定北京时间 UTC+08:00 零点换日，时间戳存 UTC。注入可控时钟，不能依赖浏览器、本机时区或后台清零任务。单调时钟继续用于短时间窗口。配置按现有启动方式加载，改环境变量须重载服务，不承诺热生效。
- 真实环境继续使用单 worker、SQLite 和独立持久卷。写库遵守 [AGENTS.md](../../AGENTS.md)，使用 `async with session_factory() as session, session.begin():`，只读用独立会话。不把等待客户端、模型、检索、分词或存储操作放进写事务。不得复用 Chat 的未提交事务做额度控制。

<a id="l21"></a>

## L2.1 暂停与每日访客次数

**现状。** [Widget 中间件](../../backend/app/api/visitor/widget_cors.py)通过 [ProjectCRUD](../../backend/app/crud/project.py) 按项目和 Widget UID 一次读取启用状态与部署来源。通过校验后将不可变的 `VisitorScope` 写入 `request.state`。[访客入口](../../backend/app/api/visitor/endpoints/chat.py) 要求有本次校验结果，再检查暂停、消息、模型和资料。[内存限流器](../../backend/app/core/rate_limit.py) 保留提问的分钟/小时窗口及活跃流租约，取消独立使用分钟窗口。库里的 `visitor_id` 不能当作已验证用户。

### 准入和暂停

1. 保留现有字符上限、内存防刷与并发租约。把日次数检查挂到 **stream 独有的开流前依赖**。该依赖须依赖全部前置校验和租约，避免在后续依赖仍可能拒绝时扣次数。显式组织依赖顺序，避免在 SSE 生成器内才返回 HTTP 错误，亦避免在依赖装配阶段发起模型请求。仅向已验证来源返回具体停用原因。
2. 全局暂停在有效 Widget 的正常 CORS 范围内返回 `503 visitor_paused`，不新建会话、不做检索、不调用模型。在途回答可完成或被取消。单个 Widget 的永久禁用继续用现有控制台开关。禁用会影响 CORS，不能用它模拟一个访客能读到的维护提示。紧急停新流可在外层代理立即处理。
3. Cancel 使用独立的短时防刷计数，不能更新或依赖提问窗口、日次数、金额或流租约。实际 POST 和预检都从内存核对开流时的身份范围，无数据库访问。见 [L2.4](#l24)。

### 匿名访客口径

首版用可信客户端 IP 近似一人。全站按 IP 计数，不按 Project、Widget、会话或 cookie 拆分。共享网络会共用额度，切换网络可能获得新额度。产品文案写“当前网络今日提问次数已用完”。身份认证、设备指纹及访客独立金额账户均不做。

沿用 `get_client_ip`，在可信边界把 IPv4、IPv6 和 IPv4 映射地址规范化。仅在受控反代链下信任 XFF。当前 Compose 打开此选项，外层须覆盖公网传入的头且内部端口不能直连，参见[代理样例](../../deploy/nginx/tadaask.conf.example)。启用日限额时拿不到可信 IP 就拒绝该请求，不能让任意字符串成为新额度。按日去重只保存必要的规范化地址，不在金额账本、响应或业务日志复写。过期计数在当天首次获准后独立清理，无流量或关闭日限额期间不主动清理，换日不依赖清理成功。

### 计数事务

[迁移 81def6a7c3bd](../../backend/alembic/versions/81def6a7c3bd_visitor_daily_requests.py) 在 `9c334119d1f9` 之后增加 `visitor_daily_requests(day, ip, accepted)`，主键 `(day, ip)`，计数非负。日限额关闭时跳过该表。[日计数服务](../../backend/app/services/visitor_quota.py) 管理会话和事务，决定计数日期、拒绝原因与清理时机。[VisitorQuotaCRUD](../../backend/app/crud/visitor_quota.py) 借用当前会话执行写锁、条件更新和删除，不自行提交或关闭会话。

```text
有效 stream 请求
    校验请求来源和部署归属，检查暂停、短期防刷、消息、模型和可用资料
    检查已知的金额耗尽状态（L2.3），取得并发租约
    若启用每日次数，开启独立短事务
        首条语句 BEGIN IMMEDIATE，等待取得写锁
        读取服务端时钟，按北京时间确定 day
        INSERT (day, ip, accepted=1)
        ON CONFLICT(day, ip) DO UPDATE SET accepted = accepted + 1
            WHERE accepted < limit
        RETURNING accepted
        没有返回行 → 回滚并给出到下一北京时间零点的 Retry-After
        提交成功后才放行，当天首次获准后另开短事务清理之前日期的计数
    进入现有 SSE 流程
    无论准入失败、取消、断流或成功，取得的租约只释放一次
```

- 计数口径为**获准进入 Chat 的一条提问**，含追问。预检、取消、无效来源、前置拒绝均不扣日次数。准入后即使没有生成、断开或因后续预算不足失败，也保留这一次，防止反复取消刷检索。一个问题产生多次模型请求仍只计一次。现有流内会话校验若失败也遵循此界线。
- 禁止无锁的先查后增。SQLite 锁超时、迁移缺失或提交结果不确定时拒绝放行，不回退内存、不自动再扣一次。重启或调低上限不清空当日记录。
- 验收用同 IP 的两个请求争最后一次，验证只有一条获准。另核对跨项目、跨会话、换 IP、午夜前后、重启、禁用日限额、暂停后取消与拒绝时没有新会话或上游调用。

<a id="l22"></a>

## L2.2 有效输入输出限制与 DeepSeek 审核

### 从现有设置得到本次实际参数

[项目高级设置](../../frontend/src/console/components/project/settings/VisitorAdvancedSettingsSection.vue) 已有最大输出，`ProjectSettings.visitor_max_output_tokens` 默认 1536。[生成配置](../../backend/app/providers/base.py)优先取项目值，[上下文预算](../../backend/app/services/utils/token_budget.py)却只看模型档案。自定义模型可填窗口，目录模型[只允许切换启用](../../backend/app/services/model_profiles.py)。不要新增 ModelProfile 列、前端配置表单或改写管理员保存的原值。

在 [访客依赖](../../backend/app/api/visitor/endpoints/chat.py) 使用已验证的请求范围和已加载的项目、模型配置组装本次请求策略。无需再次解析 Origin 或查 Widget。生成注册表只保存取消所需的归属快照，策略随请求进入[编排](../../backend/app/services/chat/chat_orchestrator.py)和本次使用的模型实例。新 token 限制均未配置时走原路径。访客主回答和辅助调用在进入各 Provider 的公共调用接口前应用同一个策略，分别校验 `chat`、`stream_chat` 和 `complete_structured`，避免只保护 DeepSeek 或漏掉内部新建的辅助参数。管理员保持现有生成参数，也要经过 L2.3 费用检查。

```text
window = 模型上下文窗口，缺失时用已有 LLM_DEFAULT_CONTEXT_WINDOW_TOKENS
requested = 主回答沿用项目 → 模型 → 已有全局输出默认值，辅助请求沿用各自的设置
output = min(requested, 已声明的模型输出上限, 已配置的部署输出上限)
input  = min(window - output, 已配置的部署输入上限)
缺失的可选限制不参与 min，显式非法值不能当作缺失。input 或 output 非正则禁止调用
主回答按 context_window_tokens=input+output、max_output_tokens=output 创建 TokenBudget
发送给模型的 max_tokens 与这里的 output 一致
```

- 假设项目要求 1536，模型允许 4096，部署限制为 1024，实际输出上限取 1024。若项目调到 512 则取 512。每个辅助调用重复使用同一套计算规则和自己的原始上限，不能把标题的 64 提高至 1024。只配置输出限制也要同步主回答的输入空间。
- 现有 [TokenCounter](../../backend/app/utils/token_counter.py) 由嵌入分词器构造。保留其上下文分配能力，最终用完整消息估算并校验，包含系统提示、当前问题、角色与包装、摘要、历史、RAG 标题和引用编号。`VISITOR_MESSAGE_MAX_CHARS` 仍独立生效。分词器可能对长串文本严重低估，不能把估算当成 DeepSeek 精确用量。预算保护另见 L2.3。

### 让引用、快照和实际输入一致

[检索服务](../../backend/app/services/search/retrieval.py) 目前先返回全部命中和拼好的正文，编排先存快照、发 `rag_ready`，[上下文构建器](../../backend/app/services/chat/context_builder.py) 随后才截断整段字符串。对启用限制的路径，必须把最终选材提前，否则访客可能看到模型根本没读到的引用。

1. 在第一次可能付费的标题调用前，先算系统提示和完整问题。必需部分已超限时尽早拒绝，不能靠删掉问题或系统约束放行。仍走正常检索，按命中顺序把标号、标题、正文与对应快照项作为整体选择，按有效预算分配空间。复用原有比例作为分配参考，最终以完整输入校验为准。
2. 移除最旧的历史轮次、缩短或移除摘要，必要时删低排名整块证据。至少保留一个可用引用块，已有命中却连一个完整块都装不下时提示缩短提问或新开会话。无检索和原本无命中的路径保留现有语义。不要重新拼接后又对 RAG 字符串做第二次盲截断。
3. 用同一份入选数据生成 `context` 和 `RAGSnapshot.items`。保留来源、顺序、摘录和一致的 `[[citation:N]]` 映射。最终校验后再发布 `rag_ready`，仍先于首条 `delta`。对高审核流延迟持久化快照，见下节。
4. 历史长时保留[自动压缩](../../backend/app/services/chat/compaction_service.py)。当前压缩把旧摘要与待压缩消息拼成一次额外调用。若没有可压缩的完整轮次，或该输入也放不下，本轮不写新摘要、不推进压缩位置，按剩余空间取最近完整历史。禁止因窗口变小而循环调用模型。标题、[查询改写](../../backend/app/rag/standalone_rewriter.py)和[查询扩展](../../backend/app/rag/query_expand.py)均在最终请求处校验。可选标题装不下则保留原临时标题，必需的辅助请求装不下则安全结束，不能偷偷改为无检索聊天。

### 审核结果决定回答能否保留

- 在 [DeepSeek Adapter](../../backend/app/providers/adapters/openai_compatible/deepseek.py) 合并 `extra_body.safety_check.level`，保留已有 `thinking`、结构化输出与 `include_usage`。只影响明确配置的官方 DeepSeek 访客调用，覆盖主答和辅助调用。高审核配置遇到不支持该策略的访客 Provider 时明确拒绝，不能静默忽略。普通部署不注入参数。
- 按 [DeepSeek 内容安全说明](https://api-docs.deepseek.com/zh-cn/guides/safety/) 和 [Chat Completions](https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/) 识别输入审核拒绝 `400 Content Exists Risk` 和 `finish_reason=content_filter`。不能把任意 400 都当作拒答。[现有流解析](../../backend/app/providers/adapters/openai_compatible/standard.py) 只取文本和 usage，须读完结尾块，先抓取用量和结束原因，再解析业务结果。即使没有文本也要检查。以下终态检查仅应用于开启高审核的请求。主回答 `stop` 可完成，`length` 明确为截断并提示，未知结束原因、上游中断或没有终态不能当正常完成。
- 保留实时增量显示。上游可能最后才拒答，已显示的文本无法保证从未被看到。高审核时先在内存保留待写快照，收到允许保留的终态后将正文与快照一起更新。拒答、未通过终态检查的断开和取消，禁止将部分答复写库或带入下轮上下文，前端清掉该条的正文、引用和快照，给出安全提示。`ChatMessageCRUD.update_assistant_message_by_id` 传 `None` 表示不修改，不能靠传空值清除已写快照。保留原始提问和空占位时，构建后续历史和摘要要排除没有有效答复的受保护轮次。
- 现有标题在生成任务注册及主流程 `try` 之前调用，且捕获所有普通异常。[编排](../../backend/app/services/chat/chat_orchestrator.py) 必须让策略拒绝进入统一的安全终态处理。所有调用一旦明确被审核拒绝，终止本轮，不再经其他调用重试同一输入。辅助调用同样先检查结束原因，再决定能否使用其结果，禁止写入已被拒绝的标题或摘要。普通标题失败仍降级。区分审核、预算、主动取消和断线，不能让通用异常分支把拒绝内容再写回。不要更改未启用审核时已有的合法部分答复保存行为。
- 验收检查默认配置兼容、项目值低于和高于部署上限、双语长输入、必须保留的内容超限、引用被裁剪、压缩无可选轮次、输入拒绝和已有增量后才拒答。启用高审核与 [L2.4](#l24) 的前端清理逻辑须配套交付。核对实际模型请求、SSE、数据库和下一轮上下文四处结果。

<a id="l23"></a>

## L2.3 全站人民币日预算

**保证范围。** 启用后，应用在发出每一次付费请求前，从同一个 SQLite 账本原子预留本次估算上限。已有占用加上新预留不能超过当天配置。估算误差、供应商改价、未知用量和站外请求仍可能造成账单差异。`5.00` 表示本地每天最多批准的估算金额，不能承诺供应商绝对只扣 5 元。首发应留余量，部署时再核对供应商可用的账户级限制。

### 接入点与计量单位

- [访客入口](../../backend/app/api/visitor/endpoints/chat.py)和[项目及全局管理聊天](../../backend/app/api/admin/endpoints/chat_stream.py)都通过 [completer_factory](../../backend/app/providers/factory.py) 构建模型。把调用方、请求 ID、额度服务及限制作为请求级依赖传入。工厂接收可选策略，应用内启用预算时两个入口都必须注入。离线评测与原有测试替身不引入数据库依赖。
- 首期只为[官方 Provider](../../backend/app/providers/official.py) 中 `name=deepseek`、非自定义、官方地址 `https://api.deepseek.com`、已有核实费率的精确模型 ID 放行。预算开启时在工厂分派前拒绝其他 Provider、自定义代理和未知模型，防止绕过。上线前核对实际模型目录 ID，不能模糊匹配或假定别名同价。未开预算时保留原有多供应商能力。
- 在 [OpenAI 兼容适配器](../../backend/app/providers/adapters/openai_compatible/base.py) 生成最终请求后、调用 SDK 前接入可选的计费接口。覆盖普通、结构化和流式三种路径。一个实际出站尝试分配一个唯一 `call_uid`。标题可能早于 `generation_uid`，同一 `request_id` 可以对应多笔费用。改写、扩展、压缩、主回答分别计费，本地缓存命中且未出站时不计费。供应商缓存命中仍按命中价计费。
- 有预算时关闭 [OpenAI Python SDK 自动重试](https://github.com/openai/openai-python/blob/v2.30.0/README.md#retries)（`max_retries=0`），不自动重放收费请求。若业务另发请求，逐次申请新预留。调用接口只负责接收最终参数、用量和结束状态，数据库操作留在独立服务。不要在 Chat 编排的末尾用一次主回答的统计补算。

### 费率、预留和结算

以 [DeepSeek 人民币价格表](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/) 为依据，以下为规划时的**高峰价**，单位为元/百万 token。实施和上线前分别复核，记录版本及生效日期。首版把小型费率表放在后端，预留和结算全天用同一版高价，不识别节假日、低峰或折扣。历史明细保留计价版本，不能按新费率回算。

| 请求模型 ID | 输入命中 | 输入未命中 | 输出 |
| --- | ---: | ---: | ---: |
| `deepseek-flash` | 0.04 | 2.00 | 8.00 |
| `deepseek-v4-pro` | 0.30 | 9.00 | 27.00 |

```text
1 元 = 100 000 000 个整数单位，5 元 = 500 000 000 单位
单 token 单价 = 表中十进制价格 × 100，Flash 依次为 4、200、800
预留 R = 保守输入数 × 未命中单价 + (实际请求输出上限 + 审核余量) × 输出单价
结算 A = hit × 命中单价 + miss × 未命中单价 + completion_tokens × 输出单价
```

- 先取得最终请求的明确输出上限，管理员同样需要有上限。没有有效上限或无法计价时不发请求。输入预留取本地估计与最终消息、角色、响应格式等序列化 UTF-8 字节数的较大值，另留模板开销。初始可用模板 128、审核 256 token 做离线压力验证，均为待校准假设。该估算偏保守，不能据此宣称精确分词。当 Flash 输入基数为 8192、输出上限为 1024 时，预留基数为 0.024576 元，加上述余量后为 0.026880 元。金额全程使用整数，必要时向上取整，校验范围后入库。
- 以 [API 用量](https://api-docs.deepseek.com/zh-cn/api/create-chat-completion/) 的原始 `prompt_tokens` 和 `completion_tokens` 为准。缓存命中与未命中字段均非负且和等于输入总数才采用拆分，否则把有效输入总数全部按未命中计。输出总数已含思考和[安全审核](https://api-docs.deepseek.com/zh-cn/guides/safety/)的计费 token，不能重复相加，也不能只取 [standard.py](../../backend/app/providers/adapters/openai_compatible/standard.py) 扣除思考后的可见输出。
- 在结构化解析和业务校验之前读取原始用量，即使 JSON 校验失败也要结算。流式路径保留最后一个有效累计用量块，支持无正文、空 `choices` 和结束原因后才到的统计块，不累加重复块。区分实际零值和缺失字段，不能把默认全零的 `TokenUsage` 当供应商回执。缺失或非法总数按未知处理。

### 持久化与失败处理

账本沿用日计数的分层。费用服务负责预留、结算决策和独立短事务，专用 CRUD 或 Store 封装写锁、条件更新、明细和汇总查询。Provider 负责报告实际出站状态和回执，取消接口不读写账本。流式调用从建连开始就要有收尾逻辑，因建连失败或取消时 Provider 可能尚未返回响应对象。

在 L2.1 迁移之后追加独立迁移。日汇总 `llm_daily_spend(day PK, used, held, blocked)` 存已结算、仍占用金额和异常停用标记。明细 `llm_call_usage(call_uid PK, day, request_id, caller, provider, model, rate_version, reserved, settled, state, created_at, updated_at)` 补充可空的输入、命中和输出 token 数，按日期和状态索引。金额非负，`settled` 未知时留空。不要级联删除历史账目，不存密钥、IP、提问、回答、检索文本或供应商原始错误。

```text
准入预查只用于尽早提示，最终决定在每次 SDK 调用前作出
短事务一
    先取得写锁，再读取时钟确定北京时间日期 D，按需创建汇总行
    UPDATE 当日汇总 SET held = held + R
        WHERE day = D AND NOT blocked AND R <= limit - used - held
    未更新 → 预算不足，不发送
    同事务插入唯一明细 state=held，冲突或失败整体回滚
确认提交后，若确定尚未发送就被取消或已换日，释放 R 并结束
否则进入可能已发送区间，事务外调用 SDK，收集最终 usage，关闭响应流
短事务二，按 call_uid 条件更新 state=held 的明细，只有成功转换者修改 D 的汇总
    确定未发送 → released，held -= R
    有可用总数 → settled，held -= R，used += A
    可能已发送但用量未知 → unknown，held 保留 R
    A > R → 记足实际估算 A，同时将 D 标记 blocked 并告警
重复结束回调不产生额外扣款或退款
```

- 只有“确定从未发送”允许全额释放。发出后拒答、超时、断流、取消、解析失败均优先按有效回执结算。缺失回执保留预留。进程中断遗留的 `held` 不能按超时自动退款。跨日返回始终记在原预留日，新日的下一次模型调用另判。账本不可写、提交结果未知或状态不一致时拒绝新的受影响调用并告警，不能改走未计费路径。恢复时先按唯一 ID 核对已有记录。
- 在覆盖 SDK 创建、迭代、关闭的 `try/finally` 内完成一次收尾。取消时给关流和独立短事务有限的清理时间，保留原始取消语义，清理失败仍由已提交的占用保护。并发只在数据库短事务内互斥，不串行等待其他模型返回。
- 请求开始前已知全站用尽则尽早拒绝。获准后某次预留不足时，可选标题允许跳过，必要调用停止本轮并给出预算提示。之前的调用照常结算，不退访客次数。禁止自动降级到另一个付费模型、静默绕过审核或只因预查有余额就放行。
- 只输出本机结构化摘要，按日区分已结算、占用中、未知和异常。核对时应满足 `used = sum(settled)` 且 `held = sum(reserved where state in (held, unknown))`。`held` 包含未知金额，汇总时不能再加一遍。用请求 ID 关联调用，实际费用通过独立项目和 Key 在 [DeepSeek 用量页面](https://platform.deepseek.com/usage) 核对。无需新增管理界面、公开查询接口或后台轮询。
- 验收覆盖访客和管理员并发争最后一笔、同一提问触发多笔、结构化解析失败、缓存明细缺失、无回执和重复回调、进程重启、跨日、超预留及未知模型。用假传输统计真实出站次数，预留失败必须为零次。

<a id="l24"></a>

## L2.4 交互契约、取消和回归

### 拒绝与终态

下表给出新策略的稳定原因码和提示含义。后端每个单元同步接好相应错误分支，L2.4 统一验证。Widget 文案沿用现有语言风格。禁止向访客返回余额、模型细节、原始异常或上游响应。

| 情况 | 尚未开流时 | 访客提示与恢复 |
| --- | --- | --- |
| 短时或并发限制 | `429 rate_limited` | 保留短时等待秒数 |
| 当日提问次数已满 | `429 visitor_daily_limit` | 当前网络今日次数用完，给到下一次北京时间零点的秒数 |
| 暂停访客 | `503 visitor_paused` | 演示暂时关闭，不虚构重开时间 |
| 全站预算不足 | `429 llm_budget_exhausted` | 演示额度不足，稍后再试。待结算款可能释放，不承诺具体时间 |
| 无法安全计价、读取额度或核实必要配置 | `503 policy_unavailable` | 服务暂不可用，记录脱敏原因供维护者排查 |
| 必需输入放不下 | `413 input_too_large` | 缩短问题或开新会话，保留已有字符长度校验 |
| 上游审核拒绝 | 发生在流内，`content_filtered` | 清除本轮生成内容，提示调整问题，不重试 |

- **开流前** 保持兼容的 `detail`，补充 `code`，有明确等待时间才返回正整数 `Retry-After`。保留请求标识。仅对策略错误增加结构化字段，不改无关接口。当前 [main.py](../../backend/app/main.py) 会统一处理 `HTTPException` 的 5xx，给可公开的策略错误注册专用处理器，不放宽其他 5xx 的脱敏。让合法跨域响应暴露 `Retry-After` 和现有请求 ID 头，覆盖非 2xx。
- **开流后** 只走 SSE。保持成功事件顺序 `session_ready → [session_title_updated] → generation_start → [rag_ready] → delta* → message_done`。失败在发生处结束，允许标题阶段早于 `generation_start` 发 `error`。已连接的流只允许一个完成、取消或错误事件。保留 `errorId` 与安全文案，给 [后端事件](../../backend/app/services/schemas.py) 和 [前端类型](../../frontend/src/shared/types/chat-stream.ts) 同步增加可选 `code`、`retryAfterSeconds`。被输出长度截断的已审核答复可保留，用 `message_done` 的可选标记提示截断。不要伪造成功消息。
- **部分回答** 受审核保护时在 `generation_start` 告知前端需要等待终态，例如可选 `requiresFinalApproval`。拒答、失败、取消或未收到有效终态就断开，都丢弃受保护的临时正文和快照，`cancelled.delta` 传空串。未开保护时保留原有取消语义。`error` 可能发生在占位消息产生之前，不能误删上一轮。
- [Widget 请求服务](../../frontend/src/widget/services/chat.ts) 优先识别原因码，再按状态码兜底。[聊天状态](../../frontend/src/widget/composables/use-widget-chat.ts) 统一处理 HTTP、SSE 与[流读取](../../frontend/src/shared/api/sse.ts)提前结束，释放忙碌状态、清除本次临时占位和生成 ID。没有终态的 EOF 按中断处理。新会话隔离迟到事件，保留可编辑的问题，不自动重发。管理端复用原有错误提示，验证可选字段不会破坏现有客户端。

### 取消不能依赖提问额度

**开流时校验，取消时复用。** 新提问按当前数据库配置检查项目、Widget 归属、启用状态及规范化 Origin。将已验证的项目 UID、Widget UID 和来源作为不可变快照随生成任务注册，管理端无访客快照。后续禁用、删除或改域名只影响新提问，原来源仍能停止这条已开始的回答。匿名模式下生成 ID 仍须保密。单进程内存注册表随进程退出而失效，多进程部署须先解决请求路由与跨进程通知。

[Widget CORS](../../backend/app/api/visitor/widget_cors.py) 统一处理预检和实际请求。取消保留无请求体的简单 POST，两种请求都只读取[活跃任务](../../backend/app/services/chat/generation_registry.py)。每次请求单独验证，预检成功不能替代 POST 校验。只向已验证来源回显 Origin，保留 `Vary: Origin`，允许读取 `Retry-After` 和请求 ID。

```text
中间件按生成 ID 查找活跃访客快照，匹配项目、Widget 和规范化 Origin
    OPTIONS 仅允许已验证来源的 POST 预检，否则返回 400，不改变任务
    POST 缺少来源、格式无效或同一部署的来源不匹配 → 403
    POST 任务未知、已注销、跨项目、跨 Widget 或属于管理员 → 无快照
    将本次校验结果放入 request.state，不创建历史缓存
Cancel API 执行独立分钟限流，无快照时只按 IP 计数
    无快照 → cancelled=false，不设置信号，不回显跨域来源
    有快照 → 限流等待后由 cancel_visitor 再核对任务是否仍活跃、快照是否相同
        已注销、归属不符或已经停止 → cancelled=false
        仍匹配且首次停止 → 设置取消信号，cancelled=true
注销时直接移除活跃项
```

**迟到的请求。** 若校验后才注销，响应可沿用本次已验证的来源。若请求到达前已注销，浏览器可能读不到无操作响应。[Widget](../../frontend/src/widget/composables/use-widget-chat.ts) 以原 SSE 终态为准。仅当请求轮次、生成 ID 都未变且仍等待取消时，才提示取消失败并恢复原阶段。完成、出错、开始新会话或新回答后忽略旧异常，不重试。保持[管理端原会话校验](../../backend/app/services/chat/session_operations.py)。取消 POST 与预检均为零 SQL，原流保存、清理和 L2.3 结算仍可独立访问数据库。

**取消与关流。** 收到生成 ID 前客户端只能中断本地请求。注册后，[聊天编排](../../backend/app/services/chat/chat_orchestrator.py) 在上下文准备、检索、快照保存和回答阶段之间检查停止信号，已开始的向量存储线程按仓库约定等它收尾。编排层统计已发出的字符数，退出流管理上下文后再次检查取消，再决定消息写回和 SSE 终态。

[ProviderStreamManager](../../backend/app/services/chat/provider_stream_manager.py) 接收当前生成任务，为建连和逐块读取共用一个停止监听。`open()` 在建连前检查取消，通过 `AsyncExitStack` 在建连成功时登记退出回调，返回 Provider 的原始 `StreamedResponse`。`iter_text(response)` 在每次 `anext()` 前后检查取消。两个方法都通过 `_wait_for()` 同时等待上游操作和停止信号，上游不返回数据时也能停止。取消时先中断并回收在途 I/O，再把原始退出异常传给 Provider 上下文，最后回收监听。避免手动重复关流，清理错误不得覆盖原本的取消或断连。

FastAPI 断连时可能在每个等待点重复取消。仅在回收子任务、关流和保存部分内容时保护清理，不保护模型请求。普通模式只保存已发出的增量，主动停止时只发一次 `cancelled`，其 `delta` 为空。断连时释放注册项和租约，继续抛出 `CancelledError`，不写 SSE。L2.2 高审核须在同一出口丢弃未经批准的内容。L2.3 在 Provider 内部按原调用 ID 收尾，已发送但用量未知仍保留预留。停止读取不能证明供应商已停止计费。

**验收。** 统计取消和预检实际执行的 SQL。覆盖跨域成功与失败响应、错误来源、改域名、跨项目/Widget/管理端隔离、最后一次提问后停止、暂停后停止、重复取消，以及限流等待前后注销的两种时序。分别阻塞建连、首块和块间读取，不向上游补发下一块，检查连接只关一次、无遗留注册项或租约。模拟 ASGI 断连并检查不写终态。Widget 验证回答已完成但流尚未关闭、用户已切换会话时，迟到的取消异常都不会覆盖当前状态。收起面板沿用现有行为。

## 执行与验收清单

每个单元独立提交，在 [PROGRESS.md](PROGRESS.md) 记下范围、证据与下一步。优先复用已有用例。上述验收场景是覆盖建议，新增用例或测试文件前先说明要覆盖的行为与原因，得到确认后再添加。仅使用隔离 SQLite、可控时钟、假凭据及本地模拟响应。禁止读取真实 Key、付费调用、live 测试、生产数据操作或发布。

| 工作目录 | 适用单元 | 已有检查 |
| --- | --- | --- |
| `backend/` | L2.1 | `uv run pytest -m "not live" tests/unit/test_rate_limit.py tests/integration/test_database.py tests/integration/test_api.py tests/integration/test_visitor_quota.py tests/integration/test_chat_pipeline.py` |
| `backend/` | L2.2 | `uv run pytest -m "not live" tests/unit/test_chat.py tests/unit/test_search.py tests/integration/test_chat_pipeline.py tests/integration/test_provider_contracts.py` |
| `backend/` | L2.3 | `uv run pytest -m "not live" tests/integration/test_database.py tests/integration/test_provider_contracts.py tests/integration/test_chat_pipeline.py tests/integration/test_api.py` |
| `backend/` | L2.4 | `uv run pytest -m "not live" tests/integration/test_api.py tests/integration/test_chat_pipeline.py tests/integration/test_visitor_quota.py tests/integration/test_provider_contracts.py tests/unit/test_chat.py tests/unit/test_request_logging.py tests/unit/test_rate_limit.py` |
| `frontend/` | L2.4 及契约变更 | `pnpm test:run tests/unit/widget tests/integration/widget tests/unit/shared/sse.test.ts tests/unit/console/global-chat-store.test.ts`，`pnpm typecheck`，`pnpm build:widget` |

- Python 改动只对已改 Python 文件运行 `uv run ruff format`，再执行 `uv run ruff check app tests`。API 契约更改后，使用更新后的隔离本地 API（8000 端口）在 `frontend/` 运行 `pnpm update-api` 并检查生成差异。避免默认启动时联网下载模型或操作真实数据库。手写 SSE 类型需要单独核对。
- [测试装配](../../backend/tests/conftest.py) 使用 ORM 建表且手工装配状态，新增服务也要注入。另在临时数据库验证空库升到最新和从旧迁移头逐步升级，保留已有会话、设置与历史记录。[FakeCompleter](../../backend/tests/helpers.py) 绕过 SDK，无法证明实际请求参数及计费正确。用本地模拟传输捕获请求、用量、取消和重试，确保不会访问公网。
- 整体验收按“配置全部省略 → 启用示例组合 → 暂停访客 → 恢复 → 重启 → 跨午夜”走一遍。复核默认多 Provider、管理聊天、访客引用问答、辅助调用与异常清理。记录获准次数、实际出站数、逐笔明细和日汇总的对应关系，不能用已有测试通过代替尚未验证的场景。
- 回退时先阻止新付费流量，保留账本和日计数。访客暂停后管理端仍可消费，必要时在部署层一并封住管理聊天。恢复前核对同日余额和迁移兼容性，旧版本不识别限额时不得直接恢复公网问答。L2 只写并验证本地步骤，实际部署和任何破坏性回退另行授权。
