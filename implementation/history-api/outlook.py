"""Read-only same-origin trajectories for Agent and P4. No training or live inference."""
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Literal
from uuid import uuid4
import hashlib
import io
import json
import logging
import zipfile

import numpy as np
from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel
import pymysql
import forecast as fc
from database import reader

router=APIRouter(prefix="/api/v1/forecast",tags=["预测与预警"])
ROOT=fc.dws_release.HERE/"runs/swin-full82-v1/rollout-17.8"
PIN="0a22b07433bf1d61660bdaa91d3adb9668215396d0591431ca3b7b215d3d6575"
TZ=timezone(timedelta(hours=8))
DAY=datetime(2026,9,7,tzinfo=TZ)


class Point(BaseModel):
    horizon: int
    minutes: int
    slot: int | None
    target_time_idx: int | None
    target_at: str | None
    pred_kw: float | None
    pred_veh: float | None
    reported_types: int | None
    lower_kw: float | None
    upper_kw: float | None
    overload: bool | None
    queue: bool | None
    level: Literal["overload","queue","normal","missing"]
    risk_level: Literal["normal","warning","critical"] | None
    status: Literal["ok","partial","missing"]
    missing_reason: str | None


class Trajectory(BaseModel):
    grid_id: str
    date: str
    slot: int
    input_at: str
    issued_at: str
    input_time_idx: int
    capacity_kw: float
    pile_cnt: int
    thresholds: dict
    points: list[Point]


class Result(BaseModel):
    data: Trajectory
    meta: dict


def checked(path,digest):
    raw=path.read_bytes()
    fc.require(hashlib.sha256(raw).hexdigest()==digest,"四步存档校验失败")
    return raw


@lru_cache(maxsize=1)
def experimental(signature):
    m=json.loads(checked(ROOT/"manifest.json",PIN))
    fc.require(m["model_version"]=="cpw-swin-full82-v1" and m["date"]==fc.DAY
               and m["dataset_sha256"]==fc.dws_release.DATASET_SHA and m["scenario"] is True)
    with np.load(io.BytesIO(checked(ROOT/"four_steps.npz",m["archive_sha256"])),allow_pickle=False) as z:
        ids=z["grid_id"].tolist()
        a={k:z[k] for k in ("load","cars","capacity","piles","lower","upper","reported_types")}
    fc.require(len(ids)==len(set(ids))==5000)
    for name in ("load","cars","reported_types"):
        fc.require(a[name].shape==(4,96,5000))
    for name in ("load","cars"):
        fc.require(not np.isinf(a[name]).any() and np.nanmin(a[name])>=0)
        for j in range(4):
            fc.require(np.isnan(a[name][j,:j]).all())
    fc.require(np.array_equal(a["reported_types"]>0,np.isfinite(a["cars"])) and a["reported_types"].max()<=6)
    for name in ("lower","upper"):
        fc.require(a[name].shape==(96,5000) and np.array_equal(np.isfinite(a[name]),np.isfinite(a["load"][0])))
    good=np.isfinite(a["load"][0])
    fc.require((a["lower"][good]>=0).all() and (a["lower"][good]<=a["load"][0][good]).all()
               and (a["upper"][good]>=a["load"][0][good]).all())
    for name in ("capacity","piles"):
        fc.require(a[name].shape==(5000,) and (a[name]>0).all() and np.isfinite(a[name]).all())
    for v in a.values():v.setflags(write=False)
    return {g:i for i,g in enumerate(ids)},a,m


@lru_cache(maxsize=1)
def official_extra(signature,digest):
    with np.load(io.BytesIO(fc.verified_bytes("forecast.npz",digest)),allow_pickle=False) as z:
        return {g:i for i,g in enumerate(z["grid_id"].tolist())},z["lower"],z["upper"]


def source(model):
    if model=="full82":
        ids,a,m=experimental(fc.dws_release.signature([ROOT/"manifest.json",ROOT/"four_steps.npz"]))
        meta={k:m[k] for k in ("model_version","release_id","dataset_id","dataset_sha256","input_schema",
                                "weight_sha256","generated_at","trained_at","method")}
        meta.update(source_mode="experimental_replay",scenario=True,release_manifest_sha256=PIN,
            provenance=[dict(file="rollout-17.8/four_steps.npz",sha256=m["archive_sha256"]),
                        dict(table=m["source"],partition=fc.DT)],
            vehicle_method="sum of available predicted charging counts across six types; all absent means unavailable")
        return ids,a,meta
    with reader() as q:
        r=fc.release(q)
    archive=fc.archive_for(r)
    ids,lo,hi=official_extra(fc.signature("forecast.npz"),r["arrays"]["forecast.npz"])
    a=dict(load=archive.loads,cars=archive.cars,capacity=archive.cap,piles=archive.piles,lower=lo,upper=hi)
    meta=dict(**fc.release_metadata(),source_mode="historical_replay",scenario=False,
              generated_at=r["evaluated_at"],method="v5 H1 plus recursive load and Sep 4 covariates",
              vehicle_method="v5 charging vehicle output",
              provenance=[dict(table="cpw_app.ads_forecast_metrics",partition=fc.DT),
                          dict(table="cpw_app.ads_grid_15min",partition=fc.DT)]+[
                          dict(file="validated/"+k,sha256=h) for k,h in r["arrays"].items()])
    return ids,a,meta


