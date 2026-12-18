"""使用合成行情验证采集契约与失败边界，测试不请求真实网站。"""

import json
from datetime import date, datetime, timedelta

import pandas as pd
import pytest
from pydantic import ValidationError
from requests.exceptions import ConnectionError, Timeout

from stockpilot.data.daily_bars import fetch_daily_bars
from stockpilot.schemas.market import DailyBarsRequest
from stockpilot.validation import BEIJING


@pytest.fixture
def request_data():
    return {
        "symbol": "000001",
        "exchange": "SZSE",
        "start_date": "2026-09-01",
        "end_date": "2026-09-10",
        "period": "daily",
        "adjust": "none",
    }


@pytest.fixture
def bars_request(request_data):
    return DailyBarsRequest.model_validate_json(json.dumps(request_data), strict=True)


@pytest.fixture
def frame():
    # 合成数值，不能用作真实股票历史；列名模拟已核实的 SDK 输出。
    return pd.DataFrame(
        [
            {
                "日期": date(2026, 9, 2),
                "股票代码": "000001",
                "开盘": 10.0,
                "最高": 12.0,
                "最低": 9.0,
                "收盘": 11.0,
                "成交量": 100,
                "成交额": 100000.0,
            },
            {
                "日期": date(2026, 9, 1),
                "股票代码": "000001",
                "开盘": 9.0,
                "最高": 11.0,
                "最低": 8.0,
                "收盘": 10.0,
                "成交量": 200,
                "成交额": 180000.0,
            },
        ]
    )


def test_success_records_parameters_units_and_actual_fetch_time(bars_request, frame):
    calls = []
    original = frame.copy(deep=True)

    def fake_fetch(**params):
        calls.append(params)
        return frame

    result = fetch_daily_bars(bars_request, fetcher=fake_fetch)
    assert calls == [
        {
            "symbol": "000001",
            "period": "daily",
            "start_date": "20260901",
            "end_date": "20260910",
            "adjust": "",
            "timeout": 15.0,
        }
    ]
    assert result.status == "ok"
    assert result.row_count == 2
    assert result.source == "eastmoney"
    assert result.provider == "akshare"
    assert result.provider_version
    assert result.provider_params == calls[0]
    assert result.units == {"price": "CNY/share", "volume": "手", "amount": "CNY"}
    assert [bar.trade_date for bar in result.data] == [date(2026, 9, 1), date(2026, 9, 2)]
    assert result.fetched_at >= result.started_at
    assert result.fetched_at.date() > bars_request.end_date
    assert result.collection_mode == "historical_reconstruction"
    assert result.error_code is None
    assert result.elapsed_ms >= 0
    pd.testing.assert_frame_equal(frame, original)
    # 标准 JSON 不能包含 NaN/Infinity；检查输出可直接落盘、跨进程读取。
    json.dumps(result.model_dump(mode="json"), allow_nan=False)


@pytest.mark.parametrize(
    ("exception", "code"),
    [
        (Timeout("secret"), "SOURCE_TIMEOUT"),
        (ConnectionError("secret"), "SOURCE_REQUEST_FAILED"),
        (KeyError("secret"), "SOURCE_RESPONSE_INVALID"),
        (ValueError("secret"), "SOURCE_RESPONSE_INVALID"),
    ],
)
def test_source_failures_do_not_become_empty_success(bars_request, exception, code):
    calls = []

    def fail(**params):
        calls.append(params)
        raise exception

    result = fetch_daily_bars(bars_request, fetcher=fail)
    assert len(calls) == 1  # 不暗中重试或换源。
    assert result.status == "error"
    assert result.error_code == code
    assert result.fetched_at is None
    assert result.data == []
    assert "secret" not in result.model_dump_json()


def test_empty_is_unavailable_not_proof_of_no_trading(bars_request):
    result = fetch_daily_bars(bars_request, fetcher=lambda **_: pd.DataFrame())
    assert result.status == "unavailable"
    assert result.error_code == "NO_DATA_RETURNED"
    assert result.fetched_at is not None


@pytest.mark.parametrize("kind", ["missing_column", "duplicate_column", "wrong_type"])
def test_schema_drift(bars_request, frame, kind):
    if kind == "missing_column":
        frame = frame.drop(columns="收盘")
    elif kind == "duplicate_column":
        frame = pd.concat([frame, frame[["收盘"]]], axis=1)
    else:
        frame = {"unexpected": "response"}
    result = fetch_daily_bars(bars_request, fetcher=lambda **_: frame)
    assert result.status == "error"
    assert result.error_code == "SOURCE_SCHEMA_CHANGED"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("收盘", float("nan")),
        ("开盘", float("inf")),
        ("最低", 20.0),
        ("成交量", -1),
        ("成交量", 1.5),
        ("成交额", None),
        ("日期", date(2026, 8, 31)),
        ("日期", pd.NaT),
        ("最高", 0),
    ],
)
def test_bad_rows_reject_whole_batch(bars_request, frame, field, value):
    # 转成 object 以便注入任意坏值，避免 Pandas 自己先拒绝测试数据。
    frame = frame.astype(object)
    frame.at[0, field] = value
    result = fetch_daily_bars(bars_request, fetcher=lambda **_: frame)
    assert result.status == "error"
    assert result.error_code == "INVALID_BAR_DATA"
    assert result.data == []
    assert result.row_count == 0


def test_duplicate_dates_rejected(bars_request, frame):
    frame.at[0, "日期"] = frame.at[1, "日期"]
    assert (
        fetch_daily_bars(bars_request, fetcher=lambda **_: frame).error_code == "INVALID_BAR_DATA"
    )


def test_wrong_symbol_rejected(bars_request, frame):
    frame.at[0, "股票代码"] = "600000"
    assert (
        fetch_daily_bars(bars_request, fetcher=lambda **_: frame).error_code
        == "SOURCE_SYMBOL_MISMATCH"
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("symbol", 1),
        ("exchange", "SSE"),
        ("adjust", "qfq"),
        ("period", "weekly"),
        ("start_date", "2026-09-11"),
        ("start_date", "2026-07-01"),
        ("unexpected", True),
    ],
)
def test_request_scope(request_data, field, value):
    request_data[field] = value
    with pytest.raises(ValidationError):
        DailyBarsRequest.model_validate_json(json.dumps(request_data), strict=True)


def test_reject_today_or_future_before_calling_source(request_data):
    today = datetime.now(BEIJING).date()
    request_data["start_date"] = (today - timedelta(days=2)).isoformat()
    request_data["end_date"] = today.isoformat()
    with pytest.raises(ValidationError):
        DailyBarsRequest.model_validate_json(json.dumps(request_data), strict=True)
