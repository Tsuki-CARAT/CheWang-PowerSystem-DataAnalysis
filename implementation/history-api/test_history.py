"""Live tests through the local integration Vite proxy and a read-only MySQL session."""
import math
import httpx
import pytest
from database import reader

@pytest.fixture(scope="module")
def client():
    with httpx.Client(base_url="http://127.0.0.1:8197/api/v1/", trust_env=False, timeout=10) as c:
        yield c

def get(c, path, **params):
    r = c.get(path, params=params)
    assert r.status_code == 200, (r.url,r.status_code,r.text[:120])
    body = r.json()
    m = body["meta"]
    assert m["source"]=="mysql" and m["status"]=="ok" and not m["placeholder"]
    assert m["provenance"] and m["trace_id"]
    return body["data"]

def test_read_only(client):
    with reader() as q:
        assert q("SELECT @@session.transaction_read_only AS ro")[0]["ro"]==1
        assert q("SHOW SESSION STATUS LIKE 'Ssl_cipher'")[0]["Value"]
    assert client.get("health").json()["read_only"] is True

@pytest.mark.parametrize("i",range(1,8))
def test_history(client,i):
    dt=f"2026-09-{i:02}"
    k=get(client,"kpi",dt=dt)
    assert (k["grid_count"],k["grid_with_pile_count"],k["pile_count"])==(28110,5000,56708)
    assert len(k["structure"])==4 and len(k["week"])==7
    assert sum(x["kw"] for x in k["structure"])==k["capacity_kw"]==7176144
    pts=get(client,"timeseries",dt=dt)["points"]
    assert [r["slot"] for r in pts]==list(range(1,97))
    assert math.isclose(sum(r["charge_load"] for r in pts)*.25,k["energy_kwh"])
    assert math.isclose(max(r["charge_load"] for r in pts),k["peak_load_kw"])
    q=get(client,"quality",dt=dt)["points"]
    assert len(q)==96 and sum(x["missing_power"] for x in q[68:80])==k["missing"]
    assert [x["missing_count"] for x in pts]==[x["missing_power"] for x in q]
    assert sum(r["missing_15min"] for r in q)==k["missing_15min"]
    if i==7:
        assert k["missing"]==10519 and k["peak_slot"]==72 and abs(k["energy_kwh"]-2465487.45)<.001
        assert q[72]["missing_power"]==866 and q[72]["missing_15min"]==1163

@pytest.mark.parametrize("slot,metric",[(0,k) for k in "energy_kwh avg_load_kw load_ratio veh_avg capacity_kw pile_cnt".split()]+
                         [(73,k) for k in "charge_load load_ratio station_load pv_gen veh chg".split()])
def test_map(client,slot,metric):
    p=dict(slot=slot,metric=metric,source="history")
    pts=get(client,"heatmap",**p)["points"]
    n=5000 if slot else 28110
    assert len(pts)==len({r["id"] for r in pts})==n
    assert all((r["value"] is None)==r["missing"] for r in pts)
    districts=get(client,"heatmap",mode="district",**p)["points"]
    assert len(districts)==16 and sum(r["grid_count"] for r in districts)==n
    if metric=="charge_load":
        assert sum(x["missing"] for x in pts)==866
        assert any(x["value"]==0 and not x["missing"] for x in pts)
        assert math.isclose(sum(x["value"] for x in pts if not x["missing"]),170906.0)
    if metric=="energy_kwh":
        assert math.isclose(sum(x["value"] for x in pts if not x["missing"]),2465487.45)

def test_navigation(client):
    all_streets=get(client,"rankings/streets",limit=226)["items"]
    assert len(all_streets)==226 and all_streets[0]["jd_name"]=="桃浦镇"
    assert get(client,"rankings/districts")["items"][0]["xzq_name"]=="杨浦区"
    for m in "grid_count pile_count capacity_kw load_ratio missing".split():
        assert len(get(client,"rankings/districts",metric=m)["items"])==16
    for m in ("holes","current_ratio","charge_load"):
        assert len(get(client,"rankings/districts",metric=m,slot=73)["items"])==16
    for scope,ident in [("district","杨浦区"),("street","长海路街道"),("grid","123_133")]:
        assert len(get(client,"timeseries",scope=scope,id=ident)["points"])==96
    gaps=get(client,"supply-demand/gaps")
    assert gaps["items"][0]["grid_id"]=="92_131" and len(gaps["items"])==len(gaps["idle"])==50
    assert get(client,"grids/92_131")["jd_name"]=="桃浦镇"
    assert get(client,"grids/123_133",slot=73)["current"]["slot"]==73

def test_contract(client):
    for path,params in [("kpi",dict(dt="20260908")),("heatmap",dict(slot=97)),
                        ("rankings/streets",dict(limit=227)),("heatmap",dict(metric="unknown")),
                        ("timeseries",dict(scope="street"))]:
        assert client.get(path,params=params).status_code==422
    assert client.get("grids/unknown").status_code==404
    assert client.get("forecast/series").json()["meta"]["placeholder"] is False
    assert client.get("realtime/current").json()["meta"]["source_mode"]=="ods_replay"
