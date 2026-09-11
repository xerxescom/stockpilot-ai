"""验证命令行对外行为：退出码、JSON 输出、日志分流以及离线运行。"""

import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from stockpilot.cli import main

FIXTURES = Path(__file__).parents[1] / "fixtures"


@pytest.mark.parametrize(
    ("filename", "exit_code", "status"),
    [("research_input.json", 0, "valid"), ("research_input_late.json", 1, "invalid")],
)
def test_cli_process_outputs_json_and_run_log(filename, exit_code, status):
    """真正启动子进程，检查操作系统收到的退出码和两条输出流。"""
    # sys.executable 使用当前测试环境的 Python，避免调用到系统中的其他版本。
    process = subprocess.run(
        [sys.executable, "-m", "stockpilot.cli", "validate", str(FIXTURES / filename)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "STOCKPILOT_LOG_LEVEL": "INFO"},
        check=False,  # 非零退出码正是失败样本的预期，由下面的断言检查。
    )
    assert process.returncode == exit_code
    # 检查实际输出可直接阅读中文，而不只是 JSON 解码后的值正确。
    assert "输入验证" in process.stdout
    assert r"\u8f93" not in process.stdout
    result = json.loads(process.stdout)
    log = json.loads(process.stderr)
    assert result["status"] == status
    assert log["run_id"] == result["run_id"]
    assert log["issue_count"] == len(result["issues"])
    assert "excerpt" not in log


@pytest.mark.parametrize("mode", ["missing", "bad_encoding", "bad_json"])
def test_read_and_parse_failures(tmp_path, capsys, mode):
    """tmp_path 提供临时目录；capsys 捕获 stdout/stderr，供测试检查。"""
    path = tmp_path / "input.json"
    if mode == "bad_encoding":
        path.write_bytes(b"\xff")
    elif mode == "bad_json":
        path.write_text("{", encoding="utf-8")
    assert main(["validate", str(path)]) == (1 if mode == "bad_json" else 2)
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert result["issues"][0]["code"] == (
        "INVALID_JSON" if mode == "bad_json" else "INPUT_READ_ERROR"
    )
    assert "Traceback" not in captured.err


def test_no_environment_or_raw_values_in_diagnostics(tmp_path, monkeypatch, capsys):
    """用醒目的假敏感值检查错误输出；monkeypatch 的修改会在测试后自动恢复。"""
    sentinel = "DO_NOT_ECHO_THIS_SECRET"
    monkeypatch.setenv("UNRELATED_SECRET", sentinel)
    monkeypatch.setenv("STOCKPILOT_LOG_LEVEL", "INFO")
    payload = json.loads((FIXTURES / "research_input.json").read_text(encoding="utf-8"))
    payload["context"]["run_id"] = sentinel
    payload["evidence"][0]["published_at"] = sentinel
    payload["evidence"][0]["excerpt"] = sentinel
    path = tmp_path / "input.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert main(["validate", str(path)]) == 1
    captured = capsys.readouterr()
    assert sentinel not in captured.out + captured.err
    assert json.loads(captured.err)["run_id"] is None


def test_bad_config_is_safe(monkeypatch, capsys):
    """配置值非法时解释允许的取值，不原样打印错误配置。"""
    monkeypatch.setenv("STOCKPILOT_LOG_LEVEL", "DO_NOT_ECHO")
    assert main(["validate", str(FIXTURES / "research_input.json")]) == 2
    captured = capsys.readouterr()
    assert "STOCKPILOT_LOG_LEVEL" in captured.err
    assert "DO_NOT_ECHO" not in captured.err


def test_validation_needs_no_network_or_model_key(monkeypatch, capsys):
    """移除相关环境变量并禁止建立网络连接，证明校验过程无需外部服务。"""

    def forbid_network(*args, **kwargs):
        raise AssertionError("Offline validation attempted a network connection")

    # 若以后误加网络请求，测试会立即失败；它不会真的修改系统网络设置。
    monkeypatch.setattr(socket.socket, "connect", forbid_network)
    monkeypatch.setattr(socket, "create_connection", forbid_network)
    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "DEEPSEEK_API_KEY", "DATABASE_URL"):
        monkeypatch.delenv(key, raising=False)
    assert main(["validate", str(FIXTURES / "research_input.json")]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "valid"
