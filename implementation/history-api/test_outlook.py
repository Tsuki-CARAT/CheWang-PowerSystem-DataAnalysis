"""Offline contract and fault tests. The real gateway is checked separately."""
from fastapi.testclient import TestClient
from app import app
import outlook as o
import pytest
import numpy as np

client=TestClient(app)
def request(grid="100_119",**params):
    return client.get(f"/api/v1/forecast/grids/{grid}/outlook",params=params)

@pytest.mark.parametrize("model",["v5","full82"])
@pytest.mark.parametrize("slot",[0,17,72,93,95,96])
def test_same_origin(model,slot):
    r=request(slot=slot,model=model)
    assert r.status_code==200,r.text[:150]
    data=r.json()["data"]
    meta=r.json()["meta"]
    assert meta["scenario"]==(model=="full82") and not meta["placeholder"]
    assert data["input_time_idx"]==575+slot and len(data["points"])==4
    ids,a,_=o.source(model)
    for h,p in enumerate(data["points"],1):
        assert p["horizon"]==h and p["minutes"]==15*h
        if slot+h>96:
            assert p["slot"] is None and p["level"]=="missing" and p["risk_level"] is None
            assert p["pred_kw"] is None and p["target_at"] is None and p["overload"] is None
            continue
        assert p["slot"]==slot+h and p["target_time_idx"]==data["input_time_idx"]+h
        k=slot+h-1
        for field,name in [("pred_kw","load"),("pred_veh","cars")]:
            v=a[name][h-1,k,ids["100_119"]]
            assert p[field]==(float(v) if np.isfinite(v) else None)
        if h>1:assert p["lower_kw"] is None and p["upper_kw"] is None
        elif p["pred_kw"] is not None:assert p["lower_kw"]<=p["pred_kw"]<=p["upper_kw"]

def test_default_official_and_rules():
    d=request(slot=72).json()
    assert d["meta"]["release_id"]==o.fc.dws_release.RELEASE
    assert d["data"]["points"][0]["level"]=="normal"
    assert request("103_132",slot=72).json()["data"]["points"][0]["level"]=="overload"
    assert request("100_132",slot=72).json()["data"]["points"][0]["level"]=="queue"
    assert request(slot=72,mode="trial",queue=.95).json()["data"]["thresholds"]["trial"]
    assert request(slot=72).json()["data"]==d["data"]
    assert request(slot=72,release_id="wrong").status_code==409

def test_boundaries_and_missing():
    assert o.classify(90,8,100,10,.8)["level"]=="normal"
    both=o.classify(91,9,100,10,.8)
    assert both["level"]=="overload" and both["queue"] and both["risk_level"]=="critical"
    assert o.classify(0,9,100,10,.95)["level"]=="normal"
    assert o.classify(None,9,100,10,.8)["level"]=="queue"
    assert o.classify(0,None,100,10,.8)["level"]=="missing"
    assert o.classify(None,None,100,10,.8)["status"]=="missing"
    for grid,status in [("100_127","missing"),("100_134","partial")]:
        for p in request(grid,model="full82",slot=72).json()["data"]["points"]:
            assert p["status"]==status and p["level"]!="normal"

@pytest.mark.parametrize("params",[{},dict(slot=97),dict(slot=-1),dict(slot=1,queue=.95),
    dict(slot=0,model="mock"),dict(slot=1,overload=.95,mode="trial"),dict(slot=1,mode="trial",queue=0)])
def test_rejection(params):
    assert request(**params).status_code==422

def test_outside():
    assert request(slot=72,dt="20260906").status_code==404
    assert request("invalid",slot=72).status_code==404

def test_bad_archive(tmp_path,monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(o,"ROOT",tmp_path)
        assert request(slot=72,model="full82").status_code==503
        (tmp_path/"manifest.json").write_text("{}")
        (tmp_path/"four_steps.npz").write_bytes(b"wrong")
        assert request(slot=72,model="full82").status_code==503
        assert request(slot=72).status_code==200
    assert request(slot=72,model="full82").status_code==200
