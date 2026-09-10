# Phase 1：项目契约、最小环境与离线样本

状态：待开始。本文是 Phase 1 的**唯一规格**，包含目标、学习顺序、最小契约、初始目录、实施清单与验收标准。

原先分散在 `docs/architecture-roadmap.md` 第 13 节的重复内容已合并到本文，第 13 节改为指向本文。两份说明不一致时，以本文为准。

## 目标

建立一个可解释、可验证的离线起点：读取合成研究输入，校验结构、来源和时间截点，输出验证结果。

本阶段只把一条边界变成可执行的检查：**只有 `as_of` 之前实际可见的信息，才允许进入研究输入。**

## 为什么现在做

先让“一个研究运行到底是什么”可验证，避免后续围绕模糊需求堆代码。工具的输入输出、图状态和评估，都需要共享同一套事实定义（字段含义 + 时间语义 + 失败表示）。此时先理解概念，不引入框架。

## 学习顺序

1. **先解释边界。** 用一个虚构股票案例，区分采集 Service、Tool、Agent、图节点；你先说明“盘后哪些信息不能用于当天决策”，再确定 `as_of` 语义。
2. **确定最小契约。** 一起画出 `RunContext`、`EvidenceRef`、`DataQualityIssue` 的字段。只实现这三类必要结构，不提前实现 `StockAnalysis` / `RiskAssessment`。
3. **建立最小环境。** Python 3.12、依赖锁、Pydantic、基础 FastAPI 健康检查、CLI、配置和日志。此阶段不需要模型 Key、数据库或真实股票接口。
4. **跑通与解释。** 合法样本通过；一条晚于截点的证据被拒绝；缺失来源、无时区或非法时间的样本报出清晰错误。运行合法与非法样本，逐条解释校验结果。
5. **Review。** 你用自己的话解释输入、数据流和失败情况，再决定是否进入 Phase 2。

## 最小契约（本阶段范围）

| Schema | 关键字段 | 状态 |
|---|---|---|
| `RunContext` | run_id、as_of、trade_date、next_trade_date、universe_version、snapshot_id、strategy_version | 字段在第 2 个学习单元与你共同确认 |
| `EvidenceRef` | evidence_id、source、source_url、published_at、first_observed_at、content_hash、excerpt | 同上 |
| `DataQualityIssue` | 至少需要：issue 标识、指向的字段或标的、严重级别、原因代码、来源与观察时间 | 草案，字段待确认 |

`DataQualityIssue` 此前只在路线图中被提出、没有字段定义；上面的草案是本阶段需要补齐的内容。

## 实施清单

- [ ] 固定 Python 3.12，建立 pyproject.toml 与依赖锁文件。
- [ ] 加入 Pydantic、基础 FastAPI 和必要开发工具。
- [ ] 定义运行 ID、带时区截点、证据来源与观察时间等最小字段。
- [ ] 确定 `DataQualityIssue` 的最小字段与严重级别语义。
- [ ] 明确结构校验（Pydantic 类型/必填）与跨字段业务校验（不得晚于截点、标的一致）的区别。
- [ ] 实现离线输入验证 CLI。
- [ ] 实现健康检查入口与基础日志（含 run_id，不含敏感配置）。
- [ ] 编写合成输入 `tests/fixtures/research_input.json` 与关键边界测试。
- [ ] 记录用户对概念、数据流和失败情况的解释。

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
│   ├── schemas/common.py
│   └── api/main.py
├── tests/
│   ├── fixtures/research_input.json
│   └── unit/test_input_contract.py
└── docs/
    ├── requirements.md
    ├── architecture-roadmap.md
    └── phase-01.md
```

已存在：README.md、AGENTS.md、.gitignore、.gitattributes、docs 下三份文档。
本阶段新增：pyproject.toml、uv.lock、.env.example、src/、tests/。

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

回答：现在系统能做什么；哪些逻辑是确定性的；为何 LLM 尚未参与；数据怎样流动；验证覆盖了哪些边界；Phase 2 为什么需要真实数据与快照。

面试问题：“为什么不先写一个选股 Agent？”

应能用自己的话解释：“先明确可检查的输入边界和时间语义，工具、图状态与评估才有共同的事实定义。”

## 下一步门禁

完成以上清单并 Review 通过后，经你确认再进入 Phase 2。本文档是 Phase 1 的唯一验收依据。
