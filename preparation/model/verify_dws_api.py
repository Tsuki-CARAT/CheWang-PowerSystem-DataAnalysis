"""Standalone GPU acceptance, without changing any published artifacts or database rows."""
import copy
import json
import time
from unittest.mock import patch
import numpy as np
from fastapi.testclient import TestClient
import dws_api
import dws_inference
from dws_release import HERE,ROOT,DATA,RELEASE,metadata,sha,read

OUT=HERE.parents[1]/"implementation/history-api/evidence"
OUT.mkdir(exist_ok=True)
evidence=dict(release=metadata(),checks=[],parity=[])
c=TestClient(dws_api.app,raise_server_exceptions=False)
z=np.load(ROOT/"warnings.npz")
info=read(DATA/"panel/panel.json")
ids=info["ids"]


def payload(slot, subset=None):
    day=6 if slot==0 else 7
    idx=95 if slot==0 else slot-1
    a=np.load(DATA/f"panel/2026090{day}.npy",mmap_mode="r")[idx]
    bad=np.load(DATA/f"panel/2026090{day}-dirty.npy")[idx]
    ix=np.arange(5000) if subset is None else np.asarray(subset)
    arr=a[ix].astype("d")
    return dict(data_date=f"2026-09-0{day}",slot=96 if slot==0 else slot,horizon=1,
        grid_ids=[ids[i] for i in ix],features=np.where(np.isfinite(arr),arr,None).tolist(),
        dirty=bad[ix].tolist(),release_id=RELEASE)


def post(body,code=200):
    response=c.post("/api/v1/forecast/predict",json=body)
    assert response.status_code==code,(response.status_code,response.text[:300])
    return response.json()


t=time.time()
h=c.get("/health")
assert h.status_code==200 and h.json()["inference_ready"] and h.json()["device"]=="cuda",h.text
evidence["startup_seconds"]=time.time()-t
for slot in [0,17,72,93,95]:
    body=payload(slot)
    t=time.time()
    r=post(body)
    assert r["meta"]["release_id"]==RELEASE and r["meta"]["scenario"]
    rows=r["data"]["predictions"]
    assert len(rows)==5000 and r["data"]["input_time_idx"]==575+slot
    parity=dict(input_slot=slot,seconds=time.time()-t,leads=[])
    for lead in range(1,min(4,96-slot)+1):
        got=np.asarray([v["alerts"][lead-1]["charge_load_kw"] for v in rows])
        cars=np.asarray([v["alerts"][lead-1]["pred_charging_vehicle"] for v in rows])
        target=slot+lead
        delta=abs(got-z["load"][lead-1,target-1])
        cd=abs(cars-z["cars"][lead-1,target-1])
        assert np.isfinite(got).all() and (got>=0).all()
        assert delta.mean()<.02 and cd.mean()<.01,(slot,lead,delta.mean(),cd.mean())
        assert all(v["alerts"][lead-1]["slot"]==target and
                   v["alerts"][lead-1]["target_time_idx"]==575+target for v in rows)
        parity["leads"].append(dict(lead=lead,target_slot=target,
             max_abs_kw=float(delta.max()),mean_abs_kw=float(delta.mean()),p99_abs_kw=float(np.quantile(delta,.99)),max_abs_cars=float(cd.max()),mean_abs_cars=float(cd.mean()),overload_changed=int(((got>.9*np.asarray(info["capacity"]))!=(z["load"][lead-1,target-1]>.9*np.asarray(info["capacity"]))).sum()),queue_changed=int(((cars>.8*np.asarray(info["pile_count"]))!=(z["cars"][lead-1,target-1]>.8*np.asarray(info["pile_count"]))).sum())))
    evidence["parity"].append(parity)
    print("PARITY",parity,flush=True)

sample=payload(72,[0])
base=post(sample)
for size in [81,83]:
    b=copy.deepcopy(sample)
    b["features"][0]=(b["features"][0]+[0]*83)[:size]
    post(b,422)
    evidence["checks"].append(f"reject_{size}_channels")
