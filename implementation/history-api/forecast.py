"""P4 read-only API for the accepted DWS v5 replay. No fitting or label-dependent forecasts."""
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import io
import json
import logging
import math
import forecast_policy as policy
from pathlib import Path
from uuid import uuid4
import sys
from typing import Literal
import httpx
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'preparation/model'))
import dws_release
from dws_schema import PredictRequest

from fastapi import APIRouter, HTTPException, Query, Response
import numpy as np
import orjson

from database import reader

router = APIRouter(prefix="/api/v1/forecast")
DAY = "2026-09-07"
DT = "20260907"
MODEL = "cpw-swin-v5"
ROOT = Path(__file__).resolve().parents[2] / "preparation/model/runs/p4-dws-v5/validated"
MANIFEST_SHA = "63dc369943ed2ba5e04f98a44f6cefbd212656c2242d3271fe9fc9c0e8263cad"
WEIGHT_SHA = "9a4d05f17139429e7f86bf4934c2e89dcebaaed76d779c61a4094af28028501d"
INTERVAL = "验证残差 P05–P95 · 曲线按有效网格合计，指标按网格计算"


def require(condition, message="预测数据校验未通过"):
    if not condition:
        raise HTTPException(503, message)


def date_check(dt, date):
    for raw in (dt, date):
        if raw is not None and raw not in (DAY, DT):
            raise HTTPException(404, "该日期没有已验收的预测")


def release_metadata():
    try:
        return dws_release.metadata()
    except (OSError,ValueError,KeyError) as exc:
        raise HTTPException(503,"正式 DWS 发布不可用") from exc


def output(data, report, count, tables, *, archive=False):
    meta = dict(source="mysql", source_mode="historical_replay", status="ok",
                model="Swin-MoE v5", row_count=count,
                generated_at=report["evaluated_at"],
                served_at=datetime.now(timezone.utc).isoformat(), trace_id=uuid4().hex,
                provenance=[dict(table="cpw_app."+name, partition=DT) for name in tables],
                interval_method=INTERVAL, **release_metadata())
    if archive:
        meta["provenance"].append(dict(file="validated/warnings.npz",
                                      sha256=report["arrays"]["warnings.npz"]))
    return Response(orjson.dumps(dict(data=data, meta=meta)), media_type="application/json",
                    headers={"Cache-Control":"no-store"})


def verified_bytes(name, digest):
    blob=(ROOT / name).read_bytes()
    require(hashlib.sha256(blob).hexdigest() == digest, "预测文件校验失败")
    return blob


@lru_cache(maxsize=1)
def accepted(signature):
    manifest=json.loads(verified_bytes("stage_manifest.json", MANIFEST_SHA))
    report=json.loads(verified_bytes("metrics.json", manifest["files"]["metrics.json"]))
    require(report["model_version"]==MODEL and report["date"]==DAY and not report["placeholder"]
            and report["training"]["weight_sha"]==WEIGHT_SHA and report["horizon"]==1)
    return report


def signature(*names):
    try:
        return tuple(((p:=ROOT/name).stat().st_mtime_ns,p.stat().st_size) for name in names)
    except OSError as exc:
        raise HTTPException(503,"预测存档不可用") from exc


def release(q):
    report=accepted(signature("stage_manifest.json","metrics.json"))
    records=q("""SELECT model_version,n_scored,wape,mae,rmse,baseline_wape,report,updated_at
               FROM ads_forecast_metrics WHERE data_date=%s AND horizon=1 AND model_version=%s""",DAY,MODEL)
    require(len(records)==1, "预测指标不可用")
    m=records[0]
    require(m["updated_at"]==report["evaluated_at"] and m["n_scored"]==report["scored"]
            and all(math.isclose(m[f],report["model"][f.upper()]) for f in ("wape","mae","rmse"))
            and math.isclose(m["baseline_wape"],report["grid_slot_mean"]["WAPE"])
            and m["report"]==json.dumps(report,allow_nan=False), "预测批次不一致")
    return report


def scores(s):
    return dict(wape=s["WAPE"],mae_kw=s["MAE"],rmse_kw=s["RMSE"],city_wape=s["city_WAPE"],n=s["n"])


def summary(report):
    return dict(date=DAY,model_version=MODEL,placeholder=False,horizon=1,
                metrics=scores(report["model"]),baseline=scores(report["grid_slot_mean"]),
                baseline_name="grid_slot_mean",coverage=report["coverage"],
                city_coverage=report["city_coverage"],relative_gain=report["relative_gain"])


