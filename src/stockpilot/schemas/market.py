"""市场数据契约：短窗口采集结果与冻结快照记录。"""

from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    StringConstraints,
    model_validator,
)

from stockpilot.schemas.common import NonEmptyText, Symbols
from stockpilot.validation import BEIJING


class DailyBarsRequest(BaseModel):
    """用户填写的请求；这些检查通过后才允许调用远端接口。"""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^[0-9]{6}$")  # 保留前导零，禁止把代码当数字。
    exchange: Literal["SZSE", "SSE"]
    start_date: date
    end_date: date
    period: Literal["daily"]
    adjust: Literal["none"]  # 项目用清晰的名称，调用 SDK 时映射为 ""。

    @model_validator(mode="after")
    def check_scope(self) -> "DailyBarsRequest":
        # SDK 根据代码推断市场，我们先拒绝相互矛盾的市场和代码。
        # 这里仅开放 00/60 开头的实验范围，不证明代码真实存在或仍然上市。
        prefix = "00" if self.exchange == "SZSE" else "60"
        if not self.symbol.startswith(prefix):
            raise ValueError("本单元仅支持 SZSE 的 00 开头股票、SSE 的 60 开头股票")
        if not 0 <= (self.end_date - self.start_date).days <= 30:
            raise ValueError("起止日期须按顺序排列，窗口最多包含 31 个自然日")
        if self.end_date >= datetime.now(BEIJING).date():
            raise ValueError("本单元只请求今天之前的历史日期，避免混入未完成的日线")
        return self


Price = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class DailyBar(BaseModel):
    """从 SDK 返回字段中提取的最小日线；成交量暂保留源单位“手”。"""

    model_config = ConfigDict(extra="forbid")

    trade_date: date
    open: Price
    high: Price
    low: Price
    close: Price
    volume: int = Field(ge=0)
    amount: float = Field(ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def check_prices(self) -> "DailyBar":
        # 在采集边界就拒绝明显矛盾的值；这不是技术指标计算。
        if not self.low <= min(self.open, self.close) <= max(self.open, self.close) <= self.high:
            raise ValueError("开收盘价必须位于最低价和最高价之间")
        return self


class DailyBarsResult(BaseModel):
    """无论远端成功或失败，均保留这次采集的来源、请求和诊断信息。"""

    model_config = ConfigDict(extra="forbid")

    collection_id: str  # 每次尝试的新 ID，避免混淆重复下载记录。
    request: DailyBarsRequest
    source: str = "eastmoney"
    provider: str = "akshare"
    provider_version: str
    endpoint: str = "stock_zh_a_hist"
    provider_params: dict[str, str | float]
    collection_mode: Literal["historical_reconstruction"] = "historical_reconstruction"
    started_at: AwareDatetime
    fetched_at: AwareDatetime | None = None  # 收到 SDK 返回后才设置；请求失败时为空。
    elapsed_ms: float = 0
    status: Literal["ok", "unavailable", "error"] = "error"
    units: dict[str, str] = Field(
        default_factory=lambda: {"price": "CNY/share", "volume": "手", "amount": "CNY"}
    )
    source_columns: list[str] = Field(default_factory=list)
    row_count: int = 0
    data: list[DailyBar] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error_code: str | None = None
    error_message: str | None = None


TradingStatus = Literal["traded", "suspended", "missing", "unknown"]
SHA256Hex = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class SnapshotBarRecord(BaseModel):
    """冻结快照中的日线及其交易状态。"""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^[0-9]{6}$")
    exchange: Literal["SZSE", "SSE", "INDEX"]
    trade_date: date
    status: TradingStatus
    open: Price | None = None
    high: Price | None = None
    low: Price | None = None
    close: Price | None = None
    volume: int | None = Field(default=None, ge=0)
    amount: float | None = Field(default=None, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def check_status_and_prices(self) -> Self:
        """按交易状态校验行情是否齐全，再检查开收盘价区间。"""
        prices = (self.open, self.high, self.low, self.close)
        if self.status != "traded":
            if any(value is not None for value in (*prices, self.volume, self.amount)):
                raise ValueError("停牌、缺失或未知记录的价格、成交量和成交额须为空")
            return self

        opening, high, low, close = prices
        if opening is None or high is None or low is None or close is None:
            raise ValueError("交易记录须包含完整的开高低收价格")
        if self.volume is None or self.amount is None:
            raise ValueError("交易记录须包含成交量和成交额")
        if not low <= min(opening, close) <= max(opening, close) <= high:
            raise ValueError("开收盘价必须位于最低价和最高价之间")
        return self


class AnnouncementRecord(BaseModel):
    """一份公告版本的来源、标的和可用时间。"""

    model_config = ConfigDict(extra="forbid")

    evidence_id: NonEmptyText
    symbol: str = Field(pattern=r"^[0-9]{6}$")
    symbols: Symbols
    title: NonEmptyText
    source: NonEmptyText
    source_url: HttpUrl
    published_at: AwareDatetime
    first_observed_at: AwareDatetime
    collection_mode: Literal["forward_observed", "historical_reconstruction"]
    content_hash: SHA256Hex
    excerpt: NonEmptyText
    full_text: str | None = None

    @model_validator(mode="after")
    def check_observation_order(self) -> Self:
        """公开披露版本的首次观察时间须在公布时或之后。"""
        if self.first_observed_at < self.published_at:
            raise ValueError("首次观察时间不得早于发布时间")
        return self


class SnapshotFileEntry(BaseModel):
    """一个快照文件的相对路径、字节哈希和记录数。"""

    model_config = ConfigDict(extra="forbid")

    path: NonEmptyText
    sha256: SHA256Hex
    record_count: int = Field(ge=0)


class SnapshotManifest(BaseModel):
    """记录快照来源模式、日期覆盖和文件清单。"""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: NonEmptyText
    created_at: AwareDatetime
    as_of: AwareDatetime
    universe_version: NonEmptyText
    transform_version: NonEmptyText
    collection_mode: Literal["forward_observed", "historical_reconstruction", "synthetic_fixture"]
    symbols: Symbols
    index_symbol: str = Field(pattern=r"^[0-9]{6}$")
    date_start: date
    date_end: date
    files: list[SnapshotFileEntry]
    warnings: list[str] = Field(default_factory=list)
