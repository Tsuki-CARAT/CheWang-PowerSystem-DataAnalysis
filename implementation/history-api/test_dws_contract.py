"""Live contract checks through the official dashboard and isolated GPU worker."""
import json
from pathlib import Path
import httpx
import pytest
from forecast import dws_release
RELEASE,DATASET,WEIGHT_SHA=dws_release.RELEASE,dws_release.DATASET,dws_release.WEIGHT_SHA

BASE="http://127.0.0.1:8320/api/v1/forecast"
WORKER="http://127.0.0.1:8014"
E=Path(__file__).resolve().parent / "evidence"


def test_release_identity_and_city_metrics():
    with httpx.Client(trust_env=False,timeout=20) as c:
        for path in ["release","metrics","series","grids/123_133","alerts?slot=72"]:
            a=c.get(BASE+"/"+path)
            b=c.get(WORKER+"/api/v1/forecast/"+path)
            assert a.status_code==b.status_code==200
            assert a.json()["data"]==b.json()["data"]
            for r in [a,b]:
                meta=r.json()["meta"]
                assert meta["release_id"]==RELEASE and meta["dataset_id"]==DATASET
                assert meta["weight_sha256"]==WEIGHT_SHA
        legacy=c.get(WORKER+"/api/forecast/city?date=2026-09-07").json()
        assert legacy["data"]["metrics"]["n"]==451070


def test_rules_and_risk_mapping():
    with httpx.Client(trust_env=False) as c:
        official=c.get(BASE+"/alerts?slot=72").json()["data"]
        assert c.get(BASE+"/alerts?slot=72&overload=1.4").status_code==422
        assert c.get(BASE+"/alerts?slot=72&queue=.95").status_code==422
        trial=c.get(BASE+"/alerts?slot=72&queue=.95&mode=trial").json()["data"]
        assert trial["thresholds"]["trial"] and trial["total"]<official["total"]
        assert c.get(BASE+"/alerts?slot=72").json()["data"]==official
        assert all(i["risk_level"]==("critical" if i["overload"] else "warning") for i in official["items"])
        missing=c.get(BASE+"/alerts?slot=96").json()["data"]["windows"]
        assert all(w["risk_level"] is None and w["status"]=="missing" for w in missing)


def test_request_through_worker_api_and_vite():
    body=json.loads((E/"dws-request-example.json").read_text(encoding="utf-8"))
    with httpx.Client(trust_env=False,timeout=100) as c:
        health = c.get(WORKER + "/health").raise_for_status().json()
        assert health["inference_ready"] and health["release_id"] == RELEASE
        profile = {"cpu": "deterministic-single-origin-cpu-fp32-v1",
                   "cuda": "deterministic-single-origin-bf16-v1"}[health["device"]]
        replies=[]
        for base in [WORKER+"/api/v1/forecast",BASE,"http://127.0.0.1:8197/api/v1/forecast"]:
            r=c.post(base+"/predict",json=body)
            assert r.status_code==200,r.text[:200]
            d=r.json()
            assert d["meta"]["source_mode"]=="historical_context_inference"
            assert d["meta"]["release_id"]==RELEASE and d["meta"]["scenario"]
            assert d["meta"]["inference_profile"] == profile
            replies.append(d["data"])
        assert replies[0]==replies[1]==replies[2]
        body["features"][0]=body["features"][0][:-1]
        assert c.post(BASE+"/predict",json=body).status_code==422
        body=json.loads((E/"dws-request-example.json").read_text(encoding="utf-8"))
        body["data_date"]="2026-09-08"
        assert c.post(BASE+"/predict",json=body).status_code==404


def test_legacy_alert_time_conversion_and_new_envelope():
    with httpx.Client(trust_env=False) as c:
        old=c.get(WORKER+"/api/forecast/alerts?date=2026-09-07&slot=73").json()
        new=c.get(BASE+"/alerts?date=2026-09-07&slot=72").json()
        assert old["data"]==new["data"]
        assert old["meta"]["legacy_first_target_slot"]==73
