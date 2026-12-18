# Phase 1：项目契约、最小环境与离线样本

状态：实现、自动验证与引导式学习 Review 已完成；用户于 2026-09-15 确认继续 Phase 2。本文是 Phase 1 的**唯一规格**，包含目标、学习顺序、最小契约、初始目录、实施清单与验收标准。

原先分散在 `docs/architecture-roadmap.md` 第 13 节的重复内容已合并到本文，第 13 节改为指向本文。两份说明不一致时，以本文为准。

## 目标

建立一个可解释、可验证的离线起点：读取合成研究输入，校验结构、来源和时间截点，输出验证结果。

本阶段把以下边界变成可执行的检查：**只有截至 `as_of`（包含该时刻）已发布且系统已观察到的证据版本，才允许进入研究输入。** 同时校验来源字段、标的关联与基础日期关系。

## 为什么现在做

先让“一个研究运行到底是什么”可验证，避免后续围绕模糊需求堆代码。工具的输入输出、图状态和评估，都需要共享同一套事实定义（字段含义 + 时间语义 + 失败表示）。此时先理解概念，不引入框架。

## 学习顺序

1. **先解释边界。** 用一个虚构股票案例，区分采集 Service、Tool、Agent、图节点；你先说明“盘后哪些信息不能用于当天决策”，再确定 `as_of` 语义。
2. **确定最小契约。** 一起画出 `RunContext`、`EvidenceRef`、`DataQualityIssue` 的字段。只实现这三类必要结构，不提前实现 `StockAnalysis` / `RiskAssessment`。
3. **建立最小环境。** Python 3.12、依赖锁、Pydantic、基础 FastAPI 健康检查、CLI、配置和日志。此阶段不需要模型 Key、数据库或真实股票接口。
4. **跑通与解释。** 合法样本通过；一条晚于截点的证据被拒绝；缺失来源、无时区或非法时间的样本报出清晰错误。运行合法与非法样本，逐条解释校验结果。
5. **Review。** 你用自己的话解释输入、数据流和失败情况，再决定是否进入 Phase 2。

## 最小契约（本阶段范围）

| Schema | 关键字段 | 本阶段约定 |
|---|---|---|
| `RunContext` | run_id、as_of、trade_date、next_trade_date、symbols、universe_version、snapshot_id、strategy_version | 运行 ID 使用 UUID；symbols 声明本次研究的目标股票 |
| `EvidenceRef` | evidence_id、source、source_url、symbols、published_at、first_observed_at、content_hash、excerpt | 证据可关联多个股票；两个时间都需要带时区 |
| `DataQualityIssue` | issue_id、field、severity、category、code、message、evidence_id、source、first_observed_at | 一个明确问题；不可用的来源/观察时间等上下文字段为 null |

以上实现了对话中认可的最小方案，字段可以在本阶段 Review 时继续修正。`ResearchInput` 只是包含 `context` 和 `evidence` 的 TypedDict 输入信封，由 Pydantic `TypeAdapter` 真正执行校验；未增加股票分析或风控结构。

### 字段语义与检查顺序

1. **结构校验**：JSON 必须包含 context 和至少一条 evidence；目标与证据 symbols 均为非空字符串列表。来源、摘要、各版本/标识不能为空，来源 URL 必须为 HTTP(S)，content_hash 必须为 64 位小写十六进制 SHA-256 格式。未知字段拒绝，日期使用 ISO 日期，时间使用带时区 ISO 时间，数字时间戳拒绝。
2. **业务校验**：仅结构全部通过后执行。每条证据的 `published_at ≤ first_observed_at ≤ as_of`；逐项报告两个时间是否越过截点。trade_date 等于截点的北京时间日期，next_trade_date 晚于 trade_date。每条证据至少关联一个目标股票，同批证据 ID 不得重复。
3. **返回结果**：有错误则整份输入失败，保留所有本轮发现的问题，不静默删除证据。只支持 severity=error；warning 和部分通过留待有实际需求时定义。category 区分 structure、business、io；结构失败时不运行后续业务检查。

`issue_id` 在单次结果内以 issue-1 等编号定位；`field` 使用 evidence.0.first_observed_at 等路径。结构失败时不复制未经校验的来源或观察时间；run_id 能单独解析为 UUID 时仍保留，否则输出 null。日志只保存时间、事件名、run_id、状态与问题数，不输出原始输入或环境变量。

next_trade_date 由输入提供，当前只检查先后关系，不查询交易日历；symbols 是明确字符串匹配，不检查真实证券代码。source_url 只校验格式、不访问网页；content_hash 只校验格式，尚未取得全文来核验哈希，也不能证明来源真实或内容支持结论。快照和版本当前是引用字段，真正的快照冻结在 Phase 2 实现。

