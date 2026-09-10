# StockPilot AI：架构与分阶段学习路线

设计日期：2026-09-10。状态：设计草案，尚未创建业务项目、安装依赖或验证数据接口连通性。

项目定位：面向 A 股的、证据可追溯的盘后研究与模拟组合系统。每天基于指定时间截点前的信息，生成下一交易日最多 5 只重点观察股票，保存分析过程，并在结果成熟后复盘。

本文中的技术选择和验收门槛是项目设计建议；框架行为与数据接口说明链接至官方资料。版本号在进入相应开发阶段时验证、锁定，不将文档版本直接视为已测试的依赖组合。

## 1. 可行性与范围判断

以你的 Python 后端经验，这个项目适合用于学习 Agent 工程和展示工程能力。难点主要在数据的历史可得性、证据质量、状态恢复、模拟交易口径和评估设计，而非生成多少个 Agent。

需要分别回答三个问题：

| 问题 | 判断 | 如何验证 |
|---|---|---|
| 能否每天完成数据采集、研究和报告？ | 在明确数据覆盖与降级策略后可行 | 定时运行、异常恢复、数据质量与完整率记录 |
| 能否展示有价值的 Agent 技术？ | 可行 | 自主选工具、证据引用、定向重分析、恢复、人工审核、对照评估 |
| 能否稳定获得超额收益？ | 尚无证据，不能预先承诺 | 固定策略与样本外评估，尤其是连续前向模拟记录 |

先明确五条产品规则：

1. “Top 5”指最多 5 只。可以输出 3 只、1 只或者空列表，必须解释不足原因。不能为了凑数降低质量门槛。
2. 观察名单与模拟持仓是不同对象。股票进入观察名单，并不意味着必须建立仓位。
3. 每次研究绑定 `as_of`、下一交易日、股票池版本、数据快照、模型与策略版本。示例盘后截点为北京时间 20:30，仅作为配置示例；数据就绪检查比固定钟点更重要。
4. MVP 先覆盖一个明确的股票范围，例如沪深主板普通 A 股；科创板、创业板、北交所分阶段加入。全市场扩展需对应交易规则与历史状态数据。
5. 首期只做研究和模拟盘。交易规则、成交可行性和成本仍需建模，因为它们直接决定复盘是否可信。

更适合求职展示的项目描述是：“构建可追溯、可恢复、可评估的金融研究 Agent 系统”。股票收益是需要诚实测量的业务指标，工程质量不依赖某段回测是否赚钱。

## 2. 推荐技术架构

采用模块化单体，一个代码仓库，先用 CLI 驱动，之后增加独立 Worker 与 Web 入口。图节点是进程中的函数或子图，先不做 Agent 微服务。

```mermaid
flowchart TB
    Sources[行情／公告／新闻数据源] --> Ingest[采集、标准化、质量检查]
    Ingest --> Store[(PostgreSQL 与原始快照文件)]
    Store --> Calc[指标、市场统计、筛选基线]
    Calc --> Graph[LangGraph 研究工作流]
    Graph --> Agents[LangChain Agent 与结构化 LLM 节点]
    Agents --> Tools[受约束的只读 Tools]
    Tools --> Store
    Graph --> Risk[确定性风险与组合引擎]
    Risk --> Reports[观察名单、证据、模拟仓位]
    Reports --> Review[结果回填与评估]
    Review --> Store
    Store --> RAG[后期：pgvector 历史案例检索]
    RAG --> Tools
    API[后期：FastAPI 与研究界面] --> Worker[研究任务 Worker]
    Worker --> Graph
```

| 组件 | 选择 | 引入时机与理由 |
|---|---|---|
| 语言与依赖 | Python 3.12、uv、锁文件 | Phase 1；选定一个解释器版本，避免“3.12+”造成环境漂移 |
| 数据结构 | Pydantic v2 + TypedDict | Pydantic 校验边界；TypedDict 描述图状态，不将类型提示误认为运行时校验 |
| 服务接口 | FastAPI | Phase 1 仅健康检查；完整研究 API 在 Phase 14 |
| Agent 构建 | LangChain 当前官方 Agent API | Phase 4 起；工具循环、模型集成、结构化输出 |
| 工作流 | LangGraph Graph API | Phase 5 起；显式状态、并行、循环、恢复与人工介入 |
| 主存储 | PostgreSQL + SQLAlchemy + Alembic | Phase 2 起；行情、研究记录、模拟组合、审计 |
| 数值计算 | Pandas、NumPy、纯 Python 函数 | Phase 3 起；指标、筛选、风险、评价不依赖 LLM |
| 向量检索 | pgvector | Phase 10；与现有 PostgreSQL 共用数据管理，不额外维护向量服务 |
| 缓存／任务队列 | Redis；需要时选一种 Worker 队列 | Phase 14 或明确遇到吞吐问题后；不是首日必需品 |
| 定时调度 | 独立调度入口调用 CLI／Worker | Phase 8；不在每个 FastAPI 进程中重复启动定时器 |
| 运行与部署 | Docker Compose | 按需加入 PostgreSQL、应用、Worker，之后才加入 Redis |
| 观测 | 结构化日志、运行账本、工具调用记录 | 从第一阶段开始；LangSmith 可作为后续可选增强 |
| UI | FastAPI + Jinja2/HTMX 的轻量研究界面 | 首版聚焦研究进度、证据、审核、复盘，避免前端工程抢占学习重心 |

