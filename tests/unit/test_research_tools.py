"""验证受约束只读研究工具的时间截点拦截与标的隔离。"""

import json
from pathlib import Path

import pytest

from stockpilot.data.snapshots import load_snapshot
from stockpilot.tools.context import ToolRuntimeContext
from stockpilot.tools.research_tools import build_research_tools


def _tool_map(snapshot_dir: Path, allowed: frozenset[str]) -> tuple[ToolRuntimeContext, dict]:
    snapshot = load_snapshot(snapshot_dir)
    ctx = ToolRuntimeContext(
        snapshot=snapshot,
        as_of=snapshot.manifest.as_of,
        allowed_symbols=allowed,
        max_bars_window=30,
    )
    tools = {t.name: t for t in build_research_tools(ctx)}
    return ctx, tools


def test_tools_slice_bars_and_block_disallowed_symbol() -> None:
    ctx, tools = _tool_map(Path("tests/fixtures/v0_snapshot"), frozenset({"600001"}))

    res = json.loads(tools["get_stock_bars"].invoke({"symbol": "600001", "limit": 50}))
    assert res["status"] == "ok"
    assert res["data"]["row_count"] == 30  # 被 max_bars_window=30 截断
    assert all(b["trade_date"] <= "2026-08-20" for b in res["data"]["bars"])

    blocked = json.loads(tools["get_stock_bars"].invoke({"symbol": "000001", "limit": 10}))
    assert blocked["status"] == "error"
    assert blocked["error_code"] == "SYMBOL_NOT_ALLOWED"
    assert len(ctx.call_log) == 2


def test_tools_block_post_as_of_and_mismatch_announcements() -> None:
    _, tools = _tool_map(
        Path("tests/fixtures/v0_snapshot"),
        frozenset({"600003", "000004"}),
    )

    # 600003 只有截点后公告，search_announcements 必须返回不可用且不返回任何未来条
    ann_res = json.loads(tools["search_announcements"].invoke({"symbol": "600003", "limit": 5}))
    assert ann_res["status"] == "unavailable"
    assert ann_res["error_code"] == "NO_VISIBLE_ANNOUNCEMENTS"

    # 直接按 ID 读取未来公告也必须被拦截
    det_res = json.loads(
        tools["get_evidence_detail"].invoke({"evidence_id": "ev-600003-future-pub"})
    )
    assert det_res["status"] == "unavailable"
    assert det_res["error_code"] == "EVIDENCE_NOT_FOUND_OR_AFTER_AS_OF"

    # 读取错配公告 ID 也必须被拦截
    mismatch_res = json.loads(
        tools["get_evidence_detail"].invoke({"evidence_id": "ev-000004-mismatch"})
    )
    assert mismatch_res["status"] == "unavailable"
    assert mismatch_res["error_code"] == "EVIDENCE_NOT_FOUND_OR_AFTER_AS_OF"


def test_context_rejects_expanding_as_of_beyond_snapshot() -> None:
    snapshot = load_snapshot(Path("tests/fixtures/v0_snapshot"))
    future_as_of = snapshot.manifest.as_of.replace(day=25)
    with pytest.raises(ValueError, match="不得晚于快照"):
        ToolRuntimeContext(
            snapshot=snapshot,
            as_of=future_as_of,
            allowed_symbols=frozenset({"600001"}),
        )
