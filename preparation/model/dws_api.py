"""Official DWS inference worker. Run one GPU worker, loopback only."""
from __future__ import annotations
import datetime as dt
import hashlib
import json
import logging
from uuid import uuid4
from typing import Literal
import numpy as np
import httpx
from fastapi import FastAPI, HTTPException, Query, Request as WebRequest, Response
from fastapi.responses import JSONResponse
from dws_release import (MODEL, RELEASE, DATA, SCHEMA, metadata, contract, report, read)
import dws_inference as engine

app = FastAPI(title="CPW official DWS inference", version="17.6")
START = dt.date(2026,9,1)


def failure():
    return JSONResponse(status_code=503, content=dict(data=None, meta=dict(
        status="unavailable", data_unavailable=True, placeholder=False, release_id=RELEASE,
        model_version=MODEL, trace_id=uuid4().hex, message="正式 DWS 模型或依赖不可用，请重试")))


@app.exception_handler(OSError)
@app.exception_handler(ValueError)
@app.exception_handler(KeyError)
@app.exception_handler(RuntimeError)
async def failed(request, exc):
    logging.getLogger("uvicorn.error").error("DWS unavailable %s %s", request.url.path, type(exc).__name__)
    return failure()


from dws_schema import PredictRequest

@app.get("/health")
def health():
    with engine.LOCK:
        svc=engine.model()
    return dict(status="ok", device=svc.device, inference_ready=True, **metadata())


@app.get("/api/v1/forecast/release")
def release_contract():
    return dict(data=contract(), meta=dict(status="ok",**metadata()))


@app.post("/api/v1/forecast/predict")
@app.post("/api/forecast/predict", deprecated=True)
def predict(body: PredictRequest, queue: float=Query(.8,gt=0,le=1)):
    t=(body.data_date-START).days*96+body.slot-1
    if not 575<=t<=670:
        raise HTTPException(404,"仅支持已验收历史上下文的输入 time_idx 575–670，不支持当前生产日期")
    info=read(DATA/"panel/panel.json")
    if not set(body.grid_ids).issubset(info["ids"]):
        raise HTTPException(422,"无桩或未知网格不在模型覆盖范围")
    dirty=body.dirty if body.dirty is not None else [False]*len(body.grid_ids)
    rows, indices, info, missing=engine.rollout(t,body.grid_ids,body.features,dirty)
    r=report()
    lo,hi=r["error_band"]["grid"]
    predictions=[]
    for n,i in enumerate(indices):
        alerts=[]
        for lead,kw,cars in rows:
            target=t+lead
            over=bool(kw[n]>.9*info["capacity"][i])
            waiting=bool(cars[n]>queue*info["pile_count"][i])
            alerts.append(dict(horizon=lead,target_time_idx=target,
                target_date=(START+dt.timedelta(days=target//96)).isoformat(),slot=target%96+1,
                charge_load_kw=float(kw[n]),pred_charging_vehicle=float(cars[n]),
                overload=over,queue=waiting,level="overload" if over else "queue" if waiting else "normal",
                risk_level="critical" if over else "warning" if waiting else "normal"))
        value=alerts[0]["charge_load_kw"]
        predictions.append(dict(grid_id=body.grid_ids[n],charge_load_kw=value,
            lower_kw=max(0,value+lo),upper_kw=max(0,value+hi),interval_horizon=1,
            risk_level=alerts[0]["risk_level"],missing_rate=float(missing[n]),dirty=dirty[n],alerts=alerts))
    payload=body.model_dump(mode="json")
    digest=hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
    meta=dict(**metadata(),status="ok",source="cpw_dws.dws_model_82 + request",
        source_mode="historical_context_inference",scenario=True,trace_id=uuid4().hex,
        request_sha256=digest,queue_threshold=queue,overload_threshold=.9,threshold_trial=queue!=.8,
        context_grid_count=5000,updated_grid_count=len(indices),interval_horizon=1,
        interval_method=r["error_band"]["method"],context_policy=contract()["context_policy"],
        inference_profile=("deterministic-single-origin-cpu-fp32-v1" if engine.DEVICE == "cpu"
                           else "deterministic-single-origin-bf16-v1"),
        reference_profile="frozen-batched-bf16-v1",
        bitwise_archive_parity=False,
        generated_at=dt.datetime.now(dt.timezone.utc).isoformat(),
        method="H1 observed lag; H2-H4 recursive predicted kW with Sep4 covariates")
    return dict(data=dict(data_date=body.data_date,slot=body.slot,input_time_idx=t,horizon=1,
         first_target_time_idx=t+1,steps_available=len(rows),predictions=predictions),meta=meta)


def forward(path,params):
    try:
        with httpx.Client(base_url="http://127.0.0.1:8320",trust_env=False,timeout=15) as c:
            res=c.get("/api/v1/forecast/"+path,params=params)
        if res.status_code==200 and res.json()["meta"]["release_id"]!=RELEASE:
            return failure()
        return Response(res.content,status_code=res.status_code,media_type="application/json",
                        headers={"Cache-Control":"no-store"})
    except (httpx.HTTPError,KeyError,ValueError):
        return failure()


@app.get("/api/v1/forecast/metrics")
@app.get("/api/v1/forecast/series")
@app.get("/api/v1/forecast/alerts")
@app.get("/api/v1/forecast/grids/{grid_id}")
def read_formal(request: WebRequest):
    tail=request.url.path.split("/forecast/",1)[1]
    return forward(tail,request.query_params)


@app.get("/api/forecast/city",deprecated=True)
def legacy_city(date: str):
    return forward("series",dict(date=date))


@app.get("/api/forecast/series",deprecated=True)
def legacy_series(date: str,grid_id: str,model_version: Literal[MODEL]=MODEL,
                  start_slot: int=Query(1,ge=1,le=96),end_slot: int=Query(96,ge=1,le=96),
                  horizon: int=Query(1,ge=1,le=1)):
    if start_slot!=1 or end_slot!=96:
        raise HTTPException(422,"旧路径已迁移为正式 DWS 全日曲线，请在客户端裁剪")
    return forward("grids/"+grid_id,dict(date=date,horizon=horizon))


@app.get("/api/forecast/alerts",deprecated=True)
def legacy_alerts(date: str,slot: int=Query(ge=1,le=96),queue: float=Query(.8,gt=0,le=1),
                  limit: int=Query(200,ge=1,le=5000)):
    # Preserve old first-target slot meaning. The response now uses the formal envelope.
    response=forward("alerts",dict(date=date,slot=slot-1,queue=queue,horizon=4,mode="trial" if queue!=.8 else "official"))
    if response.status_code==200:
        body=json.loads(response.body)
        body["meta"]["legacy_first_target_slot"]=slot
        body["meta"]["legacy_limit_ignored"]=True
        return body
    return response
