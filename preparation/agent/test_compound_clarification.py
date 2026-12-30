from cpw_agent import apply_supplements, independent_query_clauses
from resolver import resolve
from source_execution import explicit_sources, ranked_street_curve_dependency, source_questions


def test_metric_followup_binds_to_the_hive_ranking_clause():
    question = apply_supplements(
        "9月7日 Hive 区榜前五、HBase 桃浦镇曲线，"
        "补充条件：补充字段：metric，日充电量")
    parts = source_questions(question, explicit_sources(question))
    hive = resolve(parts["hive"], {}, {}, source="hive")
    hbase = resolve(parts["hbase"], {}, {}, source="hbase")
    assert hive["metric"] == "energy_kwh"
    assert hive["ranking"]
    assert hbase["street"] == "桃浦镇"
    assert hbase["metric"] == "charge_load"


def test_city_scope_followup_binds_to_rank_source_and_keeps_hbase_anaphora():
    question = apply_supplements(
        "用 Hive 先找9月7日日电量第一的街镇，再用 HBase 查它当天96点负荷。"
        "，补充条件：补充字段：location，全市")
    parts = source_questions(question, explicit_sources(question))
    assert "全市" in parts["hive"]
    assert "全市" not in parts["hbase"]
    assert "它当天96点负荷" in parts["hbase"]
    assert ranked_street_curve_dependency(question, explicit_sources(question))


def test_rank_to_curve_dependency_does_not_require_an_extra_integral_request():
    for question in (
        "用Hive先找9月7日日电量第一的街镇，再用HBase查它当天96点负荷。",
        "Hive查9月7日全市日充电量最高街镇，再用HBase读取该镇全天负荷曲线。",
        "Hive查9月7日全市日电量榜首街镇，HBase读取该街镇96点曲线。",
        "Hive查9月7日全市电量榜首街镇，HBase读其全天96点负荷曲线。",
    ):
        assert ranked_street_curve_dependency(question, explicit_sources(question))
    independent = "Hive查9月7日全市区桩数前五，HBase查桃浦镇全天曲线"
    assert not ranked_street_curve_dependency(independent, explicit_sources(independent))


def test_single_date_followup_propagates_to_each_date_sensitive_sibling():
    question = apply_supplements(
        "查日充电量最高的10个街道和18点的全市充电负荷是多少，"
        "补充条件：补充字段：date，2026-09-02")
    clauses = independent_query_clauses(question)
    assert len(clauses) == 2
    assert all("2026-09-02" in clause for clause in clauses)
    assert resolve(clauses[0], {}, {})["metric"] == "energy_kwh"
    assert resolve(clauses[1], {}, {})["metric"] == "charge_load"

