"""Regressions for issues found during high-risk web acceptance tests."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from cpw_agent import apply_dashboard_defaults, clarification_for, m05_intent, m05_followup_intent  # noqa: E402
from planning import ground, fallback, validate, Plan, hierarchy_steps  # noqa: E402
from query_requirements import explicit_followup, require_scope  # noqa: E402
from resolver import resolve  # noqa: E402
from source_execution import explicit_sources, source_questions, validate_plan, curve_energy_check  # noqa: E402


def test_dashboard_context_never_fills_missing_query_scope():
    scope = {"dt": "2026-09-07", "district": "浦东新区"}
    assert apply_dashboard_defaults("日充电量最高的5个街道", scope) == "日充电量最高的5个街道"
    assert apply_dashboard_defaults("17:45到18:15不含结束点算充电量", {"dt": "2026-09-07"}) == "17:45到18:15不含结束点算充电量"
    assert apply_dashboard_defaults("上海市总共有多少根充电桩", scope) == "上海市总共有多少根充电桩"
    assert apply_dashboard_defaults("9月6日全市桩数", scope) == "9月6日全市桩数"
    assert "昨天" in apply_dashboard_defaults("昨天全市桩数", scope)


def test_static_pile_query_does_not_require_or_claim_a_day():
    from resolver import resolve
    known = require_scope("上海市总共有多少根充电桩")
    slots = resolve("上海市总共有多少根充电桩", {}, {})
    assert known == {"district": "上海市"}
    assert slots["dt"] is None and not slots["explicit_dt"]


def test_explicit_date_from_static_pile_query_is_retained_only_for_referential_followups():
    previous = {"dt": None, "explicit_dt": False, "followup_dt": "2026-09-07",
                "followup_explicit_dt": True, "areas": ["杨浦区"], "metric": "pile_count"}
    resolved = explicit_followup("它的日充电量呢？", previous)
    assert "2026-09-07" in resolved
    assert "杨浦区" in resolved
    assert "日充电量" in resolved
    assert require_scope("全市充电桩数量").get("dt") is None


def test_static_pile_without_user_date_does_not_invent_followup_date():
    previous = {"dt": None, "explicit_dt": False, "areas": ["杨浦区"], "metric": "pile_count"}
    resolved = explicit_followup("它的日充电量呢？", previous)
    assert not any(day in resolved for day in ("2026-09-05", "2026-09-06", "2026-09-07"))


def test_unqualified_total_and_latest_alert_are_registered_city_aggregates():
    assert require_scope("9月7日 MySQL 桩总数", source="mysql")["district"] == "上海市"
    assert require_scope("9月7日 实时最新告警数量", source="realtime")["district"] == "上海市"
    version = require_scope("预测模型版本", source="forecast")
    assert "dt" not in version and "district" not in version


def test_m22_five_source_plan_is_supported_without_dropping_a_source():
    q = "9月7日查 MySQL 桩总数、Hive 区榜前五、HBase 桃浦镇曲线、实时最新告警、预测模型版本。"
    sources = explicit_sources(q)
    assert sources == ["history", "hive", "hbase", "realtime", "forecast"]
    parts = source_questions(q, sources)
    assert set(parts) == set(sources)
    assert "桩数" in parts["hive"]
    assert all("9月7日" in part for part in parts.values())
    for source in sources:
        clause = parts[source]
        if source == "realtime":
            clause = "实时" + clause
        elif source == "forecast":
            clause = "预测" + clause
        known = require_scope(clause, source=source)
        slots = resolve(clause, {}, {}, source=source)
        assert slots["route"] == source
        assert known.get("district") == "上海市" if source in {"history", "hive", "realtime"} else True
    plan = {"steps": [dict(id=f"s{i+1}", agent=src, tool="read", depends_on=[])
                       for i, src in enumerate(sources)] +
            [dict(id="s6", agent="answer", tool="merge", depends_on=[f"s{i+1}" for i in range(5)])]}
    assert len(validate_plan(plan, sources)) == 6


def test_m04_phrase_variants_keep_the_hive_to_hbase_curve_dependency():
    q = "Hive查9月7日全市日电量榜首街镇，再让HBase读取该街镇全天96点曲线，积分后与日电量核对是否一致。"
    sources = explicit_sources(q)
    assert sources == ["hive", "hbase"]
    assert curve_energy_check(q, sources)
    parts = source_questions(q, sources)
    assert "榜首街镇" in parts["hive"]
    assert "全天96点曲线" in parts["hbase"]
    alt = "Hive查9月7日全市日电量最高的镇，HBase取榜首街镇全天曲线，用积分值核验电量差值。"
    assert curve_energy_check(alt, explicit_sources(alt))
    assert not curve_energy_check("Hive查9月7日全市日电量，HBase查桃浦镇曲线", ["hive", "hbase"])
    alt = "用Hive查9月7日全市日充电量最高街镇，再用HBase读取榜首街镇全天96点负荷曲线，积分值与Hive比较差多少？"
    alt_sources = explicit_sources(alt)
    assert alt_sources == ["hive", "hbase"]
    alt_parts = source_questions(alt, alt_sources)
    assert curve_energy_check(alt, alt_sources)
    assert alt_parts["hbase"].count("HBase") == 0


@pytest.mark.parametrize("phrase", ["榜首街镇", "第一名街镇", "最高街镇"])
def test_generic_ranked_street_references_are_not_treated_as_unknown_locations(phrase):
    slots = resolve(f"9月7日全市日充电量{phrase}", {}, {}, source="hive")
    assert slots["rank_street"] is True
    assert slots["street"] is None
    assert not source_questions("Hive 与 HBase 核对9月7日桃浦镇曲线", ["hive", "hbase"]).get("mysql")


def test_m04_direct_district_street_rank_then_curve_is_valid_for_top_n():
    for position, ordinal in ((1, "第一名"), (2, "第二名")):
        q = f"查询浦东新区9月7日电量前三的街镇，再单独查{ordinal}街镇的96点负荷和峰值"
        facts = ground(q, {}, {})
        assert facts.ranked_position == position
        planned = validate(Plan(steps=fallback(facts)), facts)
        assert [step.tool for step in planned] == ["street_rank", "read", "peak"]
        assert planned[1].depends_on == ["s1"]


@pytest.mark.parametrize("question,day", [
    ("查9月7日桩最多的区，再单独查这个区电量前三的街镇，最后单独查第一名街镇的96点负荷和峰值", "2026-09-07"),
    ("查桩最多的区，再单独查这个区9月6日电量前三的街镇，最后单独查第一名街镇的96点负荷和峰值", "2026-09-06"),
])
def test_m17_word_order_variants_keep_static_and_daily_scope_separate(question, day):
    facts = ground(question, {}, {})
    assert facts.drill == ("pile_count", "energy_kwh", 1)
    assert facts.dates == [day]
    planned = validate(Plan(steps=hierarchy_steps(facts)), facts)
    assert [step.tool for step in planned] == ["district_rank", "street_rank", "read", "summarize"]


@pytest.mark.parametrize("question", [
    "9月7日实时slot73负载率最高的3格，并对比v5预测偏差",
    "9月7日实时负载率最高的3个网格，并对比同格v5预测偏差",
    "9月7日当前窗口容量利用率前三网格，列模型预测并算预测减实时差值",
    "9月7日最新回放中网格实时负载率排名前三，比较v5预测和实时的误差",
])
def test_m05_concepts_are_recognized_independent_of_word_order(question):
    assert m05_intent(question)["bundle"]


def test_m05_followup_recognizes_semantic_references_and_keeps_other_queries_out():
    assert m05_followup_intent("同一时段这三格的离线历史和模型预测值，逐格列差值", "live_grid_ratio_rank")
    assert not m05_followup_intent("查9月7日全市桩数", "live_grid_ratio_rank")


def test_district_pile_rank_is_citywide_but_does_not_add_a_date():
    known = require_scope("充电桩数量最多的5个区")
    slots = resolve("充电桩数量最多的5个区", {}, {})
    assert known == {"district": "上海市"}
    assert slots["dt"] is None and slots["ranking"]


def test_ambiguous_two_area_followup_asks_with_the_exact_choices():
    import asyncio
    from cpw_agent import SupervisorAgent
    agent = SupervisorAgent(allow_model=False)
    agent.session("ambiguous")["slots"] = {
        "dt": "2026-09-07", "explicit_dt": True, "areas": ["浦东新区", "杨浦区"],
        "metric": "pile_count", "slot": 0, "ranking": False,
    }
    result = asyncio.run(agent.turn("ambiguous", "它的日充电量呢？"))
    assert result["status"] == "clarify"
    assert result["clarification"]["missing"] == ["district"]
    assert [x["value"] for x in result["clarification"]["options"]] == ["浦东新区", "杨浦区"]
    assert result["scope"]["dt"] == "2026-09-07" and result["scope"]["district"] is None
    assert not result["trace"]["requests"]




def test_half_open_interval_maps_to_exact_two_quarter_hour_slots():
    import re
    q = "2026-09-07 17:45到18:15不含结束点，全市算充电量"
    m = re.search(r"(?<!\d)(\d{1,2}):(\d{2})\s*(?:到|至|~|～|-)\s*(\d{1,2}):(\d{2})", q)
    assert m
    start_h, start_m, end_h, end_m = map(int, m.groups())
    first = (start_h * 60 + start_m) // 15 + 1
    end = (end_h * 60 + end_m) // 15 + 1
    assert (first, end) == (72, 74)


@pytest.mark.parametrize("question", [
    "2026-09-07 全市正式模型v5网格评估指标",
    "2026-09-07 全市正式模型v5评估指标 WAPE MAE RMSE 网格指标",
])
def test_city_forecast_grid_metrics_do_not_request_a_single_grid(question):
    slots = resolve(question, {}, {})
    assert slots["route"] == "forecast"
    assert slots["grid"] is None
    assert slots["metric"] is None
    facts = ground(question, {}, {})
    assert "metrics" in facts.tools
    assert facts.grid is None


def test_forecast_grid_metrics_scope_validation_keeps_city_scope():
    known = require_scope("2026-09-07 全市正式模型v5网格评估指标")
    assert known["dt"] == "2026-09-07"
    assert known["district"] == "上海市"


def test_second_place_followup_uses_the_row_shown_in_previous_answer():
    previous = {
        "dt": "2026-09-07", "explicit_dt": True, "metric": "pile_count",
        "areas": [], "_last_rows": [
            {"district": "浦东新区", "pile_cnt": 17754},
            {"district": "杨浦区", "pile_cnt": 4939},
        ],
    }
    resolved = explicit_followup("第二名呢？", previous)
    assert "杨浦区" in resolved
    assert "2026-09-07" in resolved
    assert "桩" in resolved
    with_context_date = explicit_followup("第二名呢？ 2026-09-07", previous)
    assert with_context_date.count("2026-09-07") == 1


def test_short_day_followup_keeps_ranked_entity_and_changes_date():
    previous = {"dt": "2026-09-07", "explicit_dt": True,
                "metric": "pile_count", "areas": ["杨浦区"]}
    resolved = explicit_followup("它6号的日充电量呢？", previous)
    assert "9月6日" in resolved
    assert "杨浦区" in resolved
    assert "日充电量" in resolved


def test_quality_categories_keep_the_full_city_slot_and_request_quality_mode():
    slots = resolve("2026-09-07 slot73全市负荷质量分类，缺报、实报零、实报非零各多少", {}, {})
    assert slots["dt"] == "2026-09-07"
    assert slots["slot"] == 73
    assert slots["areas"] == []
    assert slots["intent"] == "quality"


def test_source_comparison_reference_does_not_create_a_duplicate_hive_read():
    q = "用Hive先找9月7日电量第一的街镇，再用HBase查它当天96点负荷。用曲线反算日电量，跟Hive比差多少？"
    parts = source_questions(q, ["hive", "hbase"])
    assert set(parts) == {"hive", "hbase"}
    assert "9月7日" in parts["hive"]
    assert parts["hbase"].count("HBase") == 0
    assert "Hive比" in parts["hbase"]


def test_m04_source_slots_allow_citywide_hive_rank_and_hbase_curve():
    import re
    q = "用 Hive 先找9月7日电量第一的街镇，再用 HBase 查它当天96点负荷。用曲线反算日电量，跟 Hive 比差多少？"
    sources = explicit_sources(q)
    parts = source_questions(q, sources)
    hive_text = parts["hive"] + " 全市"
    hbase_text = re.sub(r"(?:跟|与|和)?\s*Hive\s*比(?:差多少|差值|对账)?", "", parts["hbase"], flags=re.I)
    hbase_text = re.sub(r"用?曲线反算日电量", "", hbase_text) + " 上海市"
    hive = resolve(hive_text, {}, {}, source="hive")
    hbase = resolve(hbase_text, {}, {}, source="hbase")
    assert sources == ["hive", "hbase"]
    assert hive["rank_street"] and hive["top"] == 1 and hive["route"] == "hive"
    assert hbase["metric"] == "charge_load" and hbase["route"] == "hbase"


def test_first_ranked_street_does_not_ask_for_top_n_again():
    known = require_scope("9月7日全市日充电量第一的街镇")
    assert known["dt"] == "2026-09-07"
    assert known["district"] == "上海市"
    slots = resolve("9月7日全市日充电量第一的街镇", {}, {})
    assert slots["top"] == 1
    assert slots["rank_street"] is True


def test_grid_id_adjacent_to_chinese_is_not_misread_as_missing():
    card = clarification_for("9月7日123_117在slot73有实时负荷", "当前组合范围不支持。")
    assert card["missing"] == ["clarification"]