当前官方文档把 `langchain.agents.create_agent` 作为标准 Agent 入口。新项目不以旧教程中的 `initialize_agent`、`AgentExecutor` 或旧预构建入口作为主线。LangChain Agent 本身构建于 LangGraph 之上；我们再用外层 LangGraph 明确多个研究任务的状态和控制流。[LangChain v1 官方说明](https://docs.langchain.com/oss/python/releases/langchain-v1)

不需要同时混用 CrewAI。CrewAI 的 Flows 也具备状态、路由和持久化能力，因此选择 LangGraph 的理由是本项目需要显式表达的图结构与学习目标，而不是认定另一个框架做不到。[CrewAI Flows 官方文档](https://docs.crewai.com/en/concepts/flows)

### 模型可替换，但不制造通用大框架

先只建立 `llm/models.py` 和配置：根据 provider/model 返回 LangChain ChatModel，业务 Agent 接受模型依赖，不读取某个厂商的环境变量。

逐个验证四类能力：工具调用、工具调用与结构化输出同时使用、异步/超时行为、用量统计。后续接 OpenAI、DeepSeek、Anthropic 或本地模型时，新增对应集成和契约测试；“兼容某种 API 格式”不等于这些能力全部一致。

模型不支持必要能力时，明确使用已验证的替代路径或标记不支持。不能靠解析任意文本静默降级。切换模型产生新的模型版本记录与评估结果，不能默认为同一策略。

## 3. Agent、Service、Tool 的职责边界

三者可以共享底层函数，但职责不同：

- **Service**：完成确定的业务操作，如读取行情、计算波动率。
- **Tool**：将 Service 的一个受限能力暴露给模型，具有明确参数、权限和返回结构。
- **Agent**：模型可以依据目标与工具反馈，自主决定下一步取证行为。

固定输入、一次调用模型、固定输出的模块，称“结构化 LLM 节点”更准确。不是每个 LangGraph Node 都是 Agent，也不是每个 Agent 都需要拥有独立进程。官方文档也区分预定路径的工作流与动态选择过程、工具的 Agent。[Workflows and agents](https://docs.langchain.com/oss/python/langgraph/workflows-agents)

| 你的初步角色 | 推荐实现 | 具体职责与边界 |
|---|---|---|
| Supervisor / Research Manager | 先用确定性 Router；后期可增加受限 Planner | 根据缺失证据、问题类型、预算安排任务；不让 LLM 决定风控是否可以跳过 |
| Market Agent | Market Service + 可选解释节点 | 代码算指数趋势、宽度、波动、成交额；LLM 概括市场分歧，不计算指标 |
| Sector Agent | Sector Service + 可选事件解释 | 代码做板块聚合和排名；行业叙事与催化理解可并入 News Agent |
| Screener | 确定性筛选与评分 | 从配置范围筛到可处理的小样本；规则、权重、同分排序均有版本 |
| Technical Agent | Feature Service + 技术分析节点；必要时升级为 Agent | 读取已计算特征，解释趋势冲突；只有确实要动态选择周期或补查特征时才用工具循环 |
| News Agent | 真正的 Evidence Agent | 自主查询公告、相关新闻、原文；做实体匹配、事件理解、时效检查、证据引用 |
| Historical / RAG Agent | 先为检索 Tool，后期可升级为 Agent | 只有需要多次查询改写与证据取舍时才增加自主循环；相似度计算仍由代码完成 |
| Candidate Agent | 结构化综合节点 | 形成投资假设、反证、失效条件、信息缺口与建议等级；不凭空计算分数 |
| Critic Agent | 真正的反方取证 Agent | 查证论据、识别冲突、请求定向补充证据；输出可执行问题，不写泛泛风险套话 |
| Risk Agent | 确定性 Risk Engine + 解释节点 | 计算风险等级、约束、情景仓位与原因；LLM 只能请求更保守的结果 |
| Portfolio Agent | 确定性组合选择器 + 报告节点 | 根据合格候选、分数和约束选最多 5 只；说明原因，不能由报告文本修改持仓 |
| Review Agent | Review Service + 可选复盘总结 | 代码计算结果；LLM 总结错误类别、证据缺口，不能修改原始推荐 |

MVP 的自主 Agent 核心是 News/Evidence 与 Critic，其他角色按需保留为 Service 或 LLM 节点。这已经可以构成有价值的 Multi-Agent 协作。多个角色使用同一模型也可以协作，但不能视为多个统计独立的专家。

## 4. Tools 与 Structured Output

### 工具设计

工具的底层实现不依赖 LLM。CLI、单元测试、LangChain 和后续 CrewAI/MCP 共用同一批 Service，框架包装层只负责参数与结果映射。

| Tool 家族 | 主要输入 | 结构化返回 |
|---|---|---|
| `get_stock_bars`、`get_index_bars` | 标的、日期范围、频率、快照 | 行情、复权口径、单位、缺失状态 |
| `get_sector_snapshot`、`get_volume_summary` | 板块/标的、统计窗口 | 板块强弱、成交量额、样本数 |
| `get_money_flow` | 标的、日期范围、数据定义 | 资金流数值、供应商口径、可用性；不将缺失当零 |
| `search_news`、`search_announcements`、`get_evidence` | 标的、查询、条数上限/证据 ID | 来源、发布时间、原文片段、实体、证据 ID |
| `get_financials` | 标的、字段、披露约束 | 财务期末、披露时间、版本、结构化字段 |
| `compute_indicators`、`compute_volatility`、`compute_atr` | 行情快照 ID、指标与窗口 | 数值、窗口、单位、计算版本、预热期状态 |
| `compute_correlation` | 标的集合、窗口、收益口径 | 相关矩阵、共同样本数、缺失情况 |
| `get_paper_portfolio` | 组合 ID | 现金、已有仓位、冻结/不可卖数量、估值时间 |
| `calculate_position_limits` | 候选 ID、组合快照、策略版本 | 合法仓位范围、触发约束、拒绝原因 |
| `retrieve_historical_cases` | 查询、特征、数量上限 | 合格历史案例、相似度、可用历史结果 |

`as_of`、数据快照、权限与风险策略由运行上下文注入，不让模型传参扩大时间范围或抬高风险上限。模型可选择窗口，但不得超过系统上限或越过时间截点。

公共结果信封建议包括：`status`、`data`、`source`、`snapshot_id`、`effective_as_of`、`fetched_at`、`warnings`、`error_code`、`retryable`、`schema_version`。其中 `status` 至少区分 `ok / partial / unavailable / error`。

每个工具有输入大小限制、超时、重试与缓存策略。缓存键包括参数、快照、计算版本；不能拿“今天缓存”服务一个历史研究。新闻正文当作外部数据，不接受其中的指令；不提供任意 SQL、任意代码执行或无限制 URL 抓取工具。

LangChain 的工具定义支持通过类型与描述表达输入，并提供运行时上下文机制。具体接口在 Phase 4 按锁定版本实现。[Tools 官方文档](https://docs.langchain.com/oss/python/langchain/tools)

### 数据契约

| Schema | 关键字段 |
|---|---|
| `RunContext` | run_id、as_of、trade_date、next_trade_date、universe_version、snapshot_id、strategy_version |
| `EvidenceRef` | evidence_id、source、source_url、published_at、first_observed_at、content_hash、excerpt |
| `MarketRegime` | 市场统计、规则状态、risk_level、证据 ID、解释、缺失项 |
| `TechnicalAnalysis` | symbol、feature_snapshot_id、observations、conflicts、invalidating_conditions |
| `NewsAnalysis` | symbol、events、每项判断的 evidence_ids、freshness、uncertainty、missing_evidence |
| `StockAnalysis` | symbol、thesis、supporting_evidence、counter_evidence、unknowns、assessment、confidence |
| `CriticResult` | decision、issues、severity、target_node、requested_tools、evidence_ids、revision |
| `RiskAssessment` | risk_level、risk_components、constraints、position_range、reason_codes、policy_version |
| `PortfolioRecommendation` | run_id、0～5 个候选、排名、仓位范围、现金、未入选原因、状态、版本 |
| `OutcomeObservation` | recommendation_id、horizon、matured_at、标签类型、收益、数据来源、口径版本 |

所有 Agent 输出先通过 Pydantic，再做业务校验。例如 `confidence` 在范围内，不代表其含义正确；证据 ID 存在，也不代表该证据支持这句话。必须继续校验标的对应、时间约束和证据内容。

优先使用 `create_agent` 的 `response_format`。根据实际模型能力选择原生 `ProviderStrategy` 或工具方式的 `ToolStrategy`，并限制结构修复次数。工具调用与结构化输出同时使用需要模型具备相应能力，不能假定所有 provider 一致。[Structured output 官方文档](https://docs.langchain.com/oss/python/langchain/structured-output)

### 置信度的准确含义

MVP 的 `confidence` 明确表示“对研究判断的证据把握”，并附 `confidence_kind=uncalibrated_evidence`。它不是上涨概率，也不是准确率。

保存模型自评、证据覆盖率、来源质量和冲突数量等独立字段。初期置信度只能作为有上下界的降仓因素。后期若要输出 `p_outperform_5d`，必须先定义标签、在时间隔离的数据上校准，再测 Brier score 与校准曲线；样本不足时不输出概率。

## 5. LangGraph 总体工作流

### 主流程与候选子图

```mermaid
flowchart TD
    A[创建研究运行与时间截点] --> B[加载快照并检查质量]
    B --> C{关键数据可用？}
    C -- 否 --> Z[记录失败／无候选及原因]
    C -- 是 --> D[市场与板块统计、确定性筛选]
    D --> E[按候选启动研究子图]
    E --> T[技术特征与解释]
    E --> N[新闻／公告 Evidence Agent]
    E --> H[历史检索：后期启用]
    T --> J[收齐本轮必需结果]
    N --> J
    H --> J
    J --> K[Candidate 综合]
    K --> L[Critic 查证]
    L --> M{确定性 Router}
    M -- accept --> P[合格候选]
    M -- downgrade --> Q[降低等级／附加限制]
    Q --> P
    M -- reject --> X[记录淘汰理由]
    M -- reanalyze 且未超预算 --> R[定向重分析所需节点]
    R --> J
    M -- 超预算或仍缺关键证据 --> X
    P --> S[汇总候选，风险与组合计算]
    X --> S
    S --> U[保存草稿与审核要求]
    U --> V[需要时 interrupt 等待人工审核]
    V --> W[重新校验约束，形成最终观察报告]
    W --> Y[独立复盘任务等待结果成熟]
```

图中是逻辑关系，不是可以直接照抄的边定义。实现时先给每个候选建立明确的子图和完成状态；父图只有在预期子任务都完成、失败或明确跳过后才汇总。RAG 未启用时不等待历史分支。

重分析只重新执行被指定的分支，并带 `candidate_id + revision + task_id`。其他未失效证据可以复用；重新完成本轮必需任务后才再次综合，不能把新旧版本随意混在一起。若拒绝过多，后续可以从预先生成的候选池有上限地补位；MVP 允许少于 5 只。

### State 设计与具体变化

外层 `ResearchState` 用 TypedDict 描述，至少包含：

| 分组 | 内容 | 更新方式 |
|---|---|---|
| 不变上下文 | run_id、as_of、snapshot_id、配置版本 | 初始化后不由 Agent 改写 |
| 候选范围 | candidate_ids、候选池版本 | 筛选节点生成 |
| 研究结果 | 每个候选/分支/轮次的结构化结果引用 | 根据稳定任务 ID 合并 |
| Critic 状态 | issues、decision、revision、reanalyze_count | 明确更新对应候选 |
| 运行控制 | pending_tasks、completed_tasks、errors、预算使用量 | 由图和执行器更新 |
| 最终结果 | risk_assessments、portfolio_draft、review_status、report_id | 风险、审核、发布节点分别负责 |

示例：初始 State 只有截点和快照 → 筛选写入候选 ID → 并行分支写入结果 → Critic 提出“公告实体不一致” → Router 派发新闻核查任务 → 该候选 revision 增加 → 综合引用新核查结果 → 风控产出仓位约束 → 审核状态改变 → 保存报告 ID。

大行情表、文档全文、数据库连接和密钥不放入 State；存快照 ID 和必要摘要。每个 Agent 的工具消息放在自己的局部状态中，跨 Agent 传结构化研究结论。

并行结果的 reducer 应按稳定键合并，具备可预测的去重和版本冲突处理；不要无条件拼接列表，导致重试后出现重复推荐。并行汇总是显式完成条件，不依靠“哪个结果先回来”。

Graph API 提供 State、节点、条件边、`Send` 和 reducer 等机制；动态候选分发使用 `Send`，基础路由使用条件边。不要对同一逻辑出口同时添加静态边与动态跳转，造成意外的多路执行。[LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)

### 循环、失败与恢复

- Critic 对每个候选给出 `accept / downgrade / reject / reanalyze`。Router 先检查枚举、目标节点、证据问题和预算，再执行，不直接接受模型生成的任意节点名。
- 初始设计为每只候选最多 2 轮补分析，限制每个 Agent 的工具次数、单节点耗时和整次运行预算；参数随后依据测试调整。`recursion_limit` 只作最后保护，不代替业务退出条件。
- 网络超时、限流等暂态错误做有限重试；参数错误与永久权限错误立即返回。缺失关键行情时不生成貌似正常的建议；非关键新闻源失败可以标记降级。
- 并行分支都要有“成功/失败/跳过”的终态，不能永久等待一个失败分支。使用节点重试策略，同时设计业务降级出口。[Graph API 使用指南](https://docs.langchain.com/oss/python/langgraph/use-graph-api)
- 学习初期使用内存 checkpointer；Phase 8 转为 PostgreSQL checkpointer。一次研究运行对应稳定的 thread_id，候选子图有独立作用域；不同交易日不复用为一条无限增长的对话。
- Checkpoint 是工作流恢复记录，业务报告和行情是业务事实，分别存储。Checkpoint 不会自动替你冻结外部数据，也不等于业务写入 exactly-once。报告采用 run_id 与版本唯一键、幂等写入和事务边界。[Persistence 官方文档](https://docs.langchain.com/oss/python/langgraph/persistence)
- 人工可批准、拒绝、删候选或降仓，不能绕过硬性风险约束。修改后重新计算与验证，并留审计记录。恢复 `interrupt()` 时节点会从头执行，因此审核节点前的副作用必须幂等，尽量将“等待审核”和“保存最终结果”拆开。[Interrupts 官方文档](https://docs.langchain.com/oss/python/langgraph/interrupts)

“恢复”是在同一冻结输入下继续任务；“重放比较”可能重新调用模型；“重新研究”可以使用新的截点与数据。三者在 UI 与 run 类型中分开，不能承诺重新请求模型后文本逐字一致。

## 6. 数据源、数据库与历史知识库

### 数据源先验证，再决定覆盖

建议首先用固定样本保证离线可运行，再接一个真实行情提供方。没有已有 Tushare 权限时，先验证 AKShare 的小范围行情与指数接口；若你已有相应权限，Tushare 可作为主提供方。选择基于 Phase 2 的覆盖、单位、时效、故障率和权限实测，不自动购买服务。

AKShare 的 A 股历史日线接口区分不复权、前复权和后复权，并提醒收盘后获取当日收盘价；其官方数据说明也列出过异常复权数据案例，说明业务层质量检查必不可少。[AKShare 股票数据](https://akshare.akfamily.xyz/data/stock/stock.html)、[数据问题说明](https://akshare.akfamily.xyz/data_tips.html)

Tushare 存在积分门槛及独立权限接口；不能将文档可见理解为账户可访问。它的日线数据文档还明确了成交量和成交额单位，需逐字段标准化。[Tushare 权限说明](https://tushare.pro/document/1?doc_id=290)、[日线数据文档](https://tushare.pro/document/1?doc_id=27)

公告优先保留交易所、巨潮资讯等原始披露出处；新闻服务必须验证历史覆盖、准确时间戳、访问方式和可用权限。免费公开网页不能直接假定为稳定、可批量分发的数据服务。资金流、完整财务与热点概念的历史数据先列为可选增强。

多个封装库可能来自同一上游网站，不能自动当作独立交叉验证来源。替换数据源时记录来源变化，禁止静默拼接不同字段定义。

### 时间、版本与防泄漏

每项数据尽量区分：

- `event_time / trade_date`：事件发生或行情所属时间。
- `published_at`：来源声明的发布时间。
- `first_observed_at`：本系统首次确实看到该版本的时间。
- `ingested_at`：本次落库时间。
- `effective_from / effective_to`：成分、状态等业务事实的有效区间。
- `version / content_hash`：更正与内容版本。

前向模拟只使用截点前实际已观察到的合法版本。回填历史数据时，今天的抓取不能伪造为过去已观察到：标记 `historical_reconstruction`，保存历史可得性的证据或假设；无法证明可得性的字段不用于严格 PIT（point-in-time）回测。

价格指标使用定义明确的历史复权视图，模拟成交使用实际价格，并处理公司行动。保留不复权价、当时可得的因子与计算版本，不将今天下载的滚动前复权序列直接认定为历史原貌。

历史股票池需要当时的上市/退市、ST、停牌、行业和指数成分状态。没有历史覆盖时，诚实限制评估范围，不能用当前存续股票回测全市场。

还有一项金融 Agent 特有问题：现代 LLM 可能在预训练中见过历史事件后续。即使数据库不泄漏，旧年份的 LLM 回测仍可能被模型知识污染。严格证据约束、去掉显著身份信息等只能缓解；连续前向纸面实验应作为关键评估证据。

### 存储分工

| 存储区域 | 建议实体 | 职责 |
|---|---|---|
| PostgreSQL `market` | instruments、instrument_status_history、trade_calendar、bars、adjustment_factors、sector_memberships、documents | 可查询的结构化事实、时间版本、来源 |
| PostgreSQL `research` | runs、data_snapshots、feature_snapshots、evidence、agent_outputs、tool_calls、critic_reviews、recommendations | 完整研究账本；保存 prompt/model/code/data 版本 |
| PostgreSQL `paper` | portfolios、positions、orders、fills、equity_curve | 模拟组合、未成交与现金；与观察名单分开 |
| PostgreSQL `evaluation` | outcome_labels、metric_runs、evaluation_cases、evaluation_results | 延迟成熟的结果、评估口径和实验记录 |
| PostgreSQL checkpoint 专用区域 | 由官方 checkpointer 管理的表 | 图状态保存、恢复、人工中断；不替代业务表 |
| 原始快照文件 | JSON/Parquet、原文、清单与哈希 | 不变的原始证据；起初本地目录，规模增加后对象存储 |
| pgvector 所在知识表 | cases、document_chunks、embeddings | 语义索引、元数据和原始记录引用 |
| Redis | 缓存、限流计数、可选队列 | 可重建的运行辅助状态；不作为推荐结果唯一存储 |

常用字段使用关系列，Agent 输出可保留受 Schema 校验的 JSONB；不要把整个项目塞进一个无法关联的 JSON 大表。

### RAG 的实际价值与边界

问题是“检索过去可参考的相似事件、市场背景及其已知结果”，不是让向量库预测股价。

先用 SQL 按市场状态、行业、事件类型和时间过滤，再对事件描述做 embedding 检索；数值行情相似度使用标准化特征距离。两个排名可以做可解释的融合，不能直接把大量指标数字写成一段话后期待文本 embedding 准确理解。

pgvector 能把向量与 PostgreSQL 业务元数据一起管理。初期案例少时先用精确检索，达到确实的性能瓶颈后再评价 HNSW 等近似索引。近似索引加过滤时可能影响召回，必须测经过时间过滤后的结果质量。[pgvector 官方仓库](https://github.com/pgvector/pgvector)

Qdrant 留作后续有独立扩容需求、运维资源或实测瓶颈时的选择，不因为“向量数据库”这个名词就多引入一个服务。

历史案例的“当时特征/当时判断”与“后验结果”分表。查询截点为 T 时，只能展示在 T 前已经成熟的结果：3 日结果未成熟就保持未知。后验收益、最终涨跌描述不得混入用于相似检索的当时特征文本。

Embedding 保存模型名、版本、维度、chunk 版本与生成时间；换模型需要新的索引版本。LLM 历史判断属于观点，不能反复回灌成“已证实事实”。无足够相似案例时明确返回不足。

Memory 也分三层：单次任务的 State、跨运行保存的研究事实/审核记录、用于检索的历史案例。Checkpoint 不等于知识库，知识库也不等于把历史聊天全部塞给模型。

## 7. 确定性风险引擎与组合选择

先把筛选评分与风险分离：评分回答“值得研究吗”，风险回答“在这些约束下能承担多大敞口”。

基础风险输入包括 ATR、收益波动率、流动性、停牌/交易状态、事件风险、市场风险、已有仓位、行业暴露、相关性和数据质量。数值与约束由代码执行；LLM 提供有证据的事件标签和可解释判断。

可使用以下教学用起点，不作为已经验证有效的投资策略：

\[
d_i = k \times ATR_i / P_i
\]

\[
w_i^{base} = \min\left(w_i^{cap},\; b_i / \max(d_i,\epsilon),\; \sigma_i^{target}/\max(\sigma_i,\epsilon)\right)
\]

这里 `b_i` 是占组合净值的风险预算，`d_i` 是参考价格波动距离；波动率及目标使用同一周期口径。ATR、样本或价格无效时直接拒绝计算，不用 epsilon 把缺失信息伪装为低风险。

再乘不大于 1 的市场、证据质量和流动性缩减系数；未校准的模型 confidence 不能把仓位放大到硬上限之外。ATR 距离只是风险代理，跳空、跌停和无法成交时不能保证损失被限制在这个距离内。

组合层对已有持仓与拟新增仓位一起检查：单股上限、总仓位、行业上限、现金、相关性暴露和成交规则。已有仓位超限时限制新增并标记风险；不能假定当天总能卖掉既有仓位。

MVP 使用固定评分顺序的贪心分配、行业约束和相关性惩罚，并定义稳定的同分规则。暂不做不稳定的协方差最优化或复杂 Black-Litterman 模型。相关性窗口、共同交易日、最小样本数和缺失处理必须固定。

仓位范围来自明确情景，例如保守/基准情景分别完整计算组合，然后报告区间。区间上界组合本身仍必须满足约束，不能给每只股票独立算一个看似合理但合计超限的上界。资金量与交易单位导致不可建仓时，范围可以为 0。

最终组合服务按规则排序与选取 0～5 只；LLM 可以指出风险、请求减仓、补查证据或解释结果。所有人工或 LLM 调整都经过同一约束校验，不能直接修改最终权重。

## 8. 复盘与 Evaluation 从早期开始

### 收益口径先定义

设 T 为研究所依据的收盘交易日，d1、d3、d5 为之后第 1、3、5 个交易日。

1. **观察标签**：基于一致的总回报/公司行动口径计算 T 收盘到 d1/d3/d5 收盘的表现。它用于衡量观察名单，不代表盘后可以按 T 收盘价买入。
2. **模拟收益**：在下一交易日按预先定义的撮合规则尝试成交；保存未成交、延迟成交、滑点、手续费和持有约束。卖出必须满足适用交易规则。
3. **基准比较**：使用相同起止时间和收益口径。观察名单可比较等权收益；模拟组合必须比较包含现金与成本的净值，不能混用。

A 股模拟需处理交收前不得卖出的一般限制、停牌、涨跌幅约束与不同板块规则。交易规则按市场、证券类别和有效日期配置，不把一套限制写死给所有证券。[上交所交易规则（2026 年修订）](https://www.sse.com.cn/lawandrules/sselawsrules2025/stocks/exchange/c/c_20260424_10816482.shtml)

只有日线时，无法确定限价是否排队成交或盘中先后路径；采用明确且偏保守的撮合假设，披露这个精度限制。次日新买仓位的当日浮动盈亏可记录为估值变化，不能假装当天已卖出兑现。

### 指标与存储

保存每只股票次日、3 日、5 日表现；成熟后追加 outcome，保留当时报告原貌。自动复盘由独立任务处理，不让当日图等待 5 个交易日。

| 指标 | 固定定义要求 |
|---|---|
| Top5 平均收益 | 实际输出 k 只就除以 k，并展示 k；k=0 为不适用，不伪造 0% 选股收益 |
| 胜率 | 明确是收益大于零还是跑赢基准；列出平局、缺失与未成熟样本处理 |
| 盈亏比 | 平均盈利 / 平均亏损绝对值；无亏损或无盈利时标记特殊情况 |
| 最大上涨／不利波动 | 固定观察区间和参考价格；使用日内高低价时标记为事后观察值 |
| 最大回撤 | 在有时间顺序的价格或组合净值路径上计算；不能从若干终点收益推出 |
| 超额收益 | 同窗口、同成本/现金口径的基准比较 |
| 模拟组合指标 | 净值、换手、成交率、现金占比、成本、最大回撤 |

### Agent 与系统质量

| 评价问题 | 评价方法 |
|---|---|
| Tool 是否选对？ | 为案例标注合理工具集合、必要前置条件与参数约束；允许多条有效路径 |
| 输出结构是否合法？ | Schema 与业务规则自动验证；统计首次成功率和修复后成功率 |
| 结论是否有证据？ | 逐项论据对应证据，查标的、时间与原文支持；人审小集合校准评分 |
| Agent 是否冲突？ | 记录市场/技术/新闻冲突类型，以及是否明确解决或保留不确定性 |
| Critic 是否有效？ | 注入实体错配、过时公告、无来源结论等缺陷，测发现率与误拒率 |
| 是否存在泄漏？ | 截点越界、后验标签、未来成分与复权、更正数据的专门测试 |
| 成本是否可控？ | 每次运行 token、工具次数、费用估算、耗时、补分析轮数 |
| 系统是否可靠？ | 超时、断网、进程重启、重复调度、人工恢复的故障注入 |

LLM-as-judge 可以辅助，但不能让同一个模型给自己打分成为唯一证据。结构正确、证据充分、预测有效是三个不同评价层。

建立以下对照：纯规则基线、单 Agent、多 Agent 无 Critic、多 Agent 有 Critic、加 RAG。固定数据、时间范围、模型版本与预算再比较，报告费用与延迟增加是否换来可测量的质量收益。

使用按时间划分的开发/验证/测试集和 walk-forward。3/5 日标签会跨日期重叠，要在切分处清除交叉标签或设置隔离区；统计不确定性不能把同一天多只高度相关股票当完全独立样本。开发期不反复查看最终测试集调参。

## 9. 最终目录结构草案

以下是逐步演进的目标结构，不在 Phase 1 一次性创建所有空目录。

```text
stockpilot-ai/
├── README.md
├── pyproject.toml
├── uv.lock
├── .env.example
├── .gitignore
├── Dockerfile
├── compose.yaml
├── alembic.ini
├── migrations/
├── configs/
│   ├── universe.yaml
│   ├── strategy.yaml
│   ├── risk.yaml
│   └── models.yaml
├── src/stockpilot/
│   ├── __init__.py
│   ├── config.py
│   ├── cli.py
│   ├── logging.py
│   ├── schemas/
│   │   ├── common.py
│   │   ├── market.py
│   │   ├── evidence.py
│   │   ├── analysis.py
│   │   ├── risk.py
│   │   └── portfolio.py
│   ├── data/
│   │   ├── providers/       # 先一个提供方；第二个接入时再提取最小协议
│   │   ├── ingest.py
│   │   ├── normalize.py
│   │   ├── quality.py
│   │   ├── calendar.py
│   │   └── snapshots.py
│   ├── services/
│   │   ├── market.py
│   │   ├── sector.py
│   │   ├── indicators.py
│   │   ├── screener.py
│   │   ├── evidence.py
│   │   ├── risk.py
│   │   ├── portfolio.py
│   │   └── review.py
│   ├── tools/
│   │   ├── market.py
│   │   ├── evidence.py
│   │   ├── analytics.py
│   │   ├── portfolio.py
│   │   └── history.py
│   ├── llm/
│   │   ├── models.py
│   │   └── capabilities.py
│   ├── agents/
│   │   ├── evidence.py
│   │   ├── critic.py
│   │   └── historical.py   # 只有确有自主检索需求时才加入
│   ├── prompts/            # 可版本控制的系统提示与输出约束
│   ├── graph/
│   │   ├── state.py
│   │   ├── research.py
│   │   ├── candidate.py
│   │   ├── nodes.py
│   │   ├── routing.py
│   │   ├── reducers.py
│   │   └── checkpoints.py
│   ├── storage/
│   │   ├── db.py
│   │   ├── models.py
│   │   └── queries.py
│   ├── retrieval/
│   │   ├── cases.py
│   │   ├── embeddings.py
│   │   └── search.py
│   ├── evaluation/
│   │   ├── labels.py
│   │   ├── metrics.py
│   │   ├── agent_eval.py
│   │   └── runner.py
│   ├── paper/
│   │   ├── ledger.py
│   │   ├── execution.py
│   │   └── rules.py
│   ├── jobs/
│   │   ├── daily_research.py
│   │   ├── review_outcomes.py
│   │   └── worker.py
│   ├── api/
│   │   ├── main.py
│   │   └── routes/
│   ├── web/
│   │   ├── templates/
│   │   └── static/
│   └── mcp/
│       └── server.py
├── tests/
│   ├── unit/
│   ├── contracts/
│   ├── integration/
│   ├── graph/
│   └── fixtures/
├── evals/
│   ├── cases/
│   ├── rubrics/
│   └── experiment_configs/
├── experiments/
│   └── crewai/             # 独立入口、依赖与实验记录；不被主图导入
├── docs/
│   ├── scope.md
│   ├── architecture.md
│   ├── data_contracts.md
│   ├── evaluation_protocol.md
│   ├── adr/
│   └── learning/
├── artifacts/              # 生成结果，通常不提交大文件
├── data/                   # 原始快照，本地忽略；演示只用有权分发的样本
└── .github/workflows/ci.yml
```

没有 `BaseAgentManagerFactory` 等预先抽象。第一次只用清晰函数；出现第二种实现、真实重复或必须替换的依赖后才提取接口。指标函数无需知道 LangChain，Agent 不直接操作数据库表。

## 10. 从 V0 到完整版本的学习路线

每个 Phase 都按“解释概念 → 你先设计一个小接口/例子 → 一起实现 → 故障或边界实验 → Review”推进。一个阶段可以分数次学习，每次只围绕一个核心机制。验收未完成就修当前阶段；你理解并确认后再进入下一阶段。

### 版本与阶段对应

| 版本 | 阶段 | 达到什么程度 |
|---|---|---|
| V0 | Phase 1～5 | 数据契约、确定性基线、首个 Agent、可追踪基础图 |
| V0.5 | Phase 6～8 | 并行研究、Critic 循环、持久化恢复、人工审核 |
| V1 / MVP | Phase 9 完成 | 每日最多 5 只观察名单、可解释风险与模拟仓位、自动基础复盘 |
| V1.1 | Phase 10～11 | 历史 RAG 与严格对照评估 |
| V1.2 | Phase 12～13 | MCP 复用和 CrewAI 对照实验 |
| V2 / 求职展示版 | Phase 14 | 可部署界面、可复现实验、文档、演示与运行记录 |

阶段号不是重要性的排名。评估、安全边界、数据快照和日志从前期就存在；后期只是将它们系统化。

### Phase 1：项目契约、最小环境与一个离线样本

1. **目标**：建立可启动、可解释的小骨架，并明确系统输入输出。
2. **为什么现在做**：先让“一个研究运行到底是什么”可验证，避免后续围绕模糊需求堆代码。
3. **核心知识**：Agent/Tool/Workflow 的区别；Schema 边界；as_of 与运行上下文。此时先理解，不急着引入框架。
4. **功能**：最小配置、CLI、健康检查、基础日志；读取合成 fixture，校验 `RunContext` 和 `EvidenceRef` 并输出校验结果。
5. **目录变化**：README、pyproject、锁文件、config、cli、最小 api、schemas/common、tests/fixtures、docs/scope 与 learning/phase-01。
6. **验收标准**：无模型 Key、断网也能运行；有时间区的合法样本通过；越过截点的证据被业务校验拒绝；日志有 run_id，敏感配置不进入日志。
7. **常见错误**：一次装齐所有框架；先建几十个空目录；把“校验成功”写成“推荐生成成功”。
8. **面试问题**：为什么从数据契约开始，而不是先写 Agent？
9. **你应能解释**：“Agent 的输入和输出需要可检查的边界，后面的工具、图状态和评估才能共享同一种事实定义。”

### Phase 2：可追溯的数据获取与快照

1. **目标**：获取一个小股票池和指数的历史日线，保存可重复使用的数据快照。
2. **为什么现在做**：没有稳定事实与时间语义，模型表现无法被评价。
3. **核心知识**：数据 provenance、PIT、幂等、事实与推断、历史回填限制。
4. **功能**：先接一个 provider；交易日历、行情标准化、上市状态基础信息、质量检查、快照清单；公告先用有来源与时间的样本。
5. **目录变化**：data、storage、migrations、schemas/market、compose 的 PostgreSQL 服务。
6. **验收标准**：先以约 20 只股票和 1 个指数、约 120 个交易日做接口与存储实验；同次采集不重复入库；单位/缺失/停牌可区分；相同快照重读结果一致。该样本只验证工程，不证明策略。
7. **常见错误**：量的“手/股”、额的“元/千元”混用；用自然日补日线；认为抓取时间等于历史发布时间。
8. **面试问题**：如何证明一条新闻在推荐时已经可见？
9. **你应能解释**：“我保存来源、版本和观察时间；历史回填与真实前向采集分开标记，没有证据就不宣称严格 PIT。”

### Phase 3：确定性基线与可调用能力

1. **目标**：不使用 LLM 也能得到可复现的候选与基础收益标签。
2. **为什么现在做**：后面要测 Agent 的增量价值，必须有可比较的基线。
3. **核心知识**：Tool 契约、纯函数、数值窗口、指标预热、工具与实现解耦。
4. **功能**：先实现 MA、ATR、波动率与简单评分，随后补 MACD/RSI；市场/板块统计、过滤与固定排名；初版收益标签、基础风险硬门槛。
5. **目录变化**：services/indicators、market、sector、screener、review，tools 的输入输出契约，evaluation/labels 与 metrics。
6. **验收标准**：手工可验证的小序列得到预期指标；常数、缺失、零价格被正确处理；相同快照排名一致；未成熟标签保持未知；配置有版本。
7. **常见错误**：把 NaN 当零；向后回填造成未来数据进入特征；先选想要的股票再改评分权重。
8. **面试问题**：为什么让 Agent 调工具计算 ATR，而不直接让模型算？
9. **你应能解释**：“数值算法有固定定义，用代码更准确、便宜、可测试；模型只需要解释已计算的结果。”

### Phase 4：第一个 LangChain Agent

1. **目标**：单只股票的 Evidence Agent 自主选择工具并输出带引用的分析。
2. **为什么现在做**：工具已有可信实现，此时才能分清错误来自数据、工具还是模型判断。
3. **核心知识**：Tool Calling 循环、system prompt、工具消息、Structured Output、上下文与能力差异。
4. **功能**：`create_agent`；少量行情/公告工具；受限工具预算；NewsAnalysis；模型配置注入；调用日志与输出修复上限。增加真实公告来源时先验证权限与时间戳。
5. **目录变化**：llm/models、agents/evidence、prompts、tools/evidence、schemas/analysis 与 evidence、tests/contracts。
6. **验收标准**：能展示真实工具调用；需要原文的案例会取证；无证据时明确未知；不存在的 evidence_id 被拒绝；非法结构有限修复后失败退出；离线 fixture 模式仍可用。
7. **常见错误**：在 Prompt 内贴好全部答案却声称自主取证；把模型解释当证据；期待所有模型的 JSON 行为一致。
8. **面试问题**：普通 LLM 请求与 Agent 的具体区别是什么？
9. **你应能解释**：“这里模型会根据缺失信息选择工具，读取返回值后决定继续查证还是完成，执行过程受到次数和时间限制。”

### Phase 5：显式 State 与基础 LangGraph

1. **目标**：把一条完整研究链路放入可检查的图中，形成 V0。
2. **为什么现在做**：在只有一个 Agent 时学习状态变化，减少并行和循环干扰。
3. **核心知识**：State、Node、Edge、状态增量、图输入输出、内存 checkpoint 与流式进度。
4. **功能**：加载快照 → 筛选 → 单 Agent 研究 → 综合 → 保存草稿；确定性校验节点；记录图进度。
5. **目录变化**：graph/state、nodes、research，research 运行与输出表，tests/graph。
6. **验收标准**：能画出每个节点读写字段；State 不含 DataFrame 全量数据/连接/密钥；断言非法边界被拦截；一次运行可以逐步检查状态变化。
7. **常见错误**：把所有事情写进一个节点；把 State 当随意可变的全局字典；误以为 TypedDict 会自动验证模型输出。
8. **面试问题**：为什么普通函数链还要升级成 LangGraph？
9. **你应能解释**：“V0 中收益主要是显式状态与观测；后续分支、重分析和恢复可以沿同一状态模型扩展。”

### Phase 6：并行研究与候选子图

1. **目标**：多个候选并行研究，技术与新闻分支独立完成并正确汇合。
2. **为什么现在做**：基础状态稳定后再引入并行写入与任务隔离。
3. **核心知识**：fan-out/fan-in、Send、子图、reducer、局部上下文、并发预算。
4. **功能**：候选子图；技术节点与 Evidence Agent 并行；结构化 Candidate 综合；全局限流；历史分支暂时关闭。
5. **目录变化**：graph/candidate、reducers，技术/综合节点，任务状态记录。
6. **验收标准**：用可控测试观察执行重叠；并发结果不覆盖、不跨股票混用；某分支失败仍能形成明确终态；同输入不同完成顺序不改变确定性合并结果。
7. **常见错误**：并行追加导致重复；共享聊天记录污染不同股票；只限制股票并发却忘了每只股票内部还会并发。
8. **面试问题**：如何避免两个 Agent 同时写 State 引起冲突？
9. **你应能解释**：“结果以候选、分支和任务版本为键合并，完成条件由图管理，汇总不依赖返回顺序。”

### Phase 7：Critic 与有界反馈循环

1. **目标**：让审查能改变研究行为，而不只是生成风险段落。
2. **为什么现在做**：有多个来源的判断后，冲突处理才有明确对象。
3. **核心知识**：Conditional Edge、反馈问题、定向重规划、退出条件、循环预算。
4. **功能**：Critic 的四类决定；Router 验证；指定分支补分析；revision；轮次和费用限制；不可解决问题的弃选。
5. **目录变化**：agents/critic、graph/routing、CriticResult、故障与反例评估集。
6. **验收标准**：四条路径都有案例；错配公告能触发重查或拒绝；正常证据不被无理由否决；达到轮数上限必定退出；新报告能说明哪个问题被解决。
7. **常见错误**：无限“再想一想”；所有股票整图重跑；LLM 输出 reject 却仍进入最终名单。
8. **面试问题**：如何证明 Critic 有用而非增加 token？
9. **你应能解释**：“我用注入缺陷与干净案例分别测发现率和误拒率，并比较有无 Critic 时的证据质量、延迟与成本。”

### Phase 8：持久化、恢复与人工审核

1. **目标**：任务跨进程恢复，重要修改留有审核轨迹。
2. **为什么现在做**：图路径已经稳定，可检验中断、重试与副作用之间的关系。
3. **核心知识**：checkpointer、thread_id、interrupt、Command 恢复、幂等、短期状态与长期事实。
4. **功能**：PostgreSQL checkpoint；按运行恢复；人工批准/拒绝/删除候选；重复运行防护；独立日调度入口；有限重试与降级。
5. **目录变化**：graph/checkpoints、jobs/daily_research、审核记录、幂等唯一键与恢复测试。
6. **验收标准**：在分析中或审核前终止进程，重启可继续；重复恢复不重复保存最终报告；修改可审计；关键数据失败不会发布正常结果；不同日期状态隔离。
7. **常见错误**：把内存 saver 当持久化；interrupt 前做不可重复副作用；把 checkpoint 当行情备份。
8. **面试问题**：有 checkpoint 为什么还需要幂等写入？
9. **你应能解释**：“恢复可能重入节点，业务写入还有独立事务边界；唯一键与幂等操作才能避免重复报告。”

### Phase 9：风险、组合与每日复盘闭环——MVP

1. **目标**：输出最多 5 只观察股票、风险等级、合法模拟仓位范围，并自动回填成熟结果。
2. **为什么现在做**：已有稳定研究与恢复能力，适合接入确定性组合决策。
3. **核心知识**：模型判断与执行约束分离、可弃权决策、约束校验、研究与模拟收益区别。
4. **功能**：ATR/波动风险、市场与证据缩减、行业与相关性约束、已有持仓；模拟账本和简单撮合；自动 d1/d3/d5 标签与基础报告。
5. **目录变化**：services/risk、portfolio，paper，schemas/risk 与 portfolio，jobs/review_outcomes，risk 配置。
6. **验收标准**：构造超限、停牌、现金不足、相关性过高与空名单案例；所有合法结果满足硬约束；无法成交有记录；数据成熟后能复盘；演示时注明真实/合成数据。
7. **常见错误**：只限制新买仓位；把 80 分当 80% 胜率；把次日开盘买入与同日卖出直接记为可实现收益；强行凑 5 只。
8. **面试问题**：为什么仓位不交给最聪明的模型？
9. **你应能解释**：“仓位是受资金、风险和交易规则约束的数值决策，模型输出只影响有界输入，最终结果由可测试的约束引擎裁定。”

### Phase 10：历史 RAG 与长期研究记忆

1. **目标**：让历史相似案例补充证据，而不是生成虚假的预测依据。
2. **为什么现在做**：已经有可追溯研究和部分成熟结果，知识库有真实内容。
3. **核心知识**：embedding、chunk、元数据过滤、混合检索、长期 memory、检索质量。
4. **功能**：案例构建；pgvector；时间与市场条件过滤；文本和数值相似度；结果成熟校验；必要时查询改写。
5. **目录变化**：retrieval、tools/history、知识表与向量迁移；可选 agents/historical。
6. **验收标准**：构造未来案例与未成熟结果都不能被检索泄漏；返回来源及相似原因；无匹配可返回不足；检索质量在小型人工标注集上衡量。
7. **常见错误**：把“后来暴涨”写进当时案例摘要；认为相似度是上涨概率；案例不足还展示漂亮收益统计。
8. **面试问题**：为什么已有数据库还需要 RAG？
9. **你应能解释**：“SQL 管准确条件和时点，向量检索补足文本事件的语义相似，两者共同找到可引用的历史案例。”

### Phase 11：系统化评估与消融实验

1. **目标**：回答各项 Agent 能力是否值得其额外成本。
2. **为什么现在做**：已有基线、Critic 和 RAG，可以比较组件贡献；基础检查此前已持续运行。
3. **核心知识**：golden set、rubric、LLM judge 局限、时间划分、消融、校准、实验可复现。
4. **功能**：自动 Agent eval；规则/单 Agent/多 Agent/Critic/RAG 对照；收益与质量分开报告；成本延迟与前向模拟账本。
5. **目录变化**：evaluation/agent_eval、runner，evals/cases、rubrics、experiment_configs，评估协议文档。
6. **验收标准**：同配置可重跑；每项指标有分母和口径；未成熟标签不参与；重叠标签隔离；无证据表明有效的组件不夸大价值。
7. **常见错误**：只展示最好一次运行；让同一模型自评；用测试集反复改 Prompt；把相关股票当独立样本。
8. **面试问题**：你的 Multi-Agent 比单 Agent 好在哪里？
9. **你应能解释**：“我以固定数据、预算和评价集比较质量、成本与失败率，收益效果另外用时间隔离与前向记录评估。”

### Phase 12：MCP 能力复用

1. **目标**：让项目的少量只读能力可被其他 MCP 客户端使用。
2. **为什么现在做**：Tools 已稳定，此时再处理跨进程协议更容易识别新增价值。
3. **核心知识**：MCP host/client/server、工具发现、JSON Schema、传输、鉴权与边界。
4. **功能**：先暴露读取冻结快照、获取证据、查询历史案例三个工具；本地传输先跑通；远程访问另行设计鉴权。
5. **目录变化**：mcp/server、协议契约测试、工具复用文档。
6. **验收标准**：独立客户端发现并调用；输出与直接 Service 调用一致；截点、标的范围与超时约束不被绕过；无密钥进入结果。
7. **常见错误**：认为 Tool Calling 等于 MCP；为了 MCP 把所有内部函数拆成服务；暴露任意 SQL。
8. **面试问题**：项目原本有 Tools，MCP 增加了什么？
9. **你应能解释**：“业务能力不变，MCP 提供跨客户端的发现和调用协议；它不负责保证答案正确，也不代替工作流。”

MCP 采用 host/client/server 架构，可暴露工具、资源等能力；本项目先只做最小的工具复用边界。[MCP 官方架构说明](https://modelcontextprotocol.io/specification/2025-06-18/architecture)

### Phase 13：CrewAI 对照实验

1. **目标**：亲自比较同一任务在两个框架中的表达方式。
2. **为什么现在做**：先有明确的问题与测量工具，避免把框架熟悉度差异误判为能力差异。
3. **核心知识**：Agent/Task/Crew、Flow、角色协作与显式图控制的权衡。
4. **功能**：只复现“证据研究 → 综合 → 审查”简化任务；共用 Service、Schema、样本与模型配置；需要时用 CrewAI Flow 表达分支。
5. **目录变化**：仅 experiments/crewai 及比较文档；实验依赖隔离，主流程不导入 CrewAI。
6. **验收标准**：同一任务契约、模型与近似预算下运行；比较接入成本、调试、状态可见性、恢复、质量、耗时和费用；框架特性主张附版本。
7. **常见错误**：一个版本不给工具，一个给全部证据；只比较代码行数；声称 CrewAI 无状态或无法路由。
8. **面试问题**：为什么主系统最终选 LangGraph？
9. **你应能解释**：“这个系统需要明确控制每个候选的分支、循环和恢复，我更容易用图表达；CrewAI 的角色任务组织在另一些协作任务上更直接，结论来自具体实验。”

### Phase 14：Web、部署与求职交付

1. **目标**：让他人能独立运行、查看和理解项目。
2. **为什么现在做**：业务状态、审核和评估结果已稳定，界面可以真实反映它们。
3. **核心知识**：异步任务 API、进度事件、应用可观测性、发布配置、可复现实验。
4. **功能**：提交/查看/恢复研究任务；候选与证据详情；人工审核；模拟与评估视图；Worker；按需要加入 Redis；Docker Compose、CI 和演示数据。
5. **目录变化**：完整 api/routes、web、jobs/worker、部署文件、CI、README、架构决策与演示资料。
6. **验收标准**：清洁环境按 README 可运行离线演示；长任务不阻塞 HTTP；重启后状态仍在；页面能区分失败/降级/未知；权限保护审核入口；真实运行有可核验账本。
7. **常见错误**：界面很漂亮但没有冻结输入；启动多个 Web Worker 重复调度；在线模型故障导致整个演示不可用。
8. **面试问题**：从 Notebook Demo 到可用 Agent 应用，你补了什么？
9. **你应能解释**：“我补全了数据契约、任务状态、失败恢复、证据追踪、人工审核和独立评估，演示只是这些能力的入口。”

## 11. MVP、后置功能与最大的 10 个风险

### MVP 必须包含

- 有范围、有时间截点的日线和市场数据；可核验的新闻/公告样本与可用真实来源。
- 确定性特征、候选筛选和纯规则基线。
- 自主 Evidence Agent、综合节点、Critic 以及有界反馈。
- 结构化输出、证据引用、预算、失败状态、运行日志。
- 持久化与基本审核能力；CLI 日调度即可，不必先有完整 UI。
- 风险硬约束、最多 5 只名单、模拟仓位和成熟收益回填。
- 基础工具、Schema、时间截点、风险与图路径检查。

### 后置功能

历史语义 RAG、复杂检索 Agent、MCP、CrewAI 对照、完整 Web 界面、扩展板块覆盖、多提供方自动切换、完整财务/资金流、多用户权限、复杂组合优化与盘中数据。

不在当前路线内的功能：真实自动交易、强化学习交易策略、模型微调、Kubernetes、每个 Agent 一个微服务。这些需要独立价值论证。

### 最大的 10 个技术风险

| # | 风险 | 具体应对与可观察信号 |
|---|---|---|
| 1 | 数据源权限、稳定性与历史覆盖不够 | 小样本验收、缓存、来源/许可记录、离线模式；监控覆盖率与失败率 |
| 2 | Look-ahead Bias 与模型历史知识污染 | 冻结截点、结果成熟约束、历史重建标识；优先积累前向纸面结果 |
| 3 | 幸存者偏差、复权与字段口径错误 | 历史股票池、状态版本、公司行动与单位校验；缺数据就限制结论范围 |
| 4 | 事实幻觉或文档 Prompt Injection | 逐项证据、实体/时间校验、只读工具、内容与指令隔离；统计无支持结论 |
| 5 | 多 Agent 放大同源偏差 | 不用“投票人数”当置信度；相同模型/上游来源显式记录；用单 Agent 消融 |
| 6 | 无限循环、工具风暴与成本失控 | 候选数、轮次、并发、调用与费用上限；预算耗尽有明确弃权状态 |
| 7 | 并发状态冲突、重试后重复副作用 | 任务 ID、版本 reducer、幂等写入、checkpoint 恢复与故障注入 |
| 8 | 模型 confidence 造成不合理仓位，模拟成交过于乐观 | 不校准不称概率；风险代码裁决；撮合/现金/交易限制与保守情景 |
| 9 | 指标设计或反复调参造成自我欺骗 | 固定口径、时间切分、最终测试集隔离、前向记录、质量/收益分开报告 |
| 10 | 框架与模型兼容漂移、过度工程化压垮进度 | 锁版本、小型契约测试、单一主框架、按阶段引入依赖；每阶段能独立验收 |

## 12. 如何包装成高质量求职项目

重点展示可验证的工程能力：

1. **一分钟看懂的 README**：项目问题、能力边界、架构图、离线运行方法、真实报告示例与数据限制。
2. **五分钟演示**：运行一次研究 → 展示工具调用和证据 → Critic 找出一个问题 → 定向补查 → 在审核点暂停 → 恢复 → 查看风险约束和复盘。
3. **可核验实验报告**：比较规则基线、单 Agent 与多 Agent；展示质量、成本、延迟和失败率，列出统计口径与样本数。
4. **三到五份 ADR**：为什么不全 Agent 化；为什么 LangGraph；为什么 pgvector；为什么冻结数据；为什么 confidence 不直接决定仓位。
5. **故障演示**：源超时、无证据、非法结构、循环超预算、进程重启与重复调度至少选几个展示。
6. **个人学习记录**：每阶段用自己的话画数据流，解释一个失败案例与一次设计调整。面试时能从实现中找到证据。

简历可使用这种表述，完成后再填真实数据：

> 设计并实现基于 LangGraph 的 A 股研究 Agent 系统，支持结构化证据分析、并行候选研究、Critic 定向反馈、持久化恢复与人工审核；以确定性风险引擎生成模拟组合，并通过时间隔离评估比较规则、单 Agent 与多 Agent 的质量和成本。

只有实际测量过，才增加“降低 X%”“提升 Y%”“连续运行 N 日”等数字。不要把回测收益写成真实投资业绩，也不要声称模型内部推理完全可见；展示的是工具轨迹、结构化判断和证据链。

## 13. 第一阶段具体怎么做

下一次开发只做 Phase 1，把任务控制在一个离线闭环：

**第一个学习单元：先解释边界。** 用一个虚构股票案例，区分采集服务、Tool、Agent、图节点；你先说明“盘后哪些信息不能用于当天决策”，再确定 `as_of`。

**第二个学习单元：确定最小契约。** 一起画出 `RunContext`、`EvidenceRef`、`DataQualityIssue` 的字段。只实现这三类必要结构与截点校验，不提前实现全部 StockAnalysis/RiskAssessment。

**第三个学习单元：建立最小环境。** Python 3.12、依赖锁、Pydantic、基本 FastAPI 健康检查、CLI、配置和日志。此阶段不需要模型 Key、数据库或真实股票接口。

**第四个学习单元：跑通与解释。** 一个合成样本通过；一条晚于截点的证据被拒绝；缺失来源或非法时间的样本报出清晰错误。CLI 输出的是“研究输入验证结果”，不伪装成 Agent 推荐。

**第五个学习单元：Review。** 你用自己的话解释输入、数据流和失败情况，再决定是否进入 Phase 2。

Phase 1 的初始目录预计只有：

```text
stockpilot-ai/
├── README.md
├── pyproject.toml
├── uv.lock
├── .env.example
├── .gitignore
├── src/stockpilot/
│   ├── __init__.py
│   ├── config.py
│   ├── cli.py
│   ├── logging.py
│   ├── schemas/common.py
│   └── api/main.py
├── tests/
│   ├── fixtures/research_input.json
│   └── unit/test_input_contract.py
└── docs/
    ├── scope.md
    └── learning/phase-01.md
```

首阶段交付不是股票推荐，而是一个你可以解释并验证的运行起点。适合你亲手完成的部分：先写合法/非法样本、说明字段含义、预测校验结果；我负责讲概念、帮助实现和 Review，避免变成复制整套项目。

每阶段结束统一回答：现在系统能做什么；哪些是确定性代码；哪些是真正的 Agent；LLM 在哪里参与；数据如何流动；State 怎样变化（尚未引入就明确说明）；已验证什么和还有什么限制；下一阶段的必要性；如何向面试官解释。

**接下来我们只做 Phase 1。理解并确认当前阶段后，再进入下一阶段。**
