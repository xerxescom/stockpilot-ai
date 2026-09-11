"""定义输入和错误的形状：一次研究、一条证据、一个校验问题。

这里检查字段类型和必填项；涉及多个字段的规则放在 validation.py。
例如：时间必须带时区属于结构要求，时间不得晚于本次截点属于业务要求。
"""

from datetime import date
from typing import Annotated, Literal, TypedDict
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    StringConstraints,
    with_config,
)

# Annotated 在普通类型后附加校验规则：
# 先去掉首尾空白，再要求至少一个字符。
# 因而 "  " 不能冒充有效来源；
# 多个字段共用这个简单类型别名。
NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
# 列表本身至少有一项，每一项又必须满足 NonEmptyText 的要求。
Symbols = Annotated[list[NonEmptyText], Field(min_length=1)]


class RunContext(BaseModel):
    """一次研究的共同背景，供每条证据检查自己是否适用于本次研究。"""

    # 拒绝拼错或多余的字段，避免输入看似成功，实际有字段被悄悄忽略。
    model_config = ConfigDict(extra="forbid")

    run_id: UUID  # 本次研究的唯一标识，用来关联结果与日志。
    as_of: AwareDatetime  # 信息截止时刻，包含该时刻；AwareDatetime 要求显式时区。
    trade_date: date  # 本次盘后研究对应的交易日期。
    next_trade_date: date  # 由输入提供；本阶段尚未用交易日历核实。
    symbols: Symbols  # 本次研究的目标股票，例如合成样本中的 DEMO_A。
    universe_version: NonEmptyText  # 股票池版本：以后解释当时为什么研究这些股票。
    snapshot_id: NonEmptyText  # 数据快照引用；Phase 1 只检查字段，尚不读取快照。
    strategy_version: NonEmptyText  # 策略版本：以后区分不同规则下的研究结果。


class EvidenceRef(BaseModel):
    """一条证据的来源与时间信息；这些声明合法不等于证据已经被核实。"""

    model_config = ConfigDict(extra="forbid")

    evidence_id: NonEmptyText  # 证据 ID；同一份研究输入中不得重复。
    source: NonEmptyText  # 来源名称，合成样本明确标记为 synthetic-fixture。
    source_url: HttpUrl  # 只检查 HTTP(S) URL 格式，不请求网页。
    symbols: Symbols  # 一条公告可能关联多个股票，因此使用列表。
    published_at: AwareDatetime  # 来源声明的该内容版本发布时间。
    first_observed_at: AwareDatetime  # 系统首次取得该版本的时间，不能用发布时间代替。
    # 只验证 SHA-256 字符串格式；没有原文时不能据此证明内容未被修改。
    content_hash: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
    excerpt: NonEmptyText  # 证据摘要或片段，不等于完整原文。


class DataQualityIssue(BaseModel):
    """一个可定位、可解释的问题；一次输入验证可以返回多个问题。"""

    model_config = ConfigDict(extra="forbid")

    issue_id: NonEmptyText  # 当前结果内的编号，例如 issue-1，并非全局唯一 ID。
    field: NonEmptyText  # 问题路径，例如 evidence.0.first_observed_at。
    # Literal 限制可用值；当前任何问题都阻止整份输入通过，暂不支持警告降级。
    severity: Literal["error"] = "error"
    category: Literal["structure", "business", "io"]
    code: NonEmptyText  # 供程序判断的原因代码，例如 EVIDENCE_AFTER_AS_OF。
    message: NonEmptyText  # 给人看的原因说明，不包含完整原始输入。
    # 结构校验失败时这些上下文可能不可信，允许留空，不强行补造值。
    evidence_id: str | None = None
    source: str | None = None
    first_observed_at: AwareDatetime | None = None


# with_config 把 Pydantic 配置附加到下面的 TypedDict 上，不增加输入字段。
# 不在类体内直接赋值 __pydantic_config__，避免 Pylance 报“只能包含类型批注”。
# extra="forbid" 表示拒绝 context、evidence 以外的顶层字段，例如拼错的 evidences。
@with_config(ConfigDict(extra="forbid"))
class ResearchInput(TypedDict):
    """顶层 JSON 容器：研究上下文 + 证据列表，不是新的业务实体。"""

    # TypedDict 描述字典形状，with_config 提供校验配置；两者都不会主动校验输入。
    # validation.py 创建 TypeAdapter 后，调用 validate_json 时才真正检查数据。

    context: RunContext
    # Phase 1 验证至少一条证据的输入；后续“可以不选股票”是另一层业务规则。
    evidence: Annotated[list[EvidenceRef], Field(min_length=1)]
