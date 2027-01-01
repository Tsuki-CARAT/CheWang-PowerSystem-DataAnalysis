"""History routes for the Vue dashboard, backed by the local cpw_app ADS release."""
from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated, Literal
from uuid import uuid4
import logging

from fastapi import APIRouter, FastAPI, HTTPException, Query, Response
from fastapi.middleware.gzip import GZipMiddleware
from contextlib import asynccontextmanager
from threading import Thread
import forecast
import os
import outlook
import forecast_policy
import realtime
import orjson
import pymysql
from pathlib import Path

from database import reader

@asynccontextmanager
async def lifespan(app):
    forecast_policy.initialize()
    Thread(target=forecast.warm_maps, daemon=True, name="p4-map-warmup").start()
    yield


app = FastAPI(title="车桩网 · 历史、实时与预测", version="1.2", lifespan=lifespan)
if os.getenv("CPW_LOCAL_VERIFY")=="1" or forecast_policy.PROFILE=="test":
    @app.middleware("http")
    async def verify_readonly(request, call_next):
        test_edit = (forecast_policy.PROFILE == "test" and os.getenv("CPW_LOCAL_VERIFY") != "1"
                     and request.method == "PATCH" and request.url.path in
                     {"/api/v1/forecast/policy", "/api/v1/forecast/confirmations"})
        if request.method != "GET" and not test_edit:
            return Response(status_code=405)
        return await call_next(request)

app.include_router(forecast.router)
app.include_router(outlook.router)
if forecast_policy.PROFILE:
    app.include_router(forecast_policy.router)
app.include_router(realtime.router)
app.add_middleware(GZipMiddleware, minimum_size=2048, compresslevel=1)
api = APIRouter(prefix="/api/v1")


@api.get("/runtime")
def runtime_identity():
    return {"source_root": str(Path(__file__).resolve().parents[2]),
            "integration": "agent30-continuous-demo-v1", "service": "history-api"}
Day = Annotated[str, Query(pattern=r"^(2026090[1-7]|2026-09-0[1-7])$")]
Slot = Annotated[int, Query(ge=0, le=96)]
LAST = "2026-09-07"
DAILY = {k: k for k in ("energy_kwh", "avg_load_kw", "load_ratio", "pile_cnt", "capacity_kw", "veh_avg")}
DAILY["charge_load"] = "avg_load_kw"
INSTANT = {k: k for k in ("charge_load", "load_ratio", "station_load", "pv_gen", "veh", "chg_veh")}
INSTANT["chg"] = "chg_veh"
PILE = {"ac": "交流", "dc": "直流", "inf": "不限档", "v2g": "V2G"}


def encode(v):
    if isinstance(v, Decimal):
        return float(v)
    raise TypeError(type(v).__name__)


def result(data, dt, tables, n=1, *, status="ok", code=200, formula=None):
    stamp = datetime.now(timezone.utc).isoformat()
    meta = dict(source="mysql", source_mode="historical_ads", status=status,
                placeholder=False, generated_at=stamp, trace_id=uuid4().hex,
                row_count=n, freshness_seconds=None,
                provenance=[dict(table="cpw_app."+t, partition=dt, formula=formula) for t in tables])
    return Response(orjson.dumps(dict(data=data, meta=meta), default=encode), status_code=code,
                    media_type="application/json", headers={"Cache-Control": "no-store"})


def unavailable(message):
    return result({"message": message}, None, [], 0, status="unavailable", code=503)


@app.exception_handler(pymysql.MySQLError)
@app.exception_handler(OSError)
async def failure(request, err):
    logging.error("API request failed: %s %s", request.url.path, type(err).__name__)
    return unavailable("数据库连接或请求失败")


def one(rows):
    if not rows:
        raise HTTPException(404, "没有对应记录")
    return rows[0]


def expr(mapping, key):
    if key not in mapping:
        raise HTTPException(422, "当前时间粒度不支持该指标")
    return mapping[key]


@api.get("/health")
def health():
    with reader() as q:
        row = one(q("SELECT @@session.transaction_read_only AS ro, COUNT(*) AS days FROM ads_kpi"))
    if row["ro"] != 1 or row["days"] != 7:
        return unavailable("历史数据不完整或连接状态异常")
    return {"status": "ok", "source": "mysql", "read_only": True, "read_only_scope": "GET", "realtime_writes": ["p1","ack"], "days": row["days"]}


