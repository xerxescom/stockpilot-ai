"""用具体输入验证契约：先读测试修改了什么，再看预期的问题分类。

每个测试从合法样本开始，仅改变与该场景有关的字段，便于定位规则。
"""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from stockpilot.validation import validate_input

FIXTURES = Path(__file__).parents[1] / "fixtures"


@pytest.fixture
def payload():
    """pytest 为每个用例重新加载样本，防止一个测试的修改影响另一个。"""
    return json.loads((FIXTURES / "research_input.json").read_text(encoding="utf-8"))


def validate(payload):
    """测试里便于修改字典，再转回 JSON 文本，使用与 CLI 相同的校验入口。"""
    return validate_input(json.dumps(payload))


def test_valid_input_and_no_mutation(payload):
    """合法输入应通过；校验过程不应偷偷修改调用方的输入。"""
    original = deepcopy(payload)
    result = validate(payload)
    assert result["status"] == "valid"
    assert result["issues"] == []
    assert result["run_id"] == payload["context"]["run_id"]
    assert payload == original


# parametrize 的每一行是一种独立场景，共用下面同一个测试函数。
@pytest.mark.parametrize(
    ("published", "observed", "expected_fields"),
    [
        ("19:00", "19:05", []),  # A：截点前已发布且已观察到，没有错误字段。
        ("20:40", "20:41", ["published_at", "first_observed_at"]),  # B：两个时间均越界。
        ("20:30", "20:30", []),  # 等于截点也通过，验证包含边界的约定。
        ("19:00", "20:31", ["first_observed_at"]),
    ],
)
def test_cutoff_cases(payload, published, observed, expected_fields):
    evidence = payload["evidence"][0]
    evidence["published_at"] = f"2026-09-10T{published}:00+08:00"
    evidence["first_observed_at"] = f"2026-09-10T{observed}:00+08:00"
    issues = validate(payload)["issues"]
    assert [issue["field"] for issue in issues] == [
        f"evidence.0.{field}" for field in expected_fields
    ]
    assert all(issue["category"] == "business" for issue in issues)
    assert all(issue["code"] == "EVIDENCE_AFTER_AS_OF" for issue in issues)


def test_later_observation_is_business_failure():
    """C 类场景：公告已发布，但系统次日才取得；格式正确，业务边界不满足。"""
    result = validate_input((FIXTURES / "research_input_late.json").read_text(encoding="utf-8"))
    assert result["status"] == "invalid"
    assert len(result["issues"]) == 1
    issue = result["issues"][0]
    assert issue["category"] == "business"
    assert issue["field"] == "evidence.0.first_observed_at"
    assert issue["code"] == "EVIDENCE_AFTER_AS_OF"
    assert issue["source"] == "synthetic-fixture"


def test_compare_instants_not_clock_text(payload):
    """12:30 UTC 与 20:30 UTC+8 是同一时刻，不能直接比较时间字符串。"""
    payload["context"]["as_of"] = "2026-09-10T12:30:00Z"
    payload["evidence"][0]["first_observed_at"] = "2026-09-10T12:30:00Z"
    assert validate(payload)["status"] == "valid"


@pytest.mark.parametrize("field", ["published_at", "first_observed_at"])
@pytest.mark.parametrize(
    ("value", "code"),
    [
        ("2026-09-10T19:00:00", "TIMEZONE_REQUIRED"),
        ("not-a-time", "INVALID_TIME"),
        (1234567890, "INVALID_TIME"),
    ],
)
def test_invalid_evidence_times_are_structure_errors(payload, field, value, code):
    payload["evidence"][0][field] = value
    result = validate(payload)
    assert result["status"] == "invalid"
    assert result["issues"][0]["category"] == "structure"
    assert result["issues"][0]["code"] == code


def test_naive_cutoff_is_structure_error(payload):
    payload["context"]["as_of"] = "2026-09-10T20:30:00"
    assert validate(payload)["issues"][0]["code"] == "TIMEZONE_REQUIRED"


@pytest.mark.parametrize("field", ["source", "source_url"])
def test_missing_provenance(payload, field):
    del payload["evidence"][0][field]
    issue = validate(payload)["issues"][0]
    assert issue["field"] == f"evidence.0.{field}"
    assert issue["code"] == "MISSING_FIELD"
    assert issue["source"] is None  # 结构失败时，不把未校验字段复制到诊断上下文。


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("source", "  "),
        ("source_url", "not-a-url"),
        ("content_hash", "bad-hash"),
        ("symbols", []),
        ("symbols", [123]),
        ("excerpt", ""),
    ],
)
def test_bad_evidence_fields(payload, field, value):
    payload["evidence"][0][field] = value
    assert validate(payload)["issues"][0]["category"] == "structure"


def test_unknown_fields_and_empty_evidence_rejected(payload):
    payload["surprise"] = True
    assert validate(payload)["issues"][0]["code"] == "UNKNOWN_FIELD"
    del payload["surprise"]
    payload["evidence"] = []
    assert validate(payload)["issues"][0]["category"] == "structure"


def test_structure_errors_stop_business_checks(payload):
    """即使同时存在时间越界，缺来源仍应先触发结构失败，阻止后续业务检查。"""
    del payload["evidence"][0]["source"]
    payload["evidence"][0]["first_observed_at"] = "2026-09-11T09:00:00+08:00"
    assert {issue["category"] for issue in validate(payload)["issues"]} == {"structure"}


def test_symbol_overlap_and_mismatch(payload):
    """公告涉及 A、B，而研究目标是 A 时可用；只涉及 B 时不匹配。"""
    payload["evidence"][0]["symbols"] = ["DEMO_A", "DEMO_B"]
    assert validate(payload)["status"] == "valid"
    payload["evidence"][0]["symbols"] = ["DEMO_B"]
    assert validate(payload)["issues"][0]["code"] == "SYMBOL_MISMATCH"


def test_repeated_evidence_id_rejected(payload):
    payload["evidence"].append(deepcopy(payload["evidence"][0]))
    assert validate(payload)["issues"][0]["code"] == "DUPLICATE_EVIDENCE_ID"


def test_observation_before_publication_rejected(payload):
    payload["evidence"][0]["first_observed_at"] = "2026-09-10T18:00:00+08:00"
    assert validate(payload)["issues"][0]["code"] == "OBSERVED_BEFORE_PUBLISHED"


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("trade_date", "2026-09-09", "TRADE_DATE_MISMATCH"),
        ("next_trade_date", "2026-09-10", "NEXT_DATE_NOT_LATER"),
    ],
)
def test_date_relationships(payload, field, value, code):
    payload["context"][field] = value
    assert validate(payload)["issues"][0]["code"] == code


@pytest.mark.parametrize("raw_json", ["{", "null", "[]", "1", '"text"', "{}"])
def test_bad_top_level_is_clean_failure(raw_json):
    """JSON 能解析不代表满足契约：数组、数字等都不是需要的顶层输入字典。"""
    result = validate_input(raw_json)
    assert result["status"] == "invalid"
    assert result["run_id"] is None
    assert all(issue["category"] == "structure" for issue in result["issues"])
