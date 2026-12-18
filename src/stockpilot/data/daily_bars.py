"""读取一只股票的短窗口日线，并记录来源和请求；不做自动换源或重试。"""

from collections.abc import Callable
from datetime import UTC, datetime
from importlib.metadata import version
from time import perf_counter
from uuid import uuid4

import pandas as pd
from pydantic import ValidationError
from requests.exceptions import RequestException, Timeout

from stockpilot.schemas.market import DailyBar, DailyBarsRequest, DailyBarsResult

# 保留原始单位，仅重命名选定字段，不把 SDK 的整张表交给后续业务。
COLUMNS = {
    "日期": "trade_date",
    "开盘": "open",
    "最高": "high",
    "最低": "low",
    "收盘": "close",
    "成交量": "volume",
    "成交额": "amount",
}


def fetch_daily_bars(
    request: DailyBarsRequest,
    *,
    fetcher: Callable[..., pd.DataFrame] | None = None,
) -> DailyBarsResult:
    """调用一次 SDK，返回行情或明确失败。

    fetcher 仅用于注入离线测试函数，避免测试依赖网站连通性。
    正常调用无需传入；普通函数与模型类即可完成，不需要 Service 基类。
    """
    params = {
        "symbol": request.symbol,
        "period": request.period,
        "start_date": request.start_date.strftime("%Y%m%d"),
        "end_date": request.end_date.strftime("%Y%m%d"),
        "adjust": "",
        "timeout": 15.0,
    }
    result = DailyBarsResult(
        collection_id=str(uuid4()),
        request=request,
        provider_version=version("akshare"),
        provider_params=params,
        started_at=datetime.now(UTC),
        warnings=[
            "历史回填：采集时间不代表行情当日已经观察到数据。",
            "未核验交易日历、停牌与完整覆盖；不复权价格不能直接作为总回报序列。",
        ],
    )
    start = perf_counter()
    try:
        # 延迟导入，Phase 1 的纯离线输入验证不必加载数据 SDK。
        if fetcher is None:
            import akshare as ak

            fetcher = ak.stock_zh_a_hist
        frame = fetcher(**params)
        result.fetched_at = datetime.now(UTC)
    except Timeout:
        result.error_code = "SOURCE_TIMEOUT"
        result.error_message = "数据源请求超时，可稍后手动重试"
    except RequestException:
        # 不打印异常原文，避免把本机代理、认证或完整请求信息带入日志。
        result.error_code = "SOURCE_REQUEST_FAILED"
        result.error_message = "数据源连接或响应失败，本次没有可用行情"
    except (KeyError, ValueError, TypeError):
        # SDK 内部解析失败（例如上游结构变化），与成功返回空表分开。
        result.error_code = "SOURCE_RESPONSE_INVALID"
        result.error_message = "SDK 无法解析数据源返回内容"
    else:
        if not isinstance(frame, pd.DataFrame):
            result.error_code = "SOURCE_SCHEMA_CHANGED"
            result.error_message = "SDK 返回类型不是预期的 DataFrame"
        elif frame.empty:
            # SDK 对 data=null 也可能返回空表，所以不能据此断言区间内确实没有交易。
            result.status = "unavailable"
            result.error_code = "NO_DATA_RETURNED"
            result.error_message = "SDK 未返回行情；无法区分无交易、无该标的或上游不可用"
        else:
            result.source_columns = [str(column) for column in frame.columns]
            required = {*COLUMNS, "股票代码"}
            if not required.issubset(frame.columns) or frame.columns.has_duplicates:
                result.error_code = "SOURCE_SCHEMA_CHANGED"
                result.error_message = "SDK 返回缺少必要字段或列名重复"
            elif not frame["股票代码"].eq(request.symbol).all():
                result.error_code = "SOURCE_SYMBOL_MISMATCH"
                result.error_message = "返回的股票代码与请求不一致"
            else:
                try:
                    records = frame[list(COLUMNS)].rename(columns=COLUMNS).to_dict("records")
                    bars = [DailyBar.model_validate(row) for row in records]
                    dates = [bar.trade_date for bar in bars]
                    if len(set(dates)) != len(dates):
                        raise ValueError("日期重复")
                    if any(not request.start_date <= day <= request.end_date for day in dates):
                        raise ValueError("日期超出请求范围")
                except (ValidationError, ValueError, TypeError):
                    # 任一行不合法就拒绝整批，不把缺失值填成零，也不静默丢弃坏行。
                    result.error_code = "INVALID_BAR_DATA"
                    result.error_message = "日线存在缺失/非法数值、价格矛盾、重复或越界日期"
                else:
                    result.data = sorted(bars, key=lambda bar: bar.trade_date)
                    result.row_count = len(bars)
                    result.status = "ok"
    result.elapsed_ms = round((perf_counter() - start) * 1000, 2)
    return result