@router.get("/metrics")
def metrics(dt: str | None=None,date: str | None=None, model:Literal["v5","full82"]="v5"):
    date_check(dt,date)
    if model == "full82":
        import full82
        return full82.series("metrics")
    with reader() as q:
        report=release(q)
    return output({**summary(report),**scores(report["model"])},report,1,["ads_forecast_metrics"])


@router.get("/series")
def series(dt: str | None=None,date: str | None=None,scope: str="city",horizon:int=Query(1,ge=1,le=1), model:Literal["v5","full82"]="v5"):
    date_check(dt,date)
    if scope!="city":
        raise HTTPException(422,"单网格请使用 forecast/grids/{grid_id}")
    if model == "full82":
        import full82
        return full82.series("series")
    with reader() as q:
        report=release(q)
        pts=q("""SELECT slot,pred_sum AS pred_kw,actual_sum AS actual_kw,lower_kw,upper_kw,n_scored,n_predicted
              FROM ads_forecast_series WHERE data_date=%s AND horizon=1 AND model_version=%s AND updated_at=%s
              ORDER BY slot""",DAY,MODEL,report["evaluated_at"])
    require([r["slot"] for r in pts]==list(range(1,97)) and sum(r["n_scored"] for r in pts)==report["scored"])
    for r in pts:
        require(0<=r["lower_kw"]<=r["pred_kw"]<=r["upper_kw"] and 0<r["n_scored"]<=r["n_predicted"]==5000)
        r["fault"]=69<=r["slot"]<=80
    return output(dict(**summary(report),points=pts),report,len(pts),["ads_forecast_series","ads_forecast_metrics"])


@router.get("/grids/{grid_id}")
def grid_forecast(grid_id: str,dt: str | None=None,date: str | None=None,horizon:int=Query(1,ge=1,le=1), model:Literal["v5","full82"]="v5"):
    date_check(dt,date)
    if model == "full82":
        import full82
        return full82.series("grid", grid_id)
    with reader() as q:
        report=release(q)
        pts=q("""SELECT slot,p96,time_idx,charge_load_kw AS pred_kw,actual_kw,lower_kw,upper_kw,
               pred_charging_vehicle AS pred_veh,missing_rate,dirty,scored
               FROM ads_forecast WHERE grid_id=%s AND data_date=%s AND horizon=1 AND placeholder=0
               AND model_version=%s AND updated_at=%s ORDER BY slot""",grid_id,DAY,MODEL,report["evaluated_at"])
    if not pts:
        raise HTTPException(404,"该网格没有预测")
    require([r["slot"] for r in pts]==list(range(1,97)))
    return output(dict(grid_id=grid_id,points=pts,date=DAY,horizon=1),report,len(pts),["ads_forecast","ads_forecast_metrics"])


def forecast_map(dt,slot,metric,mode, model:Literal["v5","full82"]="v5"):
    date_check(dt,None)
    if not slot or metric not in ("charge_load","pred_kw"):
        raise HTTPException(422,"预测地图需要 1–96 的时段及负荷指标")
    if model == "full82":
        import full82
        return full82.heatmap(slot, metric, mode)
    with reader() as q:
        report=release(q)
        geo=geography()
        if _frames is not None and _frames[0]==report["evaluated_at"]:
            points=[dict(g,value=float(v)) for g,v in zip(geo.values(),_frames[1][slot-1],strict=True)]
        else:
            frame=q("""SELECT grid_id,charge_load_kw AS value FROM ads_forecast
                    WHERE data_date=%s AND slot=%s AND horizon=1 AND placeholder=0 AND model_version=%s
                    AND updated_at=%s ORDER BY grid_id""",DAY,slot,MODEL,report["evaluated_at"])
            points=[dict(geo[r["grid_id"]],value=r["value"]) for r in frame if r["grid_id"] in geo]
    require(len(points)==5000 and len({p["id"] for p in points})==5000,"预测地图缺少网格")
    areas={}
    for p in points:
        require(p["value"]>=0 and math.isfinite(p["value"]))
        p["missing"]=False
        a=areas.setdefault(p["xzq_name"],dict(id=p["xzq_name"],value=0.,grid_count=0,missing=False))
        a["value"]+=p["value"]
        a["grid_count"]+=1
    if mode=="district":
        require(len(areas)==16)
        points=list(areas.values())
    return output(dict(points=points,source="forecast",metric=metric,slot=slot,mode=mode,horizon=1),
                  report,len(points),["ads_forecast","ads_grid_15min","ads_forecast_metrics"])