for field,value in [("release_id","wrong"),("model_version","cpw-demand-v4"),("slot",0),
                     ("data_date","2027-01-01"),("grid_ids",["unknown"])]:
    b=copy.deepcopy(sample);b[field]=value
    post(b,404 if field=="data_date" else 422)
    evidence["checks"].append("reject_"+field)
for name,idx,value in [("negative",0,-1),("SOC",56,101),("float32_overflow",0,1e100)]:
    b=copy.deepcopy(sample);b["features"][0][idx]=value
    post(b,422);evidence["checks"].append("reject_"+name)
for value in ["NaN","Infinity"]:
    b=copy.deepcopy(sample);b["features"][0][0]=value
    post(b,422);evidence["checks"].append("reject_"+value)
b=copy.deepcopy(sample);b["grid_ids"]*=2;b["features"]*=2;b["dirty"]*=2
post(b,422);evidence["checks"].append("reject_duplicate_grid")
b=copy.deepcopy(sample);b["features"][0]=[None]*82;b["dirty"]=[True]
missing=post(b)
assert missing["data"]["predictions"][0]["missing_rate"]==1
b["dirty"]=[False]
assert post(b)["data"]["predictions"][0]["missing_rate"]==1
evidence["checks"].append("null_and_dirty_preserve_missing")
b=copy.deepcopy(sample);b["features"][0]=[0]*82;b["dirty"]=[False]
zero=post(b)
assert zero["data"]["predictions"][0]["missing_rate"]==0
assert zero["meta"]["request_sha256"]!=missing["meta"]["request_sha256"]
assert abs(zero["data"]["predictions"][0]["charge_load_kw"]-
           missing["data"]["predictions"][0]["charge_load_kw"])>1e-5
evidence["checks"].append("observed_zero_differs_from_missing")
with patch.object(dws_inference,"paths",side_effect=FileNotFoundError("test artifact unavailable")):
    outage=post(sample,503)
    assert outage["data"] is None and outage["meta"]["data_unavailable"] and not outage["meta"]["placeholder"]
    assert c.get("/health").status_code==503
recovered=post(sample)
assert recovered["data"]==base["data"]
evidence["checks"].append("artifact_unavailable_503_and_recovery")
# Digest protection is tested in a separate temporary directory, preserving the real release.
import tempfile
import dws_release
from pathlib import Path
with tempfile.TemporaryDirectory() as temp:
    root=Path(temp)
    for name in ["stage_manifest.json","metrics.json"]:
        (root/name).write_bytes((ROOT/name).read_bytes())
    (root/"metrics.json").write_text("{}",encoding="utf-8")
    with patch.object(dws_release,"ROOT",root):
        assert c.get("/api/v1/forecast/release").status_code==503
assert c.get("/api/v1/forecast/release").status_code==200
evidence["checks"].append("corrupt_release_rejected_and_restored")
r=c.post("/api/v1/forecast/predict?queue=.95",json=sample)
assert r.status_code==200 and r.json()["meta"]["threshold_trial"]
evidence["checks"].append("queue_trial_is_explicit")
(OUT/"dws-request-example.json").write_text(json.dumps(sample,ensure_ascii=False,indent=2),encoding="utf-8")
(OUT/"dws-response-example.json").write_text(json.dumps(base,ensure_ascii=False,indent=2),encoding="utf-8")
(OUT/"dws-worker-openapi.json").write_text(json.dumps(dws_api.app.openapi(),ensure_ascii=False,indent=2),encoding="utf-8")
evidence["frozen_sources_match"]=all(sha(HERE/name)==h for name,h in read(ROOT/"metrics.json")["sources"].items())
assert evidence["frozen_sources_match"]
evidence["passed"]=True
(OUT/"dws-inference-verified.json").write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding="utf-8")
print("PASSED",evidence["checks"],flush=True)
