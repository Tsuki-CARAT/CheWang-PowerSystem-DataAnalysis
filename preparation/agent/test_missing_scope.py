"""No business reads before the user has specified a usable scope."""
import asyncio

import pytest
from cpw_agent import SupervisorAgent


@pytest.mark.parametrize("q,missing", [
    ("17:45负荷最高的网格","date"),
    ("日充电量最高的5个街道","date"),
    ("9月6日17:45负荷最高的网格","location"),
    ("9月6日日充电量最高的5个街道","location"),
    ("9月6日全市充电负荷","slot"),
    ("9月6日全市查一下","metric"),
    ("9月6日全市街道电量排名","top"),
    ("9月7日杨浦区平均负载率","slot"),
    ("9月7日杨浦区全天平均负载率","aggregation"),
    ("网格92_131日充电量","date"),
    ("9月7日全市桩数排名","top"),
    ("9月7日全市负载率超过1%的网格有多少","slot"),
    ("9月7日全市街道排名","metric"),
    ("Hive全市日充电量","date"),
    ("HBase桃浦镇96点负荷曲线","date"),
    ("全市预测评估指标","date"),
    ("9月7日全市预测评估指标","model"),
    ("实时负荷","window"),
    ("最新实时负荷","location"),
    ("全市电量和桩数","date"),
    ("Hive全市9月7日桩数，HBase全天负荷曲线","location"),
])
def test_no_execution(q,missing):
    a=SupervisorAgent(allow_model=False)
    ctx=dict(dt="2026-09-07",district="浦东新区",slot=72,metric="charge_load")
    a.session("s")["slots"]=dict(ctx,explicit_dt=True,areas=["浦东新区"])
    r=asyncio.run(a.turn("s",q,scope=ctx))
    assert r["status"]=="clarify", r["answer"]
    assert r["clarification"]["missing"]==[missing]
    assert not r["trace"]["requests"] and not r["sql"] and not r["rows"]
    if missing=="date":
        assert not r["scope"]["dt"]
    if missing=="location":
        assert not r["scope"]["district"]


def test_street_rank_does_not_default_to_city_after_date_is_known():
    a=SupervisorAgent(allow_model=False)
    r=asyncio.run(a.turn("street-rank","2026-09-02 日充电量最高的10个街道"))
    assert r["status"]=="clarify"
    assert r["clarification"]["missing"]==["location"]
    assert not r["trace"]["requests"] and not r["rows"]