## 实施清单

- [x] 固定 Python 3.12，建立 pyproject.toml 与依赖锁文件。
- [x] 加入 Pydantic、基础 FastAPI 和必要开发工具。
- [x] 定义运行 ID、带时区截点、证据来源与观察时间等最小字段。
- [x] 确定 `DataQualityIssue` 的最小字段与严重级别语义。
- [x] 明确结构校验（Pydantic 类型/必填）与跨字段业务校验（不得晚于截点、标的一致）的区别。
- [x] 实现离线输入验证 CLI。
- [x] 实现健康检查入口与基础日志（含 run_id，不含敏感配置）。
- [x] 编写合成输入 `tests/fixtures/research_input.json` 与关键边界测试。
- [x] 完成引导式 Review：用户实测时间越界和缺时区两条路径，理解实际校验调用；字段、数据流与真实性限制已共同复核，详情见 Review 记录。

## 初始目录

仓库已扁平化：Git 根即项目根 `stockpilot-ai/`，不再有同名嵌套层。

```text
stockpilot-ai/
├── README.md
├── AGENTS.md
├── .gitignore
├── .gitattributes
├── pyproject.toml
├── uv.lock
├── .env.example
├── src/stockpilot/
│   ├── __init__.py
│   ├── config.py
│   ├── cli.py
│   ├── logging.py
│   ├── validation.py
│   ├── schemas/common.py
│   └── api/main.py
├── tests/
│   ├── fixtures/research_input.json
│   ├── fixtures/research_input_late.json
│   └── unit/  # 输入契约、CLI 和健康检查测试
└── docs/
    ├── requirements.md
    ├── architecture-roadmap.md
    └── phase-01.md
```

原有：README.md、AGENTS.md、.gitignore、.gitattributes、需求/架构/阶段规格。
本阶段新增：pyproject.toml、uv.lock、.python-version、.env.example、src/、tests/ 与阶段 Review 记录。实际检查逻辑放在 validation.py，避免 CLI 同时负责参数处理和全部业务规则。

## 验收标准

- 无模型 Key、无数据库、断网也能完成离线验证。
- 合法样本通过；晚于截点的证据被明确拒绝。
- 缺失必要来源、非法时间与无时区时间得到清晰错误。
- 结构校验失败与业务校验失败在输出中可区分。
- 日志包含 run_id，不输出敏感配置。
- CLI 不把输入验证成功描述为推荐生成成功。
- 用户能解释字段用途、验证顺序、失败原因，以及为什么暂时无需 Agent。

## 本阶段不做

真实行情、数据库、LangChain Agent、LangGraph、RAG、风险仓位与完整 UI，以及 Docker、Redis、Vector DB。全部在后续阶段逐项引入。

## 常见错误

- 一次装齐所有框架。
- 先建几十个空目录。
- 把“校验成功”写成“推荐生成成功”。
- 把 TypedDict 或类型提示当成运行时校验。
- 允许无时区时间通过校验：盘后 20:30 属于哪个时区必须显式。

## Review 与面试表达

学习记录与验证结果见 [Phase 1 Review](phase-01-review.md)。引导式 Review 已通过，用户已确认继续 [Phase 2](phase-02.md)。

回答：现在系统能做什么；哪些逻辑是确定性的；为何 LLM 尚未参与；数据怎样流动；验证覆盖了哪些边界；Phase 2 为什么需要真实数据与快照。

面试问题：“为什么不先写一个选股 Agent？”

应能用自己的话解释：“先明确可检查的输入边界和时间语义，工具、图状态与评估才有共同的事实定义。”

## 下一步门禁

完成以上清单并 Review 通过后，经你确认再进入 Phase 2。本文档是 Phase 1 的唯一验收依据。

## 实现参考

本阶段核实了 Pydantic 的 [日期/时间类型](https://docs.pydantic.dev/latest/api/standard_library_types/)、[TypeAdapter](https://docs.pydantic.dev/latest/api/type_adapter/) 与 [配置](https://docs.pydantic.dev/latest/api/config/)，使用带时区类型、严格 JSON 校验与禁止未知字段。依赖按 [uv 锁定与同步说明](https://docs.astral.sh/uv/concepts/projects/sync/) 写入 uv.lock。健康检查测试使用 HTTPX 官方支持的 [ASGITransport](https://www.python-httpx.org/advanced/transports/#asgi-transport)，直接调用应用，无需启动网络服务。
