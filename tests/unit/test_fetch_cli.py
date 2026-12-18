"""验证新子命令的输入、中文输出与记录保存，远端始终用合成返回替代。"""

import json
from datetime import date

import pandas as pd
import pytest

from stockpilot.cli import main
from stockpilot.data.daily_bars import fetch_daily_bars


@pytest.fixture
def path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # 采集记录写入临时目录，不污染真实 data/probes。
    path = tmp_path / "request.json"
    path.write_text(
        json.dumps(
            {
                "symbol": "000001",
                "exchange": "SZSE",
                "start_date": "2026-09-01",
                "end_date": "2026-09-10",
                "period": "daily",
                "adjust": "none",
            }
        ),
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize("empty", [False, True])
def test_fetch_command_keeps_records_and_exit_codes(path, monkeypatch, capsys, empty):
    frame = (
        pd.DataFrame()
        if empty
        else pd.DataFrame(
            [
                {
                    "日期": date(2026, 9, 1),
                    "股票代码": "000001",
                    "开盘": 10,
                    "最高": 12,
                    "最低": 9,
                    "收盘": 11,
                    "成交量": 10,
                    "成交额": 10000,
                }
            ]
        )
    )
    monkeypatch.setattr(
        "stockpilot.data.cli.fetch_daily_bars",
        lambda request: fetch_daily_bars(request, fetcher=lambda **_: frame),
    )
    # 两次调用应保留两份记录，即使请求和数据完全相同。
    for _ in range(2):
        assert main(["fetch-daily", str(path)]) == (1 if empty else 0)
        output = json.loads(capsys.readouterr().out)
        assert output["status"] == ("unavailable" if empty else "ok")
    files = list((path.parent / "data/probes").glob("*.json"))
    assert len(files) == 2
    assert json.loads(files[-1].read_text(encoding="utf-8"))["request"]["symbol"] == "000001"


def test_bad_input_never_fetches(path, monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        raise AssertionError("Invalid input must not reach the source")

    monkeypatch.setattr("stockpilot.data.cli.fetch_daily_bars", forbidden)
    path.write_text('{"symbol": 1}', encoding="utf-8")
    assert main(["fetch-daily", str(path)]) == 2
    assert json.loads(capsys.readouterr().out)["error_code"] == "INVALID_REQUEST"
    assert not (path.parent / "data").exists()


def test_missing_file_is_input_error(path, capsys):
    assert main(["fetch-daily", str(path.parent / "missing.json")]) == 2
    assert "无法读取" in capsys.readouterr().err


def test_save_failure_keeps_result_visible(path, monkeypatch, capsys):
    monkeypatch.setattr(
        "stockpilot.data.cli.fetch_daily_bars",
        lambda request: fetch_daily_bars(request, fetcher=lambda **_: pd.DataFrame()),
    )
    (path.parent / "data").write_text("Block directory creation", encoding="utf-8")
    assert main(["fetch-daily", str(path)]) == 2
    captured = capsys.readouterr()
    assert "未能保存" in captured.err
    assert json.loads(captured.out)["status"] == "unavailable"
