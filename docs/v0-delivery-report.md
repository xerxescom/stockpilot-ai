# StockPilot AI V0（Phase 1–5）交付说明与面试复盘

## 1. 交付范围总结

本次推进完成了 `stockpilot-ai` 从 **Phase 2 第一单元** 至 **Phase 5（V0 首次公开交付）** 及 **20 样本离线 Eval 评测集** 的全部工程目标：

| 阶段 | 核心产出 | 关键文件 |
| --- | --- | --- |
| Phase 1（既有） | 离线输入契约与时间截点校验 | `schemas/common.py`, `validation.py` |
| Phase 2（补全） | 冻结快照 SHA-256 校验、交易日历、PIT 公告过滤、SQLAlchemy 账本、合成冻结快照 | `data/snapshots.py`, `data/calendar.py`, `data/announcements.py`, `storage/db.py`, `tests/fixtures/v0_snapshot/` |
| Phase 3 | 确定性 MA/ATR/波动率、市场状态、规则筛选打分、`d1/d3/d5` 观察标签 | `services/indicators.py`, `services/market.py`, `services/screener.py`, `evaluation/labels.py`, `evaluation/metrics.py` |
| Phase 4 | 4 个强注入截点的只读工具、Evidence Agent、双重校验、有限修复与降级 | `tools/context.py`, `tools/research_tools.py`, `llm/models.py`, `llm/fake.py`, `agents/evidence.py` |
| Phase 5（V0） | LangGraph 显式状态图、Markdown 证据报告、CLI 子命令 | `graph/state.py`, `graph/research.py`, `reporting/markdown.py`, `cli.py` |
| Eval & CI | 20 样本离线评测集、确定性 Grader、GitHub Actions CI | `evals/cases/v0_eval_20.json`, `evaluation/agent_eval.py`, `.github/workflows/ci.yml` |

## 2. 规则基线 vs Agent 演示对照（`2026-08-20T20:30:00+08:00`）

在 `tests/fixtures/v0_snapshot` 上的实际运行结果：

- **规则基线输出**：筛选出 3 只候选 `600001`（88.80 分）、`600002`（87.64 分）、`000001`（86.33 分）；确定性剔除停牌样本不足的 `600004`、高波动低流动性 `000005` 及低于门槛的 `600005`。
- **Agent 增量价值体现**：规则基线给 `600002` 打出 87.64 高分（MA5 > MA20 多头趋势），但 Evidence Agent 调用公告工具查出截点前公告 `ev-600002-01`（《2026年半年度业绩预减暨客户集中度风险提示公告》），准确识别冲突并将结论降为 `cautious`（`stance=conflict`），附带可追溯的 `published_at` 与 `first_observed_at`。

## 3. 面试高频追问对照

1. **为什么指标/风控不用 Agent？**
   数值计算有严格公式与预热期语义，纯 Python 确定性可测、零成本且不存在幻觉；Agent 只处理非结构化取证、工具串联和冲突解释。
2. **如何防止未来数据泄漏？**
   三道防线：① 行情按 `trade_date <= as_of_date` 切片，公告按 `published_at <= as_of` 与 `first_observed_at <= as_of` 双重过滤；② `ToolRuntimeContext` 在运行态强注入 `as_of` 与 `allowed_symbols`，模型无权传参改写截点；③ Agent 输出后业务校验器再次核验引用 ID 合法性。
3. **LLM 输出格式错乱或编造证据 ID 怎么办？**
   先用 Pydantic (`extra="forbid"`) 校验结构，再用业务校验器核对 `evidence_id` 存在性与标的匹配；失败时将错误列表回传模型做最多 2 次有界修复，仍失败或超时则降级为 `status="degraded"` 并保留已采集工具轨迹，绝不伪造结论。
4. **如何避免用同一个 LLM 给自己打分？**
   20 样本评测集全部采用确定性 Grader：直接断言 `ToolCallTrace`、合法 `evidence_id` 集合、防泄漏零越界以及降级终态。
