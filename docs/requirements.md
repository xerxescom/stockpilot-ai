我想从零开发一个可以作为求职项目展示的 AI Agent 应用，暂定名为 **StockPilot AI**。

项目核心目标：

每天收集 A 股当天及近几日的市场行情、板块、个股、新闻、公告、资金、技术指标等信息，通过多个 AI Agent 协同分析，为下一个交易日生成 5 只值得重点观察的候选股票，并对候选股票给出风险评级、置信度和大致仓位范围。

注意：
项目当前以研究、模拟盘和 Agent 技术学习为目标，不需要直接接入真实自动交易。

我的背景：

* 有多年 Python 后端开发经验
* 熟悉 FastAPI、PostgreSQL、Redis、Pandas、Docker
* AI 应用开发经验相对不足
* 当前重点学习：

  * LangChain
  * LangGraph
  * CrewAI
  * Tool / Function Calling
  * Structured Output
  * RAG
  * Embedding / Vector Database
  * Multi-Agent
  * Agent Memory / State
  * Human-in-the-loop
  * Agent Evaluation
  * MCP 等 AI 应用开发相关技术

这个项目有两个同等重要的目标：

1. 最终形成一个真正可以运行、持续迭代、有工程质量的项目。
2. 我要在开发过程中真正理解 Agent 应用开发，而不是让 AI 一次性把整个项目写完。

因此，请你首先作为这个项目的 **架构师、技术负责人和学习导师**，先设计完整开发路线，不要立即大量生成业务代码。

---

## 一、项目总体设计要求

请设计一个合理的 Multi-Agent 架构。

目前我的初步设想包括：

* Supervisor / Research Manager Agent
* Market Agent：分析整体市场环境
* Sector Agent：分析行业和热点板块
* Screener：从全市场筛选候选股票
* Technical Agent：技术面分析
* News Agent：新闻、公告、事件分析
* Historical / RAG Agent：检索历史类似行情和事件
* Candidate Agent：综合候选股票
* Critic Agent：站在反方角度检查推荐理由和风险
* Risk Agent：风险、波动率、相关性、仓位计算
* Portfolio Agent：最终生成 Top 5
* Review Agent：次日和未来几日复盘历史推荐效果

不要机械接受我的设计。

请分析哪些应该是真正的 Agent，哪些更适合作为普通 Python Service、Tool 或 deterministic algorithm。

核心原则：

**能用确定性代码计算的东西，不要交给 LLM。**

例如：

* MA
* MACD
* RSI
* ATR
* 波动率
* 收益率
* 相关系数
* 排名
* 仓位公式

应该由普通 Python Tool 完成。

LLM/Agent 主要负责：

* 信息理解
* 多来源证据综合
* 原因分析
* 判断
* 冲突处理
* 调用工具
* 动态规划
* 决策解释

---

## 二、Agent 框架

主系统优先考虑：

**LangChain + LangGraph**

希望真正使用 LangGraph 的能力，而不是简单把几个函数顺序执行：

* State
* Node
* Edge
* Conditional Edge
* Parallel Execution
* Loop / Feedback Loop
* Checkpoint
* Persistence
* Human-in-the-loop
* Retry / Failure Recovery

例如：

Technical / News / Historical Agent

可以并行分析。

Candidate Agent 汇总以后进入 Critic Agent。

Critic Agent 可以返回：

* accept
* downgrade
* reject
* reanalyze

reanalyze 时通过 LangGraph Conditional Edge 回到相应分析 Agent。

同时希望后期单独实现一个：

`experiments/crewai/`

使用 CrewAI 实现一个简化版本，从而让我能够真正比较：

* LangGraph
* CrewAI

分别适合什么场景。

不要为了“使用框架”而同时在主流程混用两个框架。

---

## 三、Tool Calling

请把外部能力设计成 Tools，例如：

* 获取股票历史行情
* 获取指数行情
* 获取板块行情
* 获取成交量
* 获取资金流
* 获取新闻
* 获取公告
* 获取财务信息
* 计算技术指标
* 计算波动率
* 计算 ATR
* 计算相关性
* 计算仓位
* 获取当前模拟组合

Agent 应根据任务自主选择 Tool。

Tool 必须：

* 参数明确
* 返回值结构化
* 可以测试
* 可以独立于 LLM 执行

---

## 四、Structured Output

Agent 之间不要大量传递自然语言。

优先使用：

* Pydantic
* TypedDict
* JSON Schema

定义标准数据结构。

例如：

StockAnalysis
MarketRegime
NewsAnalysis
TechnicalAnalysis
CriticResult
RiskAssessment
PortfolioRecommendation

我希望通过这个项目真正学习 AI 工程里 Structured Output 的设计。

---

## 五、RAG

后续加入历史市场知识库。

记录每天：

* 市场环境
* 股票特征
* 技术指标
* 板块状态
* 新闻事件
* Agent 判断
* 推荐结果
* 次日收益
* 3 日收益
* 5 日收益
* 最大上涨
* 最大回撤

Historical Agent 可以查询：

“当前股票和市场环境，与历史哪些场景相似？”

再把历史结果提供给其它 Agent。

请合理选择：

* pgvector
* Qdrant
* 或其它方案

不要第一阶段就把 RAG 做得过度复杂。

---

## 六、风险和仓位

不要让 LLM 直接凭感觉决定仓位。

仓位应该主要通过确定性的 Risk Engine 计算。