def classify(kw,cars,cap,piles,queue):
    over=None if kw is None else bool(kw>.9*cap)
    waiting=None if cars is None else bool(cars>queue*piles)
    incomplete=over is None or waiting is None
    level="overload" if over else "queue" if waiting else "missing" if incomplete else "normal"
    status="missing" if over is None and waiting is None else "partial" if incomplete else "ok"
    return dict(overload=over,queue=waiting,level=level,status=status,
                risk_level={"overload":"critical","queue":"warning","normal":"normal","missing":None}[level])


def point(a,i,slot,h,queue):
    k=slot+h-1
    common=dict(horizon=h,minutes=h*15)
    if k>=96:
        return dict(**common,slot=None,target_time_idx=None,target_at=None,pred_kw=None,pred_veh=None,
                    reported_types=None,lower_kw=None,upper_kw=None,overload=None,queue=None,
                    level="missing",risk_level=None,status="missing",missing_reason="outside_replay_day")
    def value(v):return float(v) if np.isfinite(v) else None
    kw=value(a["load"][h-1,k,i])
    cars=value(a["cars"][h-1,k,i])
    reason="input_both_missing" if kw is None and cars is None else "input_load_missing" if kw is None else (
            "input_vehicle_missing" if cars is None else None)
    return dict(**common,slot=k+1,target_time_idx=576+k,target_at=(DAY+timedelta(minutes=15*k)).isoformat(),
        pred_kw=kw,pred_veh=cars,reported_types=int(a["reported_types"][h-1,k,i]) if "reported_types" in a else None,
        lower_kw=value(a["lower"][k,i]) if h==1 else None,upper_kw=value(a["upper"][k,i]) if h==1 else None,
        missing_reason=reason,**classify(kw,cars,float(a["capacity"][i]),int(a["piles"][i]),queue))


@router.get("/grids/{grid_id}/outlook",response_model=Result,summary="同一输入时段的四步负荷、车数和风险",
            responses={404:{"description":"日期或网格无覆盖"},503:{"description":"该版本不可用，无自动回退"}})
def outlook(grid_id:str,response:Response,slot:int=Query(...,ge=0,le=96,description="最后已完成的输入时段，0 为前日 23:45"),
            dt:str=fc.DAY,date:str|None=None,model:Literal["v5","full82"]="v5",
            mode:Literal["official","trial"]="official",queue:float=Query(.8,gt=0,le=1),
            overload:float=Query(.9,ge=.9,le=.9),release_id:str|None=None):
    """只读历史回放。默认正式 v5，full82 为实验。四条结果含正常与缺失，误差带仅首步有效。"""
    fc.date_check(dt,date)
    if mode=="official" and queue!=.8:
        raise HTTPException(422,"调整排队阈值须指定 mode=trial")
    try:
        ids,a,meta=source(model)
    except (OSError,ValueError,KeyError,EOFError,zipfile.BadZipFile,pymysql.MySQLError) as exc:
        raise HTTPException(503,"请求的四步存档不可用，未切换版本") from exc
    if release_id is not None and release_id!=meta["release_id"]:
        raise HTTPException(409,"请求发布版本与存档不一致")
    if grid_id not in ids:raise HTTPException(404,"该网格没有四步预测")
    i=ids[grid_id]
    cap=float(a["capacity"][i]);piles=int(a["piles"][i])
    points=[point(a,i,slot,h,queue) for h in range(1,5)]
    t=DAY+timedelta(minutes=15*slot)
    if mode=="trial":
        logging.getLogger("uvicorn.error").info("P4 outlook trial %s %s %d queue=%s",model,grid_id,slot,queue)
    response.headers["Cache-Control"]="no-store"
    meta.update(trace_id=uuid4().hex,source="forecast_archive",placeholder=False,
                status="missing" if all(p["status"]=="missing" for p in points) else
                       "partial" if any(p["status"]!="ok" for p in points) else "ok",
                row_count=4,interval_horizon=1,interval_method="validation residual P05/P95",
                served_at=datetime.now(timezone.utc).isoformat())
    return dict(data=dict(grid_id=grid_id,date=fc.DAY,slot=slot,input_at=(t-timedelta(minutes=15)).isoformat(),
        issued_at=t.isoformat(),input_time_idx=575+slot,capacity_kw=cap,pile_cnt=piles,
        thresholds=dict(overload=overload,queue=queue,mode=mode,trial=mode=="trial",operator=">",
                        overload_kw=.9*cap,queue_vehicles=queue*piles),points=points),meta=meta)
