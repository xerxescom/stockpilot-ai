# StockPilot AI

面向 A 股的、证据可追溯的盘后研究与模拟组合 Agent 项目。

本项目同时服务于两个目标：构建可运行、可持续迭代的应用；通过分阶段开发真正理解 AI Agent 工程。

## 当前状态

**Phase 1：离线输入验证器已实现，44 项测试通过，待用户完成学习 Review。** 当前可校验研究输入、报告结构/业务错误并提供健康检查；尚无选股、Agent 或模拟交易能力。完成本阶段 Review 并经用户确认后再继续。

计划生成下一交易日最多 5 只重点观察股票，附证据、风险评级、置信度说明与模拟仓位范围，并在结果成熟后自动复盘。证据不足时可以少选或不选。

## 阅读顺序

1. [原始需求](docs/requirements.md)：项目目标、背景与学习要求。
2. [架构与分阶段学习路线](docs/architecture-roadmap.md)：技术选择、职责边界、工作流、核心 Phase 1–9 与可选扩展 Phase 10–14。
3. [Phase 1 唯一规格](docs/phase-01.md)：下一阶段的目标、契约、目录与验收标准（架构文档第 13 节只指向这里）。
4. [协作约定](AGENTS.md)：后续 AI 辅助开发需要遵循的方式。

## 核心设计原则

- 确定性计算使用 Python：指标、筛选、排名、风险、仓位与收益复盘。
- Agent 负责证据理解、补充取证、冲突检查和解释；不是每个节点都需要 Agent。
- 每次研究绑定时间截点、数据快照和版本，避免未来数据进入决策。
- 结构化输出通过 Schema 与业务规则双重校验，重要判断引用证据。
- 置信度初期只表示证据把握，不视为上涨概率。
- 主系统使用 LangChain + LangGraph；CrewAI 仅在后期独立实验中比较。
- 学习阶段保持实现清晰，每阶段先解释、后实现、再 Review。

## 计划技术栈

Python 3.12、Pydantic、FastAPI、LangChain、LangGraph、PostgreSQL、Pandas/NumPy、Docker Compose。后期按需加入 pgvector、Redis、MCP 和 Web 界面。依赖在进入相应阶段时验证并锁定。

## 路线概览

| 阶段 | 交付 |
|---|---|
| 1 | 最小环境、输入契约、离线样本 |
| 2–3 | 小股票池行情与快照、公告来源验证、必要指标与规则基线 |
| 4–5 | 首个 Agent 与基础质量评估、LangGraph；正式交付 CLI 研究 V0 |
| 6–8 | 并行研究、Critic 循环、持久化与人工审核 |
| 9 | 风险与模拟组合、基础自动复盘，形成 MVP |
| 10、11（可选） | 历史 RAG、系统化评估；评估不依赖先做 RAG |
| 12、13（可选） | MCP 能力复用、CrewAI 对照，分别按需选择 |
| 14（可选） | Web 与部署增强；V0 后可先做只读报告页 |

**Phase 5 是第一次可独立展示的正式交付，Phase 9 是研究与模拟组合闭环 MVP。** V0 包含证据报告、离线演示和基础质量记录，尚不包含模拟仓位、Critic 或跨进程恢复；真实来源受限与模拟模型响应均需明确标注。无需完成全部扩展才用于求职展示。

Phase 2–5 已细化范围和停止条件；Phase 6–9 保留依赖与关键边界，具体实现随前一阶段 Review 细化。Phase 10–14 的编号不代表必经顺序，按前置能力与用户选择启动。基础评估、运行文档和限制说明随功能交付。

## 使用边界

用于研究、模拟盘与技术学习；当前范围不包含真实自动交易。收益效果需要独立、诚实地评估。仓库不包含模型凭据、账户令牌或真实交易账户数据。

## 运行 Phase 1

在项目根目录使用 PowerShell。先安装 uv；第一次同步可能需要联网取得 Python 3.12 和依赖，后续验证本身无需网络、模型 Key 或数据库：

```powershell
uv sync --locked
uv run --locked --offline stockpilot validate tests/fixtures/research_input.json
uv run --locked --offline stockpilot validate tests/fixtures/research_input_late.json
```

合法样本退出码为 0；晚观察样本退出码为 1，返回 `business / EVIDENCE_AFTER_AS_OF`。文件读取或配置错误退出码为 2。stdout 是 UTF-8 JSON 结果，中文直接显示；stderr 是包含 run_id 的简短 JSON 日志。可通过 `ConvertFrom-Json` 单独查看问题列表：

```powershell
uv run --locked --offline stockpilot validate tests/fixtures/research_input_late.json | ConvertFrom-Json | Select-Object -ExpandProperty issues
```

两个样本均为虚构数据，`example.invalid` 不会被请求。晚观察样本保持同一合成公告内容，将首次观察时间改为次日，对应讨论中的 C 类情况。

检查代码与健康入口：

```powershell
uv run --locked --offline pytest -q
uv run --locked --offline ruff check src tests
uv run --locked --offline ruff format --check src tests
uv run --locked --offline uvicorn stockpilot.api.main:app --host 127.0.0.1 --port 8000
```

服务启动后，请求 `http://127.0.0.1:8000/health`；此入口只说明服务存活及当前阶段能力。`STOCKPILOT_LOG_LEVEL` 默认 INFO；`.env.example` 是配置参考，当前直接读取进程环境变量，不自动加载 `.env`。完整字段语义与限制见 [Phase 1 规格](docs/phase-01.md)，学习与验证记录见 [Phase 1 Review](docs/phase-01-review.md)。

## 接下来

**完成 Phase 1 Review：解释合法与非法样本的数据流、错误分类和限制；经用户确认后再进入 Phase 2。**
