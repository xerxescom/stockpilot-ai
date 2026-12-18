# StockPilot AI（V0 公开版 · Phase 1–5）

面向 A 股的、**证据可追溯、时间截点防泄漏、确定性计算与 Agent 解耦**的盘后研究系统。

> **为什么做这个项目**：拒绝“PDF 问答 / 天气查询套壳 Demo”。本项目把金融研究拆分为确定性数值层（Python 纯函数计算指标与规则筛查）和受约束取证层（LangGraph 显式状态流转 + Pydantic 双重校验 + 有界工具循环 + 20 样本离线 Eval）。

## 核心工程卖点

1. **职责边界清晰**：MA5/MA20、ATR14、波动率、市场宽度、规则评分与 `d1/d3/d5` 观察标签全部由确定性 Python 纯函数完成；Agent 仅负责公告取证、多工具串联、冲突识别与带 `evidence_id` 的可追溯解释。
2. **时间截点防数据泄漏（PIT 纪律）**：严格区分 `trade_date`、`published_at`、`first_observed_at` 与 `as_of`。运行上下文强注入截点与允许标的，模型无权扩大时间窗口或跨股票查询；未来发布或“次日首次观察”公告在工具层与校验层双拦截。
3. **Pydantic 双重校验 + 有界修复与失败降级**：Agent 输出依次经过 Pydantic (`extra="forbid"`) 结构校验与业务规则校验（核查 `evidence_id` 存在性、标的归属与时间截点）；异常时反馈具体错误码并有限重试（最多 2 次），超限或模型超时自动降级为 `degraded`，绝不伪造结论。
4. **LangGraph 显式状态流转**：`load_snapshot → deterministic_screen → research_candidates → validate_and_synthesize → emit_report`，状态精简可观测，完整覆盖正常完成、空名单（宁缺毋滥）与快照损坏失败三条终态路径。
5. **20 样本离线可复现 Eval 评测集**：零 LLM 自评循环，确定性 Grader 自动输出工具调用成功率、证据引用准确率、首轮/修复后格式合规率、PIT 防泄漏拦截率与异常降级合规率。

## 系统架构

```mermaid
flowchart TD
    CLI["CLI: stockpilot research / baseline / eval"] --> N1["Node 1: load_snapshot\n冻结快照 SHA-256 完整性校验"]
    N1 --> G1{"关键数据可用？"}
    G1 -- 否 --> FAIL["Node: record_failure\n中止并输出结构化失败报告"]
    G1 -- 是 --> N2["Node 2: deterministic_screen\nMA/ATR/波动率 + 规则过滤与排名"]
    N2 --> G2{"入选候选 > 0？"}
    G2 -- 否 --> N5["Node 5: emit_report\n空名单与剔除原因码"]
    G2 -- 是 --> N3["Node 3: research_candidates\nEvidence Agent 串行研究 ≤3 只"]
    N3 --> TOOLS["受约束只读 Tools（强注入 as_of / snapshot_id）\nget_stock_bars / get_stock_indicators\nsearch_announcements / get_evidence_detail"]
    TOOLS --> N3
    N3 --> N4["Node 4: validate_and_synthesize\nPydantic + 业务规则双重校验\n有限修复 / 失败降级"]
    N4 --> N5
    N5 --> OUT["report.json + report.md + SQLAlchemy 账本"]
```

## 3 条命令离线一键复现（零 Key / 零网络 / 零 Docker）

在项目根目录使用 `uv`（Python 3.12）：

```powershell
uv sync --locked

# 1. 运行 V0 离线盘后研究（生成 JSON + Markdown 证据报告）
uv run --locked --offline stockpilot research `
  --snapshot tests/fixtures/v0_snapshot `
  --as-of 2026-08-20T20:30:00+08:00 `
  --mode offline-demo `
  --output artifacts/v0_demo

# 2. 查看确定性规则基线与 d1/d3/d5 观察标签对照
uv run --locked --offline stockpilot baseline `
  --snapshot tests/fixtures/v0_snapshot `
  --as-of 2026-08-20T20:30:00+08:00

# 3. 运行 20 样本离线 Eval 评测集
uv run --locked --offline stockpilot eval `
  --suite evals/cases/v0_eval_20.json `
  --output artifacts/v0_eval_report.json
```

