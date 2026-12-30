"""Scope and metric checks before any data access."""
import asyncio

import pytest

from cpw_agent import SupervisorAgent, apply_supplements
from planning import requires_plan
from query_requirements import require_scope
from resolver import resolve


@pytest.mark.parametrize("text,metric,top", [
    ("各天充电桩数量最多的5个区", "pile_count", 5),
    ("每天充电桩数量排名前五的行政区", "pile_count", 5),
    ("逐日正常充电桩最多的两个区", "normal_pile_count", 2),
    ("每天按区统计日充电量排名前3", "energy_kwh", 3),
    ("各天桩最多的区", "pile_count", 1),
    ("各区桩数前五名，补充条件：补充字段：rank_period，按天排名", "pile_count", 5),
])
def test_daily_rank_scope(text,metric,top):
    q = apply_supplements("查询2026年9月1号到9月5号 全市" + text)
    assert require_scope(q) == {"district":"上海市","date_range":["2026-09-01","2026-09-05"]}
    assert not requires_plan(q)
    s = resolve(q, {}, {})
    assert s["week"] and s["ranking"] and not s["dt"] and not s["explicit_dt"]
    assert (s["metric"],s["top"]) == (metric,top)


def test_district_ranking_is_intrinsically_citywide_and_pile_archive_needs_no_day():
    known = require_scope("充电桩数量最多的5个区")
    slots = resolve("充电桩数量最多的5个区", {}, {})
    assert known == {"district": "上海市"}
    assert slots["dt"] is None and slots["ranking"] and slots["top"] == 5


def test_piled_grid_count_uses_the_shared_archive_without_a_day():
    known = require_scope("上海市有桩的网格有多少个")
    slots = resolve("上海市有桩的网格有多少个", {}, {})
    assert known == {"district": "上海市"}
    assert slots["dt"] is None and slots["metric"] == "grid_with_pile_count"


@pytest.mark.parametrize("text,field", [
    ("每天桩数最多的五个区","date_range"),
    ("9月1日到9月5日桩最多的5个区","rank_period"),
    ("课程7天每天排名前五的区","metric"),
    ("课程7天每天充电桩数量","location"),
    ("课程7天每天充电桩新增数量",None),
    ("9月7日全市新建了多少根桩",None),
    ("课程7天每天在线充电桩数量",None),
    ("9月7日上海有多少故障桩",None),
])
def test_never_substitute_registration_for_missing_data(text,field):
    agent = SupervisorAgent(allow_model=False)
    r = asyncio.run(agent.turn("check",text))
    assert not r["rows"] and not r["sql"] and not r["trace"]["requests"]
    if field:
        assert r["status"] == "clarify" and r["clarification"]["missing"] == [field]
    else:
        assert r["status"] == "unsupported" and not r["clarification"]