@lru_cache(maxsize=1)
def geography():
    # Stable, non-target columns only. Restrict the lookup to the verified 5,000 IDs.
    with reader() as q:
        rows=q("""SELECT grid_id AS id,xzq_name,jd_name,lon,lat,capacity_kw,pile_cnt
                FROM ads_grid_15min WHERE dt=%s AND slot=1 ORDER BY grid_id""",DT)
    index={v["id"]:v for v in rows}
    require(len(index)==5000,"网格维度不完整")
    return index


@dataclass(frozen=True)
class Archive:
    grids: list
    cap: np.ndarray
    piles: np.ndarray
    loads: np.ndarray
    cars: np.ndarray


@lru_cache(maxsize=1)
def archive(signature_key, forecast_sha, warnings_sha):
    with np.load(io.BytesIO(verified_bytes("forecast.npz",forecast_sha)),allow_pickle=False) as f:
        ids=f["grid_id"].tolist()
        cap=f["capacity"].astype(float)
        piles=f["piles"]
        h1=f["pred"]
        vehicles=f["charging_vehicle"]
    geo=geography()
    require(ids==list(geo) and len(ids)==5000)
    grids=[geo[x] for x in ids]
    require(np.array_equal(cap,[r["capacity_kw"] for r in grids]) and
            np.array_equal(piles,[r["pile_cnt"] for r in grids]),"容量或桩数不一致")
    with np.load(io.BytesIO(verified_bytes("warnings.npz",warnings_sha)),allow_pickle=False) as f:
        loads=f["load"]
        cars=f["cars"]
    for a,first in ((loads,h1),(cars,vehicles)):
        require(a.shape==(4,96,5000) and np.array_equal(a[0],first))
        for j in range(4):
            require(np.isnan(a[j,:j]).all() and np.isfinite(a[j,j:]).all() and a[j,j:].min()>=0)
        a.setflags(write=False)
    return Archive(grids,cap,piles,loads,cars)


def archive_for(report):
    hashes=report["arrays"]
    return archive(signature("forecast.npz","warnings.npz"),hashes["forecast.npz"],hashes["warnings.npz"])


def evaluate(a,slot,horizon,overload,queue):
    items=[]
    windows=[]
    for lead in range(1,horizon+1):
        target=slot+lead
        if target>96:
            windows.append(dict(slot=target,horizon=lead,level="missing",count=0,risk_level=None,status="missing"))
            continue
        kw=a.loads[lead-1,target-1]
        cars=a.cars[lead-1,target-1]
        over=kw>overload*a.cap
        waiting=cars>queue*a.piles
        selected=np.flatnonzero(over|waiting)
        windows.append(dict(slot=target,horizon=lead,level="overload" if over.any() else
                            "queue" if waiting.any() else "normal",count=len(selected),
                            overload=int(over.sum()),queue=int(waiting.sum()),both=int((over&waiting).sum()),
                            risk_level="critical" if over.any() else "warning" if waiting.any() else "normal",status="ok"))
        for i in selected:
            g=a.grids[i]
            items.append(dict(grid_id=g["id"],jd_name=g["jd_name"],xzq_name=g["xzq_name"],
                         input_time_idx=575+slot,target_time_idx=575+target,
                         slot=target,horizon=lead,pred_kw=float(kw[i]),pred_veh=float(cars[i]),
                         capacity_kw=g["capacity_kw"],pile_cnt=g["pile_cnt"],
                         overload=bool(over[i]),queue=bool(waiting[i]),
                         level="overload" if over[i] else "queue",
                         risk_level="critical" if over[i] else "warning",status="ok"))
    return items,windows