全量测试与代码质量校验：

```powershell
uv run --locked --offline pytest -q
uv run --locked --offline ruff check src tests scripts
uv run --locked --offline ruff format --check src tests scripts
```

Phase 1 输入契约校验与 Phase 2 单股票在线采集实验同样保留兼容：

```powershell
uv run --locked --offline stockpilot validate tests/fixtures/research_input.json
uv run --locked --offline stockpilot validate tests/fixtures/research_input_late.json
uv run --locked --offline stockpilot fetch-daily examples/daily_bars_request.json
```

## 持久化 Checkpointer 与人工审核（HITL）离线演示

工作流支持通过 `--checkpoint-db` 接入 SQLite 持久化 Checkpointer 实现跨进程断点续跑，并可通过 `--require-review` 在生成最终报告前触发 LangGraph `interrupt` 等待人工审核：

```powershell
# 1. 启动研究并在人工审核节点挂起（此时不写入报告文件与账本）
uv run --locked --offline stockpilot research `
  --snapshot tests/fixtures/v0_snapshot `
  --as-of 2026-08-20T20:30:00+08:00 `
  --mode offline-demo `
  --thread-id demo-hitl-01 `
  --checkpoint-db artifacts/checkpoints.sqlite `
  --require-review `
  --output artifacts/v0_hitl_demo

# 2. 从 SQLite 检查点恢复并提交审核决策（approve / drop_symbols / reject）
uv run --locked --offline stockpilot resume `
  --thread-id demo-hitl-01 `
  --checkpoint-db artifacts/checkpoints.sqlite `
  --decision approve `
  --reviewer analyst `
  --note "核验通过，允许发布报告"
```

## 20 样本离线 Eval 实测指标（`stockpilot-v0-eval-20`）

评测集包含 5 条正常多工具串联、4 条 PIT 防泄漏、3 条无证据拒答、3 条冲突/错配检测、3 条格式修复与超时降级、2 条图工作流边界终态（共 20 条固定样本，使用确定性模拟模型 `FakeResearchChatModel` 驱动真实工具与状态图）：

| 评测指标 | 通过 / 总数 | 实测结果 |
| --- | --- | --- |
| 总样本通过率 (Overall Pass) | 20 / 20 | 100.0% |
| 工具调用成功率 (Tool Call) | 19 / 19 | 100.0% |
| 证据引用准确率 (Citation) | 8 / 8 | 100.0% |
| 格式首轮合规率 (First-Pass) | 13 / 14 | 92.9% |
| 格式修复后合规率 (Final) | 14 / 14 | 100.0% |
| 时间截点防泄漏率 (PIT Block) | 4 / 4 | 100.0% |
| 异常与失败降级合规率 (Degrade) | 5 / 5 | 100.0% |

## 切换真实模型（Live 模式，可选）

配置 `DEEPSEEK_API_KEY` 或本地 Ollama（`OLLAMA_BASE_URL` / `OLLAMA_MODEL`）后，可将 `--mode` 设为 `live`：

```powershell
$env:DEEPSEEK_API_KEY = "your-key"
uv run --locked --offline stockpilot research `
  --snapshot tests/fixtures/v0_snapshot `
  --as-of 2026-08-20T20:30:00+08:00 `
  --mode live --provider deepseek --model deepseek-chat `
  --output artifacts/v0_live
```

## 诚实边界与当前限制（V0）

- **离线演示快照属性**：`tests/fixtures/v0_snapshot/` 为可分发的脱敏合成快照，仅用于验证时间截点、确定性规则、工具调用、校验降级与图状态流转，不代表真实历史收益率。
- **尚未包含的能力（留待 Phase 6–9）**：并行候选子图、Critic 定向重分析循环、PostgreSQL 多 Worker 生产检查点（当前提供 SQLite 持久化 Checkpointer 与最小 HITL `interrupt` 路径）以及带真实撮合规则的模拟仓位账本。
- **置信度语义**：报告中的 `confidence` 附带 `confidence_kind="uncalibrated_evidence"`，仅代表基于当前可见证据的把握度，不视为上涨概率。
- **在线公告覆盖限制**：见 [公告来源核验记录](docs/phase-02-announcement-check.md) 与 [V0 交付说明](docs/v0-delivery-report.md)。