考虑：

* 个股波动率
* ATR
* 当前市场风险
* Agent confidence
* 股票之间相关性
* 行业集中度
* 当前组合已有仓位
* 单股最大仓位
* 整体最大仓位

LLM 可以解释结果和做一定范围内的调整，但不能完全覆盖风控规则。

---

## 七、复盘与 Evaluation

这是项目的重要组成部分。

保存每天：

* 推荐股票
* Agent 分析结果
* 推荐理由
* confidence
* 建议仓位
* 当时使用的数据
* 最终结果

然后自动计算：

* 次日收益
* 3 日收益
* 5 日收益
* Top5 平均收益
* 胜率
* 盈亏比
* 最大回撤
* 相对指数收益

还希望逐渐增加 Agent Evaluation，例如：

* Agent 是否调用正确 Tool
* Structured Output 是否有效
* 新闻结论是否有证据支持
* 不同 Agent 是否出现冲突
* Critic 是否真正发现问题
* 最终推荐是否存在数据泄漏
* 是否存在 Look-ahead Bias

---

## 八、工程技术栈

我倾向：

* Python 3.12+
* FastAPI
* LangChain
* LangGraph
* PostgreSQL
* pgvector 或 Qdrant
* Redis
* Pandas
* Pydantic
* Docker Compose

数据源可以根据国内 A 股实际可用情况选择，例如：

* AkShare
* Tushare
* 其它稳定公开数据源

LLM 层必须抽象，不能把整个项目写死在某一个模型上。

后续应该方便切换：

* OpenAI
* DeepSeek
* Anthropic
* 本地模型

如果需要使用最新版本的 LangChain / LangGraph 等库，请优先确认当前官方文档和 API，不要使用已经废弃的旧教程写法。

---

## 九、最重要的开发方式

**不要一次性完成整个项目。**

我要跟着项目学习。

请把项目拆成多个明确阶段。

例如可以类似：

Phase 0
项目骨架和环境

Phase 1
股票数据获取

Phase 2
Tool System

Phase 3
第一个 LangChain Agent

Phase 4
LangGraph State 和基础工作流

Phase 5
Multi-Agent

Phase 6
Conditional Routing / Critic Loop

Phase 7
Persistence / Checkpoint

Phase 8
RAG

Phase 9
Risk / Portfolio

Phase 10
Evaluation

Phase 11
CrewAI 对照实验

Phase 12
Web API / UI / Deployment

但请根据实际工程合理重新设计。

对于每一个 Phase，请提供：

1. 本阶段目标
2. 为什么现在做它
3. 要学习的核心知识
4. 要实现的功能
5. 目录和模块变化
6. 验收标准
7. 常见错误
8. 面试可能问的问题
9. 我完成以后应该能够自己解释什么

每个阶段控制在合理规模。

不要让我只是复制代码。

---

## 十、你的协作方式

后续开发过程中，请遵守：

### 1. 先解释，再实现

遇到重要 Agent 概念，例如：

* Agent
* Tool
* State
* Node
* Edge
* Router
* Memory
* Checkpoint
* RAG
* Structured Output

先简洁解释：

“为什么这里需要它”。

然后再编码。

### 2. 不要过度封装

学习阶段优先：

清晰 > 炫技。

不要为了所谓企业架构提前制造大量：

* BaseClass
* Factory
* AbstractManager
* Adapter
* Wrapper

只有真正有必要时才抽象。

### 3. 每阶段完成后做 Review

告诉我：

* 现在系统能做什么
* 哪些是 deterministic code
* 哪些是 Agent
* LLM 在哪里参与
* 数据如何流动
* LangGraph State 如何变化
* 下一阶段为什么需要继续升级

### 4. 主动指出错误设计

如果我的设计存在：

* 过度 Agent 化
* 过度工程化
* Prompt 能解决却复杂化
* deterministic code 被错误交给 LLM
* RAG 使用错误
* 数据泄漏
* Look-ahead Bias
* 不必要的框架

请直接指出，不要迎合。

### 5. 可用于面试

每实现一个关键功能，请额外告诉我：

“如果面试官问这个功能，我应该如何用自己的话解释。”

让我最终不仅拥有代码，还能够完整讲出：

* 为什么这么设计
* 为什么选 LangGraph
* 为什么不是纯 LangChain Agent
* 为什么没有全部使用 CrewAI
* Agent 和 Tool 如何划分
* State 如何流转
* Critic Loop 为什么存在
* 如何控制幻觉
* 如何处理失败
* 如何评价 Agent 效果
* RAG 在这个系统中解决什么问题

---

## 十一、现在先做什么

当前先不要直接完整开发。

第一步请输出：

1. 对整个项目可行性的评估
2. 推荐的最终技术架构
3. Agent、普通 Service、Tool 的职责划分
4. LangGraph 总体工作流
5. 项目完整目录结构草案
6. 数据库和 Vector DB 的大致职责
7. 从 V0 到完整版本的分阶段开发路线
8. 每个阶段我能学到的 AI Agent 技术
9. 哪些功能属于 MVP，哪些应该后置
10. 项目开发中最大的 10 个技术风险
11. 这个项目最终如何包装成一个高质量的 AI 应用开发求职项目
12. 第一阶段具体应该做什么

最后给我一个清晰的：

**“接下来我们只做 Phase 1”**

不要自动继续完成后续阶段，等我理解并确认当前阶段后，再进入下一阶段。