@api.get("/kpi")
@api.get("/meta/overview")
def kpi(dt: Day = LAST, slot: Slot = 0, mode: Literal["history"] = "history"):
    d = dt.replace("-", "")
    with reader() as q:
        info = one(q("""SELECT *,grid_cnt AS grid_count,piled_grid_cnt AS grid_with_pile_count,
          pile_cnt AS pile_count,normal_pile_cnt AS normal_pile_count,peak_kw AS peak_load_kw
          FROM ads_kpi WHERE dt=%s""", d))
        structure = q("""SELECT pile_group,pile_cnt AS n,capacity_kw AS kw FROM ads_pile_structure
                         WHERE dt=%s ORDER BY pile_cnt DESC,pile_group""", d)
        week = q("SELECT dt,energy_kwh AS kwh FROM ads_kpi ORDER BY dt")
        quality = q("SELECT slot,missing_power FROM ads_quality WHERE dt=%s ORDER BY slot", d)
        if len(week) != 7 or len(quality) != 96 or len(structure) != 4:
            return unavailable("概览缺少日期、时段或桩型")
        for item in week:
            item["dt"] = datetime.strptime(item["dt"], "%Y%m%d").date().isoformat()
        info.update(slot=slot, mode=mode, week=week,
                    structure=[dict(row, kind=PILE[row["pile_group"]]) for row in structure],
                    missing=sum(r["missing_power"] for r in quality if 69 <= r["slot"] <= 80))
        if slot:
            info["current"] = one(q("""SELECT charge_load_kw AS charge_load, vehicle_count AS veh,
                chg_veh, load_ratio, missing_power AS missing_count FROM ads_region_series
                WHERE dt=%s AND scope='city' AND region_key='' AND slot=%s""", d, slot))
    tables = ["ads_kpi", "ads_pile_structure", "ads_quality"] + (["ads_region_series"] if slot else [])
    return result(info, d, tables, formula="日充电量=各时段负荷之和×0.25；missing=时段69–80网侧缺测数")


@api.get("/quality")
def quality(dt: Day = LAST):
    d = dt.replace("-", "")
    with reader() as q:
        points = q("SELECT * FROM ads_quality WHERE dt=%s ORDER BY slot", d)
    if len(points) != 96:
        return unavailable("质量统计不完整")
    return result(dict(points=points), d, ["ads_quality"], len(points))


@api.get("/heatmap")
def heatmap(dt: Day = LAST, slot: Slot = 0, metric: str = "", mode: Literal["grid","district"] = "grid",
            source: Literal["history","forecast","realtime"] = "history", model: Literal["v5","full82"] = "v5"):
    d = dt.replace("-", "")
    metric = metric or ("charge_load" if slot or source=="realtime" else "energy_kwh")
    if source == "forecast":
        return forecast.forecast_map(d,slot,metric,mode,model)
    if source == "realtime":
        return realtime.realtime_map(d,slot,metric or "charge_load",mode)
    field = expr(INSTANT if slot else DAILY, metric)
    table = "ads_grid_15min" if slot else "ads_grid_heatmap"
    where = "dt=%s" + (" AND slot=%s" if slot else "")
    args = (d, slot) if slot else (d,)
    if mode == "district":
        agg = f"SUM({field})"
        if metric == "load_ratio":
            power = "charge_load" if slot else "avg_load_kw"
            agg = f"SUM({power})/NULLIF(SUM(capacity_kw),0)"
        sql = f"SELECT xzq_name AS id,{agg} AS value,COUNT(*) AS grid_count FROM {table} WHERE {where} GROUP BY xzq_name"
        expected = 16
    else:
        sql = f"""SELECT grid_id AS id,xzq_name,jd_name,lon,lat,{field} AS value
                  FROM {table} WHERE {where} ORDER BY grid_id"""
        expected = 5000 if slot else 28110
    with reader() as q:
        points = q(sql, *args)
    if len(points) != expected:
        return unavailable("地图分区不完整")
    for pt in points:
        pt["missing"] = pt["value"] is None
    return result(dict(points=points, slot=slot, mode=mode, metric=metric, source=source), d, [table],
                  len(points), formula=field if mode=="grid" else agg)


@api.get("/grids/{grid_id}")
def grid(grid_id: str, dt: Day = LAST, slot: Slot = 0):
    d = dt.replace("-", "")
    with reader() as q:
        row = one(q("SELECT * FROM ads_grid_heatmap WHERE dt=%s AND grid_id=%s", d, grid_id))
        row.update(slot=slot, missing=row["energy_kwh"] is None)
        tables = ["ads_grid_heatmap"]
        if slot:
            tables.append("ads_grid_15min")
            samples = q("SELECT * FROM ads_grid_15min WHERE dt=%s AND slot=%s AND grid_id=%s", d, slot, grid_id)
            if not samples and row["pile_cnt"]:
                return unavailable("网格时段缺失")
            row["current"] = samples[0] if samples else dict(charge_load=0, definition="无桩网格")
            row["missing"] = row["current"]["charge_load"] is None
    return result(row, d, tables)


