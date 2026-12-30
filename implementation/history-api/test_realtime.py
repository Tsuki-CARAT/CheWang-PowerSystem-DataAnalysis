"""End-to-end checks against the local integration proxy, without altering live results."""
import math
import httpx
import pytest
from database import reader

@pytest.fixture(scope="module")
def client():
    with httpx.Client(base_url="http://127.0.0.1:8197/api/v1/", trust_env=False, timeout=10) as c:
        yield c

def fetch(c, path, **params):
    r = c.get(path, params=params)
    r.raise_for_status()
    payload = r.json()
    assert payload["meta"]["source_mode"]=="ods_replay" and payload["meta"]["placeholder"] is False
    return payload


def test_current(client):
    result = fetch(client,"realtime/current")
    data = result["data"]
    assert result["meta"]["status"] in ("running","stale")
    assert data["window_start"].endswith("+08:00")
    assert data["offline"]["grids"] == 5000
    assert data["delta"] == dict(charge_load=0, veh=0, chg_veh=0)
    assert data["realtime"]["online_piles"]>0
    assert data["realtime"]["alert_count"] == len(data["alerts"])
    assert len(set(a["alert_id"] for a in data["alerts"]))==len(data["alerts"])
    assert all(a["slot"]==data["slot"] for a in data["alerts"])
    assert data["alerts"]==fetch(client,"alerts")["data"]["items"]


@pytest.mark.parametrize("mode", ["grid","district"])
def test_live_map(client,mode):
    d=fetch(client,"realtime/current")["data"]
    params=dict(dt=d["window_start"][:10],slot=d["slot"],mode=mode,metric="charge_load",source="realtime")
    r=fetch(client,"heatmap",**params)
    rows=r["data"]["points"]
    assert r["data"]["window_start"]==d["window_start"]
    assert len(rows)==(5000 if mode=="grid" else 16)
    assert math.isclose(sum(r["value"] for r in rows if not r["missing"]),d["realtime"]["charge_load"],abs_tol=1e-6)
    if mode=="grid":
        with reader() as q:
            db=q("SELECT grid_id,charge_load FROM rt_grid_15min WHERE window_start=%s", d["window_start"][:19])
        assert {r["grid_id"]:r["charge_load"] for r in db}=={r["id"]:r["value"] for r in rows}
        assert sum(r["missing"] for r in rows)==d["realtime"]["missing_grids"]
        assert all(r["missing"]==(r["value"] is None) for r in rows)
    else:
        assert sum(r["grid_count"] for r in rows)==5000
        assert sum(r["missing_count"] for r in rows)==d["realtime"]["missing_grids"]
    params["slot"]=1 if d["slot"]!=1 else 2
    assert client.get("heatmap",params=params).status_code==404


def test_live_grid_load_ratio_is_power_over_registered_capacity(client):
    d=fetch(client,"realtime/current")["data"]
    params=dict(dt=d["window_start"][:10],slot=d["slot"],mode="grid",
                metric="load_ratio",source="realtime")
    rows=fetch(client,"heatmap",**params)["data"]["points"]
    assert len(rows)==5000
    with reader() as q:
        expected=q("""SELECT r.grid_id AS id,r.charge_load/NULLIF(a.capacity_kw,0) AS value
                     FROM rt_grid_15min r JOIN ads_grid_15min a ON a.grid_id=r.grid_id
                     AND a.dt=%s AND a.slot=%s WHERE r.window_start=%s AND r.source_mode=%s
                     ORDER BY r.grid_id""",d["window_start"][:10].replace("-",""),d["slot"],
                    d["window_start"][:19],d["source_mode"])
    assert len(expected)==5000
    assert {r["id"]:r["value"] for r in rows}=={r["id"]:r["value"] for r in expected}


def test_rules(client):
    rows=fetch(client,"rules")["data"]["rules"]
    assert {r["id"]:r["adjustable"] for r in rows}=={"R-OVERLOAD":False,"R-CITY-PEAK":True,"R-MISSING":True}
    assert rows[0]["threshold"]==.05
    for rule,value,code in [("R-OVERLOAD",.8,403),("R-MISSING",1.1,422),("R-CITY-PEAK",-1,422),
                            ("R-MISSING",.000000001,422),("R-UNKNOWN",1,403)]:
        assert client.patch("rules/"+rule,json=dict(threshold=value)).status_code==code
    assert client.patch("rules/R-MISSING",json=dict(threshold=.05),headers={"origin":"http://example.invalid"}).status_code==403
    assert fetch(client,"rules")["data"]["rules"]==rows


def test_bad_ack(client):
    assert client.patch("alerts/invalid/ack",json={"acknowledged_by":"dashboard"}).status_code==404
    assert client.patch("alerts/invalid/ack",json={"acknowledged_by":""}).status_code==422
