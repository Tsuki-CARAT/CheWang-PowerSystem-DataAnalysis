"""Re-read all forecasts and verify both public routes against the actual frozen arrays."""
from pathlib import Path
from datetime import datetime, timezone
import json
import httpx
import numpy as np
import outlook as o
import forecast as fc

E=Path(__file__).resolve().parent/"evidence"
M=fc.dws_release.HERE
PATH="/api/v1/forecast/grids/{grid}/outlook"


def dump(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")


def audit():
    m=json.loads(o.checked(o.ROOT/"manifest.json",o.PIN))
    assert fc.dws_release.sha(M/"rollout_full82.py")==m["generator_sha256"]
    assert fc.dws_release.sha(M/"runs/swin-full82-v1/best.pt")==m["weight_sha256"]
    assert fc.dws_release.sha(M/"runs/swin-v5/best.pt")==fc.dws_release.WEIGHT_SHA
    _,a,_=o.source("full82")
    _,v,_=o.source("v5")
    assert np.array_equal(a["capacity"],v["capacity"]) and np.array_equal(a["piles"],v["piles"])
    hf=M/"runs/swin-full82-v1/evaluation/public_82.npz"
    assert fc.dws_release.sha(hf)==m["h1_sha256"]
    with np.load(hf,allow_pickle=False) as f:
        raw=f["forecast"]
        assert np.array_equal(raw[...,0],a["load"][0],equal_nan=True)
        cars=raw[...,55::5]
        assert np.array_equal(np.isfinite(cars).sum(-1),a["reported_types"][0])
        assert np.allclose(np.where(np.isfinite(cars).any(-1),np.nansum(cars,-1),np.nan),a["cars"][0],equal_nan=True)
        assert np.array_equal(f["lower_kw"],a["lower"],equal_nan=True)
        assert np.array_equal(f["upper_kw"],a["upper"],equal_nan=True)
    with np.load(fc.ROOT/"forecast.npz",allow_pickle=False) as f:
        truth=dict(load=f["actual"],vehicles=f["actual_cars"])
    for j,row in enumerate(m["leads"]):
        assert row["in_day"]==(96-j)*5000
        assert np.array_equal(a["reported_types"][j,j:],a["reported_types"][0,:96-j])
        assert np.array_equal(np.isnan(a["load"][j,j:]),np.isnan(a["load"][0,:96-j]))
        over=a["load"][j,j:]>.9*a["capacity"]
        wait=a["cars"][j,j:]>.8*a["piles"]
        assert int((over|wait).sum())==row["alerts"]
        assert int((over&wait).sum())==row["both"]
        for field,kind,thr in [("load","load",.9*a["capacity"]),("cars","vehicles",.8*a["piles"])]:
            obs=truth[kind][j:]
            mask=np.isfinite(obs)&np.isfinite(a[field][j,j:])
            for src,key in [(a,"event"),(v,"v5_common_event")]:
                pred=src[field][j,j:]
                e=row[kind][key]
                hits=int(np.count_nonzero(mask&(obs>thr)&(pred>thr)))
                pos=int(np.count_nonzero(mask&(obs>thr)))
                guessed=int(np.count_nonzero(mask&(pred>thr)))
                assert (e["hits"],e["observed_paired"],e["predicted_paired"])==(hits,pos,guessed)
                assert abs(e["recall"]-hits/pos)<1e-12 and abs(e["precision"]-hits/guessed)<1e-12
                wape=np.abs(obs[mask].astype("d")-pred[mask]).sum()/obs[mask].astype("d").sum()
                assert abs(wape-row[kind]["candidate" if src is a else "v5_common"]["WAPE"])<1e-10
    print("archive OK")
    return m


def main():
    m=audit()
    examples={}
    calls=0
    with httpx.Client(trust_env=False,timeout=20) as c:
        api="http://127.0.0.1:8320"
        ui="http://127.0.0.1:8197"
        spec=c.get(api+"/openapi.json").raise_for_status().json()
        assert PATH.format(grid="{grid_id}") in spec["paths"]
        assert c.get("http://127.0.0.1:8014/health").raise_for_status().json()["release_id"]==fc.dws_release.RELEASE
        for model in ("v5","full82"):
            ids,a,meta=o.source(model)
            for slot in (0,17,72,93,95,96):
                for grid in ("100_119","100_127","100_134","100_132","103_132"):
                    url=PATH.format(grid=grid)
                    params=dict(slot=slot,dt=fc.DAY,model=model)
                    docs=[c.get(base+url,params=params).raise_for_status().json() for base in (api,ui)]
                    calls+=2
                    d=docs[0]["data"]
                    assert docs[1]["data"]==d and all(r["meta"]["release_id"]==meta["release_id"] for r in docs)
                    assert d["input_time_idx"]==575+slot and len(d["points"])==4
                    for j,point in enumerate(d["points"]):
                        k=slot+j
                        if k>=96:
                            assert point["slot"] is None and point["level"]=="missing" and point["pred_kw"] is None
                            continue
                        assert point["slot"]==k+1 and point["target_time_idx"]==576+k
                        for key,col in [("pred_kw","load"),("pred_veh","cars")]:
                            val=a[col][j,k,ids[grid]]
                            assert point[key]==(float(val) if np.isfinite(val) else None)
                        if j:assert point["lower_kw"] is None and point["upper_kw"] is None
                    if slot==72 or (slot==95 and grid=="100_119"):
                        examples[f"{model}-{grid}-{slot}"]=docs[0]
        assert c.get(api+PATH.format(grid="100_119"),params={"slot":72}).json()["data"]==examples["v5-100_119-72"]["data"]
        hits=c.get(api+"/api/v1/forecast/alerts?slot=72").raise_for_status().json()["data"]["items"]
        g=next(r["grid_id"] for r in hits if r["queue"] and r["pred_veh"]<=.95*r["pile_cnt"])
        for threshold in [.8,.95,.8]:
            d=c.get(api+PATH.format(grid=g),params=dict(slot=72,queue=threshold,mode="trial" if threshold!=.8 else "official")).raise_for_status().json()["data"]
            expected=[p for p in hits if p["grid_id"]==g]
            if threshold==.8:
                assert [p["slot"] for p in d["points"] if p["queue"] or p["overload"]]==[p["slot"] for p in expected]
                old=sum(p["queue"] for p in d["points"])
            else:
                new=sum(p["queue"] for p in d["points"])
                assert new<old
        print("thresholds",g,old,new,old)
    dump(E/"outlook-examples-17.8.json",examples)
    dump(E/"outlook-openapi-17.8.json",spec)
    dump(M/"forecast_gateway_openapi.json",spec)
    result=dict(passed=True,checked_at=datetime.now(timezone.utc).isoformat(),live_requests_compared=calls,
          official_release=fc.dws_release.RELEASE,experimental_release=m["release_id"],archive_manifest_sha256=o.PIN,
          in_day_keys=sum(r["in_day"] for r in m["leads"]),unique_alerts=sum(r["alerts"] for r in m["leads"]),
          queue_trial=dict(grid=g,slot=72,queue_80_95_80=[old,new,old]),metrics=m["leads"])
    dump(E/"outlook-verified-17.8.json",result)
    print("verified",calls,result["in_day_keys"],result["unique_alerts"])
    for r in m["leads"]:
        print(r["lead"],r["load"]["candidate"],r["vehicles"]["candidate"],r["vehicles"]["v5_common"],
              r["vehicles"]["event"]["precision"],r["vehicles"]["v5_common_event"]["precision"])

if __name__=="__main__":main()
