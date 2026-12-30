"""Policy-only tests. No database responses or model outputs are mocked."""
import pytest
import sqlglot
from sqlglot import exp

from hive_engine import compile_select
from source_execution import explicit_sources, source_questions, validate_plan


@pytest.mark.parametrize("table,fields,filters,limit", [
    ("ads_kpi;DROP TABLE x", ["pile_cnt"], {"dt": "20260907"}, 1),
    ("mysql.user", ["pile_cnt"], {"dt": "20260907"}, 1),
    ("ads_kpi", ["password"], {"dt": "20260907"}, 1),
    ("ads_kpi", ["pile_cnt"], {}, 1),
    ("ads_kpi", ["pile_cnt"], {"dt": "20260908"}, 1),
    ("ads_kpi", ["pile_cnt"], {"dt": "20260907"}, 501),
    ("ads_kpi", ["pile_cnt"], {"dt": "20260907", "pile_cnt": 1}, 1),
    ("ads_street_series", ["slot"], {"dt": "20260907", "slot": True}, 1),
])
def test_hive_policy_rejects(table, fields, filters, limit):
    with pytest.raises(ValueError):
        compile_select(table, fields, filters, limit)


def test_hive_values_are_literals():
    value = "a' OR 1=1 --"
    sql = compile_select("ads_street_daily", ["pile_cnt"], {"dt": "20260907", "jd_name": value})
    tree = sqlglot.parse_one(sql, dialect="hive")
    assert isinstance(tree, exp.Select)
    assert len(list(tree.find_all(exp.Table))) == 1
    assert tree.find(exp.Table).db == "cpw_agent_ads"
    assert value in [node.this for node in tree.find_all(exp.Literal)]
    assert not list(tree.find_all(exp.Or))


def test_source_binding():
    question = "分别查询Hive全市充电量，HBase桃浦镇负荷曲线，实时负荷，预测评估指标"
    sources = explicit_sources(question)
    assert sources == ["hive", "hbase", "realtime", "forecast"]
    assert source_questions(question, sources)["hbase"] == "桃浦镇负荷曲线"
    q = "Hive和HBase核对桃浦镇全天负荷曲线"
    parts = source_questions(q, explicit_sources(q))
    assert parts["hive"] == parts["hbase"]


def test_source_alias_and_shared_date_are_safe():
    q = "分别查询Hive全市 2026-09-07 日充电量，HBase桃浦镇全天负荷曲线，预测v5评估指标"
    sources = explicit_sources(q)
    assert sources == ["hive", "hbase", "forecast"]
    parts = source_questions(q, sources)
    assert all("2026-09-07" in value for value in parts.values())


def test_plan_cannot_add_tools_or_arguments():
    plan = {"steps": [dict(id="s1", agent="hive", tool="read", depends_on=[]),
                       dict(id="s2", agent="hbase", tool="read", depends_on=[]),
                       dict(id="s3", agent="answer", tool="merge", depends_on=["s1", "s2"])]}
    assert len(validate_plan(plan, ["hive", "hbase"])) == 3
    for agent in ("shell", "forecast", "answer"):
        invalid = {"steps": [{**plan["steps"][0], "agent": agent}, *plan["steps"][1:]]}
        with pytest.raises(ValueError):
            validate_plan(invalid, ["hive", "hbase"])
    with pytest.raises(ValueError):
        validate_plan({"steps": [{**plan["steps"][0], "sql": "SELECT 1"}, *plan["steps"][1:]]}, ["hive", "hbase"])
    with pytest.raises(ValueError):
        validate_plan({"steps": [*plan["steps"][:2], {**plan["steps"][2], "depends_on": ["s1", "s1"]}]}, ["hive", "hbase"])
