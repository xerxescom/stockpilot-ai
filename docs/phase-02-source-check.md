# Phase 2 第一单元：单股票来源实验记录

日期：2026-09-15。仅验收一次小范围采集及可控失败处理，尚未完成 Phase 2。用户已亲手编写请求样本，本次返回结果待共同解释。

## 请求与实际结果

- 原始样本：`examples/daily_bars_request.json`，SZSE / 000001，2026-09-01 至 2026-09-10，daily，none。
- 来源：东方财富；访问库 AKShare 1.18.94，接口 stock_zh_a_hist。Pandas 2.3.3、Requests 2.34.2 与其余依赖已写入 uv.lock。
- 实际调用参数：symbol=000001，period=daily，start_date=20260901，end_date=20260910，adjust 为 SDK 要求的空字符串，timeout=15.0。
- 实际返回：status=ok，8 行；首行日期 2026-09-01，末行日期 2026-09-10；按日期升序输出，无重复或越界日期。
- SDK 返回 12 个列名，包含预期日期、股票代码、OHLC、成交量和成交额。额外的振幅等指标未纳入当前业务结构。
- 采集开始：2026-09-15T09:44:15.104778Z；SDK 返回时间：2026-09-15T09:44:16.888826Z。一次调用及基础检查耗时约 1796 ms，不能据单次测量推断长期延迟或稳定性。
- collection_id：b5bd6f66-e907-428f-afc7-9b2794c80d0b。本机完整记录保存在 data/probes/ 下对应的 daily-bars JSON 文件，已被 Git 忽略；文档只记录实验元数据，不提交实际行情行。

成交量暂保留“手”，成交额为人民币元，价格为人民币元/股。单位依据已核对的 [AKShare 日线接口文档](https://akshare.akfamily.xyz/data/stock/stock.html)。返回的成交量不直接当成股数使用；本单元不做换算、指标或收益计算。

## 代码数据流

```text
用户请求 JSON
  → DailyBarsRequest：字段、日期窗口、代码/市场、周期与复权限制
  → fetch_daily_bars：转换日期和 adjust 参数，调用一次 AKShare
  → 检查返回列与股票代码，校验数值、OHLC 关系、日期范围和唯一性
  → DailyBarsResult：原请求、实际参数、来源版本、采集时间、单位、数据或错误
  → stdout 输出中文 JSON；data/probes 保存本地采集记录
```

所有逻辑均为确定性代码，无 LLM、Agent 或 LangGraph State。Pydantic 的 model_validator 用于请求/日线内部的跨字段规则；“结构与业务检查”是职责区别，业务规则也可以由 Pydantic 调用普通校验方法执行。

## 状态与验证

| 状态 | 含义 | 命令退出码 |
|---|---|---|
| ok | SDK 返回数据且通过本单元基础检查 | 0 |
| unavailable / NO_DATA_RETURNED | SDK 返回空表，尚不明确是无交易、无标的还是上游不可用 | 1 |
| error / SOURCE_TIMEOUT | 请求发生超时 | 1 |
| error / SOURCE_REQUEST_FAILED | 连接或响应请求错误 | 1 |
| error / SOURCE_RESPONSE_INVALID | SDK 解析失败 | 1 |
| error / SOURCE_SCHEMA_CHANGED | 返回类型、必要列或列名唯一性不符合契约 | 1 |
| error / SOURCE_SYMBOL_MISMATCH | 返回股票代码不符 | 1 |
| error / INVALID_BAR_DATA | 非法数值、缺失、价格关系矛盾、重复/越界日期 | 1 |
| 输入文件/请求或本地保存错误 | 输入失败时不联网；保存失败时仍输出已取得结果并提示 | 2 |

没有自动重试或自动换源，避免第一次学习时看不到请求与结果之间的关系。SDK 收到返回后才写 fetched_at；请求失败不伪造下载成功时间。网络 timeout 是传给 SDK 的请求参数，不是整进程严格墙钟上限。

`pytest -q -W error` 共 77 项通过，包括原 Phase 1 的 44 项及新增 33 项。新增案例覆盖参数映射、单位、排序、实际采集时间、空表、超时、连接/解析异常、字段变化、错标的、NaN/Infinity/缺失、OHLC、重复/越界日期、请求范围、重复记录不覆盖与保存失败。异常均通过合成数据和函数注入验证，测试不访问真实网站。成功路径另有上述在线实测。

## 本单元仍不能保证什么

一次返回 8 行不代表已经根据权威日历证明区间完整；尚未核实停牌、上市状态或供应商数值准确性。SDK 股票代码列来自请求参数，检查它可以发现接入错配，但不能独立认证源站返回证券身份。

结果只保存选定字段和 SDK 列名，不是原始 HTTP 响应，也不是带内容哈希的冻结快照。所有历史行标记为 historical_reconstruction；今天下载的上周行情不能冒充上周已被系统观察到的数据，不直接传入过去截点的前向研究。

## 用户接下来做什么

运行 `uv run --locked --offline stockpilot fetch-daily examples/daily_bars_request.json`。注意 uv 的 offline 只限制依赖获取，采集命令仍然联网。

先查看 status、row_count、fetched_at，再比较 request 与 provider_params 中的日期和 adjust；最后检查 units 中的成交量单位。读懂这份记录后，再推进第二单元：保存明确的原始返回表示、哈希清单与离线完整性校验。