@router.get("/alerts")
def alerts(dt: str | None=None,date: str | None=None,slot:int=Query(0,ge=0,le=96),
           horizon:int=Query(4,ge=1,le=4),overload:float=Query(.9,ge=0,le=2),
           queue:float|None=Query(None,gt=0,le=1),mode:Literal["official","trial"]="official", model:Literal["v5","full82"]="v5"):
    date_check(dt,date)
    queue,cfg=policy.resolve(mode,queue)
    if mode=="official" and overload!=.9:
        raise HTTPException(422,"正式过载阈值固定为 90%")
    if model == "full82":
        import full82
        return full82.alerts(slot, horizon, overload, queue, mode, cfg)
    with reader() as q:
        report=release(q)
    a=archive_for(report)
    items,windows=evaluate(a,slot,horizon,overload,queue)
    # Alternate thresholds are what-if calculations and never modify the accepted P0/P1 rules.
    trial=mode=="trial"
    if trial:
        logging.getLogger("uvicorn.error").info("P4 trial slot=%d overload=%s queue=%s count=%d",
                                               slot,overload,queue,len(items))
    if not trial and cfg["revision"]:
        policy.annotate(items,release_metadata()["release_id"],DAY,slot,cfg["revision"])
    return output(dict(date=DAY,slot=slot,horizon=horizon,items=items,windows=windows,
                       thresholds=dict(overload=overload,queue=queue,trial=trial,mode=mode,
                           official_overload=.9,**cfg),
                       total=len(items),placeholder=False),report,len(items),
                  ["ads_forecast_metrics","ads_grid_15min"],archive=True)

# Pin the immutable H1 release in memory only after reading and comparing every MySQL key.
# If the job is still warming up, individual frame requests read directly from MySQL.
_frames = None


def warm_maps():
    global _frames
    try:
        geo = geography()
        ids = list(geo)
        with reader() as q:
            report = release(q)
            a = archive_for(report)
            verified = np.empty((96,len(ids)), dtype="d")
            for i in range(0,len(ids),250):
                block = ids[i:i+250]
                rows = q("""SELECT grid_id,slot,charge_load_kw AS kw FROM ads_forecast FORCE INDEX (PRIMARY)
                          WHERE grid_id BETWEEN %s AND %s AND data_date=%s AND horizon=1 AND placeholder=0
                          AND model_version=%s AND updated_at=%s ORDER BY grid_id,slot""",
                         block[0],block[-1],DAY,MODEL,report["evaluated_at"])
                require(len(rows)==96*len(block) and all(r["grid_id"]==block[j//96] and r["slot"]==j%96+1
                            for j,r in enumerate(rows)))
                verified[:,i:i+len(block)] = np.asarray([r["kw"] for r in rows]).reshape(-1,96).T
            require(np.array_equal(verified,a.loads[0]))
            verified.setflags(write=False)
            _frames=(report["evaluated_at"],verified)
            logging.getLogger("uvicorn.error").info("P4 verified 96 x 5000 MySQL forecasts against H1 archive")
    except Exception as exc:
        logging.getLogger("uvicorn.error").warning("P4 map cache unavailable (%s), using on-demand queries",
                                                  type(exc).__name__)



@router.get("/release")
def release_contract(model:Literal["v5","full82"]="v5"):
    if model == "full82":
        import full82
        return full82.release()
    with reader() as q:
        report=release(q)
    try:
        spec=dws_release.contract()
    except (OSError,ValueError,KeyError) as exc:
        raise HTTPException(503,"正式 DWS 契约不可用") from exc
    return output(spec,report,1,["ads_forecast_metrics"])


@router.post("/predict")
def predict_request(body: PredictRequest,queue:float=Query(.8,gt=0,le=1)):
    # GPU inference stays in the isolated model process. GET replay never depends on it.
    try:
        with httpx.Client(base_url="http://127.0.0.1:8014",trust_env=False,timeout=90) as c:
            res=c.post("/api/v1/forecast/predict",params=dict(queue=queue),json=body.model_dump(mode="json"))
        if res.status_code==200:
            meta=res.json()["meta"]
            require(meta["release_id"]==dws_release.RELEASE and
                    meta["source_mode"]=="historical_context_inference" and not meta["placeholder"],
                    "推理发布版本不匹配")
        return Response(res.content,status_code=res.status_code,media_type="application/json",
                        headers={"Cache-Control":"no-store"})
    except (httpx.HTTPError,KeyError,ValueError):
        return Response(orjson.dumps(dict(data=None,meta=dict(status="unavailable",
            data_unavailable=True,placeholder=False,release_id=dws_release.RELEASE,
            trace_id=uuid4().hex,message="正式 DWS 推理服务不可用"))),
            status_code=503,media_type="application/json",headers={"Cache-Control":"no-store"})
