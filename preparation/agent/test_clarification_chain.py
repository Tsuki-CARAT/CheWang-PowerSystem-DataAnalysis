"""Offline regression for accumulated clarification fields."""
import asyncio

import pytest

from cpw_agent import SupervisorAgent, apply_supplements
from planning import requires_plan, ground
from query_requirements import Missing, require_scope
from resolver import resolve


def test_date_range_then_location_then_metric_is_single_chain():
    q = "哪一天的电量最高"
    q += "，补充条件：补充字段：date_range，2026年9月1号到9月5号"
    q += "，补充条件：补充字段：location，全市"
    q += "，补充条件：补充字段：metric，日充电量"
    normalized = apply_supplements(q)
    assert require_scope(normalized)["date_range"] == ["2026-09-01", "2026-09-05"]
    slots = resolve(normalized, {}, {})
    assert slots["week"] is True
    assert slots["date_range"] == ["2026-09-01", "2026-09-05"]
    assert slots["metric"] == "energy_kwh"
    assert slots["areas"] == []


def test_course_seven_days_does_not_reask_metric():
    q = ("哪一天的电量最高，补充条件：补充字段：date_range，课程7天，"
         "补充条件：补充字段：location，全市，补充条件：补充字段：metric，日充电量")
    slots = resolve(apply_supplements(q), {}, {})
    assert slots["date_range"] == ["2026-09-01", "2026-09-07"]
    assert slots["metric"] == "energy_kwh"


def test_incomplete_first_turn_still_clarifies_without_query():
    try:
        require_scope("哪一天的电量最高")
    except Missing as exc:
        assert exc.card["missing"] == ["date_range"]
    else:
        raise AssertionError("ambiguous date range must clarify")

def turn(agent, question):
    return asyncio.run(agent.turn("test", question))


def assert_pending(result, field):
    assert result["status"] == "clarify", result["answer"]
    assert result["clarification"]["missing"] == [field]
    assert result["trace"]["requests"] == []
    assert not result["sql"] and not result["rows"]


@pytest.mark.parametrize("value,end", [
    ("2026年9月1号到9月5号","05"), ("2026-09-01至2026-09-05","05"),
    ("9月1日至5日","05"), ("9月1号～9月5号","05"), ("课程7天","07"), ("课程七天","07"),
])
def test_range_goes_directly_to_location(value, end):
    agent = SupervisorAgent(allow_model=False)
    q = "哪一天的电量最高"
    assert_pending(turn(agent,q),"date_range")
    q += "，补充条件：补充字段：date_range，" + value
    result = turn(agent,q)
    assert_pending(result,"location")
    bounds = ["2026-09-01","2026-09-"+end]
    assert result["scope"]["date_range"] == bounds
    assert not result["scope"]["dt"] and not result["scope"]["district"]
    text = apply_supplements(q + "，补充条件：补充字段：location，全市")
    assert require_scope(text)["date_range"] == bounds
    assert not requires_plan(text)
    slots = resolve(text,{}, {})
    assert slots["date_range"] == bounds and slots["metric"] == "energy_kwh"


@pytest.mark.parametrize("value",["9月1日","9月5日到9月1日","9月3日到3日","9月1日到8日",
                                  "9月1日至9月33号","9月1日到5日和9月6日","最近7天","课程7天和9月6日"])
def test_bad_range_can_be_corrected_without_business_reads(value):
    agent = SupervisorAgent(allow_model=False)
    q = "哪天电量最高，补充条件：补充字段：date_range，" + value
    assert_pending(turn(agent,q),"date_range")
    result = turn(agent,q+"，补充条件：补充字段：date_range，9月2日到4日")
    assert_pending(result,"location")
    assert result["scope"]["date_range"] == ["2026-09-02","2026-09-04"]


def test_wrong_field_does_not_replace_interval():
    agent = SupervisorAgent(allow_model=False)
    q = "哪天电量最高，补充条件：补充字段：date_range，9月1日到5日，补充条件：补充字段：location，2026-09-06"
    assert_pending(turn(agent,q),"range_conflict")
    for choice,end in [("保留原范围","05"),("9月1日到4日","04")]:
        result = turn(agent,q+"，补充条件：补充字段：range_conflict，"+choice)
        assert_pending(result,"location")
        assert result["scope"]["date_range"] == ["2026-09-01","2026-09-"+end]


def test_only_ask_for_genuinely_missing_fields():
    agent = SupervisorAgent(allow_model=False)
    q = "哪天最高，补充条件：补充字段：date_range，课程7天，补充条件：补充字段：location，全市"
    result = turn(agent,q)
    assert_pending(result,"metric")
    assert [o["value"] for o in result["clarification"]["options"]] == ["日充电量"]
    assert_pending(turn(agent,"课程7天全市哪天的电量"),"direction")
    assert_pending(turn(agent,"哪天电量最高"),"date_range")
    assert_pending(turn(agent,"9月7日全市街道电量排名"),"top")
    assert_pending(turn(agent,"今天查全市负荷，补充条件：补充字段：date，9月6日"),"slot")


def test_range_vs_independent_dates_and_dependent_steps():
    assert requires_plan("对比9月1日和9月5日全市充电量")
    assert ground("对比9月1日和9月5日全市充电量",{},{}).dates == ["2026-09-01","2026-09-05"]
    q = "9月1日到9月5日全市哪天电量最高，再看那天全天负荷曲线"
    assert requires_plan(q)
    assert ground(q,{},{}).date_range == ["2026-09-01","2026-09-05"]
