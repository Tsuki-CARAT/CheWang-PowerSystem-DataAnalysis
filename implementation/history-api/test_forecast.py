"""Run against the independent 8197 integration, including live database and archive checks."""
import csv
import math
import httpx
import pytest
from forecast import ROOT,MODEL,DAY,DT

@pytest.fixture(scope="module")
def client():
    with httpx.Client(base_url="http://127.0.0.1:8197/api/v1/",trust_env=False,timeout=10) as c:
        yield c

def get(c,route,**params):
    r=c.get(route,params=params)
    assert r.status_code==200, (r.url,r.status_code,r.text[:100])
    d=r.json()
    assert d["meta"]["placeholder"] is False and d["meta"]["model_version"]==MODEL
    assert d["meta"]["source"]=="mysql" and d["meta"]["source_mode"]=="historical_replay"
    return d["data"]

def test_series(client):
    d=get(client,"forecast/series",date=DAY,dt=DT,scope="city",horizon=1)
    assert d["metrics"]==get(client,"forecast/metrics")["metrics"]
    assert d["metrics"]["n"]==451070
    assert d["metrics"]["wape"]==pytest.approx(.399005662)
    assert d["baseline"]["wape"]==pytest.approx(.460837978)
    with (ROOT/"series.csv").open(encoding="utf-8-sig") as f:
        for j,(p,r) in enumerate(zip(d["points"],csv.DictReader(f),strict=True),1):
            assert p["slot"]==j==int(r["slot"])
            assert p["n_predicted"]==5000 and p["n_scored"]==int(r["n_scored"])
            for key in ["actual_kw","pred_kw","lower_kw","upper_kw"]:
                assert abs(p[key]-float(r[key]))<.00001
    assert j==96 and d["points"][72]["fault"]

@pytest.mark.parametrize("slot",[1,18,73,96])
def test_map(client,slot):
    args=dict(slot=slot,source="forecast",metric="charge_load",dt=DAY)
    rows=get(client,"heatmap",**args)["points"]
    areas=get(client,"heatmap",mode="district",**args)["points"]
    assert len({p["id"] for p in rows})==len(rows)==5000
    assert len(areas)==16 and sum(r["grid_count"] for r in areas)==5000
    assert math.isclose(sum(p["value"] for p in rows),sum(p["value"] for p in areas))
    pt=get(client,"forecast/grids/123_133")["points"][slot-1]
    assert pt["pred_kw"]==next(p["value"] for p in rows if p["id"]=="123_133")
    assert pt["lower_kw"]<=pt["pred_kw"]<=pt["upper_kw"]

@pytest.mark.parametrize("slot",[0,17,72,93,95,96])
def test_horizons(client,slot):
    d=get(client,"forecast/alerts",slot=slot,horizon=4)
    assert len(d["windows"])==4
    assert [w["slot"] for w in d["windows"]]==list(range(slot+1,slot+5))
    assert sum(w["count"] for w in d["windows"])==d["total"]==len(d["items"])
    assert all(w["level"]=="missing" for w in d["windows"] if w["slot"]>96)
    for item in d["items"]:
        assert item["input_time_idx"]==575+slot
        assert item["slot"]==slot+item["horizon"]<=96
        assert item["overload"]==(item["pred_kw"]>.9*item["capacity_kw"])
        assert item["queue"]==(item["pred_veh"]>.8*item["pile_cnt"])
        assert item["queue"] or item["overload"]

def test_thresholds(client):
    default=get(client,"forecast/alerts",slot=72)
    for name,delta in [("queue",.95),("overload",1.4)]:
        adjusted=get(client,"forecast/alerts",slot=72,mode="trial",**{name:delta})
        assert adjusted["thresholds"]["trial"] and adjusted["total"]<default["total"]
    assert get(client,"forecast/alerts",slot=72)==default

def test_dates(client):
    for route in ("forecast/series","forecast/metrics","forecast/alerts"):
        assert client.get(route,params={"dt":"20260901"}).status_code==404
    assert client.get("heatmap",params=dict(dt="2026-09-01",source="forecast",slot=17)).status_code==404
    assert client.get("forecast/series?date=2026-09-01&dt=2026-09-07").status_code==404
    for route in ("forecast/series?horizon=2","forecast/alerts?queue=-1","forecast/alerts?slot=97"):
        assert client.get(route).status_code==422
    assert httpx.get("http://127.0.0.1:8196/api/v1/forecast/series",trust_env=False).json()["meta"]["placeholder"] is True
