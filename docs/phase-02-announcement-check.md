# Phase 2 公告来源核验与离线快照

## 披露来源核验

通过巨潮资讯原始 PDF 核对了下列三份公告。每份首页均可读取公告编号、标题、证券代码
`000001`和正文，落款为下表日期。PDF 和 URL 中的日期只提供日级线索。

| 公告编号 | 落款日期 | 核对内容 |
| --- | --- | --- |
| 2026-029 | 2026-08-01 | 关联交易事项及董事会审议说明。 [巨潮原文][related] |
| 2026-030 | 2026-08-08 | 半年度业绩说明会安排。 [巨潮原文][briefing] |
| 2026-031 | 2026-08-15 | 中期利润分配预案。 [巨潮原文][distribution] |

巨潮公告列表能显示代码、标题和带时分的公告时间。上交所公司公告页也可用于按证券代码
定位全文，所查列表显示日级日期。以上核验覆盖网页和 PDF 可读性，精确首发时刻、页面时间字段
的语义，以及历史首次观察时间仍需逐版本验证。
[巨潮公告列表][cninfo] · [上交所公司公告][sse]

| 字段 | 入库前的核验 |
| --- | --- |
| `evidence_id`、`source`、`source_url` | 关联可追溯的公告版本及原始披露 URL。修订版本单独留痕。 |
| `symbol`、`symbols`、`title` | 对照正文首页和发布列表。研究标的须同时满足两项标的字段。 |
| `published_at` | 取已核实的该版本发布时间并带时区。只有落款或列表日期时，保留日级精度，该记录暂不进入盘后研究。 |
| `first_observed_at`、`collection_mode` | 在线采集记录系统首次取得该版本的实际时刻。事后补采标记为 `historical_reconstruction`，保留实际补采时刻。 |
| `content_hash`、`excerpt`、`full_text` | 记录实际取证内容与哈希口径。只在有权保留和分发时保存全文。 |

## 离线快照边界

`snap-v0-demo-20260820` 的研究截点为 `2026-08-20T20:30:00+08:00`。
行情、公告及观测时刻均为合成数据，URL 使用保留的 `.invalid` 域名。
示例公告哈希覆盖 UTF-8 正文，只有摘录时覆盖摘录。快照清单另对四个 JSON 计算字节哈希，
可发现文件缺失和字节变化。清单与文件一并替换时，来源认证需要独立校验。

交易日历从 2026-04-01 到 2026-08-28，共 103 个交易日，样本剔除了区间内公告休市日。
日历查询严格使用快照中的日期。截点之后保留六个交易日，d1、d3、d5 分别为
2026-08-21、2026-08-25、2026-08-27。 [上交所 2026 年休市安排][holidays]

研究使用 `FrozenSnapshot.bars_through` 按已完成的研究交易日切片，最晚读取清单截点所属日。
用于观察标签的完整日线由 `load_snapshot` 保留。公告须通过
`filter_visible_announcements` 的发布时间、首次观察时间和标的校验。
真实行情若用于严格 PIT 研究，还需记录对应数据版本的实际可用时间。

| 标的 | 样本用途 |
| --- | --- |
| `600001`、`000001` | 健康趋势、充足流动性及截点内可见公告 |
| `600002` | 强势技术面与可见的业绩预减公告，用于验证冲突 |
| `000002` | 合格行情，无公告，用于验证 `missing_evidence` |
| `600003` | 截点后发布、截点后才观察到两种公告 |
| `000004` | 公告主标的与关联标的错配 |
| `600004` | 截点前仅 15 个有效交易日，同时包含停牌和缺失 |
| `000005`、`600005` | 分别用于验证高波动低流动性、偏弱趋势 |
| `000300` | 合成指数基准 |

在仓库根目录用 `.venv\Scripts\python.exe scripts\build_v0_snapshot.py` 重建样本。
账本默认使用 `sqlite:///data/stockpilot.db`，可通过 `STOCKPILOT_DATABASE_URL`
配置 PostgreSQL，按 URL 的驱动名安装相应 DBAPI（如 `postgresql+psycopg://` 对应 psycopg）。
同一份快照作为单个事务入库，每次研究在账本中关联快照 ID、截点和策略版本。

[related]: https://static.cninfo.com.cn/finalpage/2026-08-01/1225451412.PDF
[briefing]: https://static.cninfo.com.cn/finalpage/2026-08-08/1225463626.PDF
[distribution]: https://static.cninfo.com.cn/finalpage/2026-08-15/1225475347.PDF
[cninfo]: https://www.cninfo.com.cn/new/commonUrl?url=disclosure%2Flist%2Fnotice
[sse]: https://www.sse.com.cn/assortment/stock/list/info/announcement/index.shtml?productId=600309
[holidays]: https://www.sse.com.cn/disclosure/dealinstruc/closed/c/c_20251222_10802510.shtml