@api.get("/timeseries")
def series(dt: Day = LAST, scope: Literal["city","district","street","grid"] = "city",
           id: str = "", metrics: str = "charge_load,veh"):
    d = dt.replace("-", "")
    if scope != "city" and not id:
        raise HTTPException(422, "需要选择查询区域或网格")
    common = """slot,p96,charge_load_kw AS charge_load,vehicle_count AS veh,chg_veh,load_ratio,
        missing_power AS missing_count,missing_15min,dirty,fault_window"""
    with reader() as q:
        if scope == "grid":
            table = "ads_grid_15min"
            points = q("""SELECT slot,p96,charge_load,veh,chg_veh,load_ratio,missing_power AS missing_count,
                         missing_15min,dirty,fault_window FROM ads_grid_15min
                         WHERE dt=%s AND grid_id=%s ORDER BY slot""", d, id)
        elif scope == "street":
            table = "ads_street_series"
            points = q(f"SELECT {common} FROM ads_street_series WHERE dt=%s AND jd_name=%s ORDER BY slot", d, id)
        else:
            table = "ads_region_series"
            points = q(f"""SELECT {common} FROM ads_region_series
                WHERE dt=%s AND scope=%s AND region_key=%s ORDER BY slot""", d, scope, id if scope=="district" else "")
    if not points:
        raise HTTPException(404, "没有对应的时段曲线")
    if [p["slot"] for p in points] != list(range(1, 97)):
        return unavailable("曲线缺少时段或存在重复")
    return result(dict(points=points, scope=scope, id=id, metrics=metrics), d, [table], len(points))


DISTRICT = dict(grid_count="grid_cnt", pile_count="pile_cnt", capacity_kw="capacity_kw",
                energy_kwh="energy_kwh", load_ratio="load_ratio", avg_load_kw="avg_load_kw",
                veh_avg="veh_avg", pile_cnt="pile_cnt")
CURRENT = dict(charge_load="charge_load_kw", holes="missing_power/NULLIF(piled_grid_cnt,0)",
               current_ratio="r.load_ratio", load_ratio="r.load_ratio", veh="vehicle_count", chg="chg_veh")


@api.get("/rankings/districts")
def districts(dt: Day = LAST, metric: str = "energy_kwh", slot: Slot = 0,
              limit: int = Query(16, ge=1, le=16)):
    d = dt.replace("-", "")
    tables = ["ads_district_supply"]
    with reader() as q:
        if metric == "missing":
            tables.append("ads_region_series")
            items = q("""SELECT r.xzq_name, SUM(r.missing_power)/NULLIF(12*a.piled_grid_cnt,0) AS value
                FROM ads_region_series r JOIN ads_district_supply a ON a.dt=r.dt AND a.xzq_name=r.region_key
                WHERE r.scope='district' AND r.dt=%s AND r.slot BETWEEN 69 AND 80
                GROUP BY r.xzq_name,a.piled_grid_cnt ORDER BY value DESC,r.xzq_name LIMIT %s""", d, limit)
        elif slot and metric in CURRENT:
            tables.append("ads_region_series")
            field = expr(CURRENT, metric)
            items = q(f"""SELECT r.xzq_name,{field} AS value
                FROM ads_region_series r JOIN ads_district_supply a ON a.dt=r.dt AND a.xzq_name=r.region_key
                WHERE r.scope='district' AND r.dt=%s AND r.slot=%s ORDER BY value DESC,r.xzq_name LIMIT %s""",
                d, slot, limit)
        else:
            field = expr(DISTRICT, metric)
            items = q(f"""SELECT xzq_name,{field} AS value FROM ads_district_supply
                         WHERE dt=%s ORDER BY value DESC,xzq_name LIMIT %s""", d, limit)
    return result(dict(items=items, metric=metric), d, tables, len(items))


@api.get("/rankings/streets")
def streets(dt: Day = LAST, district: str = "", limit: int = Query(10, ge=1, le=226),
            metric: str = "energy_kwh"):
    d = dt.replace("-", "")
    field = expr(DISTRICT, metric)
    clause = " AND xzq_name=%s" if district else ""
    args = (d, district, limit) if district else (d, limit)
    with reader() as q:
        items = q(f"""SELECT xzq_name,jd_name,{field} AS value FROM ads_street_daily
            WHERE dt=%s{clause} ORDER BY value DESC,xzq_name,jd_name LIMIT %s""", *args)
    return result(dict(items=items, metric=metric), d, ["ads_street_daily"], len(items))


@api.get("/supply-demand/gaps")
def gaps(dt: Day = LAST, limit: int = Query(50, ge=1, le=50)):
    d = dt.replace("-", "")
    with reader() as q:
        items = q("SELECT * FROM ads_grid_gap WHERE dt=%s AND gap_rank<=%s ORDER BY gap_rank", d, limit)
        idle = q("SELECT * FROM ads_grid_gap WHERE dt=%s AND idle_rank<=%s ORDER BY idle_rank", d, limit)
    return result(dict(items=items, idle=idle), d, ["ads_grid_gap"], len(items)+len(idle),
                  formula="Hive gap_rank / idle_rank")


app.include_router(api)
