"""Offline contract checks for the structured follow-up protocol."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from cpw_agent import clarification_for  # noqa: E402
from domain import DISTRICTS, FIRST, LAST, STREETS  # noqa: E402


def test_metric_options_are_registered_business_vocabulary():
    result = clarification_for("查一下全市", "请明确要查询的指标。")
    assert result["missing"] == ["metric"]
    assert [item["value"] for item in result["options"]] == [
        "日充电量",
        "充电负荷",
        "充电桩数量",
        "负载率",
        "网格数",
    ]
    assert all(item["label"] and item["value"] for item in result["options"])


def test_grid_follow_up_has_real_choices_and_free_text():
    result = clarification_for(
        "上海市网格负荷", "请指定网格编号，或明确要统计的网格数量。"
    )
    assert result["missing"] == ["grid"]
    assert 1 <= len(result["options"]) <= 5
    assert all("_" in item["value"] for item in result["options"])
    assert "100_119" in result["hint"]
    assert "格式" in result["detail"]


def test_geography_choices_are_from_dimensions():
    result = clarification_for("充电量排名", "未能确认行政区，请使用实际的上海区名。")
    assert result["missing"] == ["district"]
    assert 1 <= len(result["options"]) <= 5
    assert {item["value"] for item in result["options"]}.issubset(set(DISTRICTS))


def test_street_choices_are_from_dimensions():
    result = clarification_for("充电量排名", "请一次只能查询一个具体街道。")
    assert result["missing"] == ["street"]
    assert {item["value"] for item in result["options"]}.issubset(set(STREETS))


def test_date_options_stay_inside_course_range():
    result = clarification_for("查询日充电量", "请使用完整日期，例如 2026-09-07。")
    assert result["missing"] == ["date"]
    values = [item["value"] for item in result["options"]]
    assert values
    assert all(FIRST <= value <= LAST for value in values)


def test_protocol_is_json_safe_and_has_no_secret_material():
    result = clarification_for("查询", "请补充查询条件。")
    encoded = json.dumps(result, ensure_ascii=False)
    assert "sk-" not in encoded.lower()
    assert set(("question", "detail", "hint", "missing", "options")).issubset(result)
