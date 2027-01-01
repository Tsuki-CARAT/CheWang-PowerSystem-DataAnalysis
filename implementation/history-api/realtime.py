"""P3. Read completed Flink windows and compare to the same 5,000-grid ADS scope."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated
from uuid import uuid4
import os

from fastapi import APIRouter, Depends, HTTPException, Request, Response
import orjson
from pydantic import BaseModel, ConfigDict, Field

from database import realtime_reader as reader, realtime_transaction

router = APIRouter(prefix="/api/v1")
SH = timezone(timedelta(hours=8))
FIELDS = ("charge_load", "veh", "chg_veh")
DEMO = os.environ.get("CPW_REALTIME_DB") == "cpw_demo"
SOURCE_MODE = "continuous_demo" if DEMO else "ods_replay"


def stamp(t):
    return t.replace(tzinfo=SH).isoformat(timespec="milliseconds") if t else None


def output(data, status, tables, n=1):
    meta = dict(source="mysql", source_mode=SOURCE_MODE, placeholder=False,
                status=status, trace_id=uuid4().hex, row_count=n,
                generated_at=datetime.now(SH).isoformat(),
                demo=DEMO,
                provenance=[dict(table=("cpw_app." if name.startswith("ads_") or not DEMO else "cpw_demo.")+name) for name in tables])
    return Response(orjson.dumps(dict(data=data, meta=meta)), media_type="application/json",
                    headers={"Cache-Control": "no-store"})


def window(q):
    rows = q("SELECT * FROM rt_window ORDER BY window_start DESC LIMIT 1")
    if not rows:
        return None
    w = rows[0]
    start = w["window_start"]
    if w["source_mode"] != SOURCE_MODE or w["window_end"] != start+timedelta(minutes=15):
        raise HTTPException(503, "实时窗口来源或边界异常")
    w["slot"] = 1 + start.hour*4 + start.minute//15
    w["dt"] = start.strftime("%Y%m%d")
    return w


def progress(q):
    rows = q("SELECT * FROM rt_status")
    if not rows:
        raise HTTPException(503, "流状态不可用")
    return rows[0]


def alerts(q, w):
    items = q("""SELECT alert_id,rule_id,priority AS level,grid_id,metric_value,threshold,
                 ack_by,ack_at FROM rt_active_alert WHERE window_start=%s
                 ORDER BY priority DESC,metric_value DESC,alert_id""", w["window_start"])
    for item in items:
        item.update(slot=w["slot"], status="acknowledged" if item["ack_at"] else "active",
                    ack_at=stamp(item["ack_at"]))
    return items


@router.get("/realtime/current")
def current():
    tables = ["rt_status", "rt_window", "rt_active_alert", "ads_grid_15min"]
    with reader() as q:
        state = progress(q)
        w = window(q)
        if not w:
            return output(dict(last_update=None, realtime=None, offline=None, alerts=[]),
                          "waiting", tables[:2], 0)
        offline = q("""SELECT COUNT(*) AS grids,SUM(charge_load) AS charge_load,
                       SUM(veh) AS veh,SUM(chg_veh) AS chg_veh FROM ads_grid_15min
                       WHERE dt=%s AND slot=%s""", w["dt"], w["slot"])[0]
        events = alerts(q, w)
        demo_state = q("SELECT sequence_no,logical_window,source_window,cycle FROM demo_state WHERE id=1")[0] if DEMO else None
        ingest = q("SELECT * FROM demo_ingest WHERE id=1")[0] if DEMO else None
    if offline["grids"] != 5000:
        offline = None
    # Flink sums 90 fractional vehicle samples. Remove sub-micro-unit noise for display.
    for k in FIELDS:
        for row in (w, offline):
            if row and row[k] is not None:
                row[k] = round(float(row[k]), 6)
    delta = {k: round(w[k]-float(offline[k]), 6) if offline and offline[k] is not None
             and w[k] is not None else None for k in FIELDS}
    live = {k: w[k] for k in (*FIELDS, "online_piles", "missing_grids", "missing_ratio")}
    live["alert_count"] = len(events)
    data = dict(slot=w["slot"], window_start=stamp(w["window_start"]), window_end=stamp(w["window_end"]),
                last_update=stamp(state["last_update"]), window_updated_at=stamp(w["last_update"]),
                event_ts=state["event_ts"], late_events=state["late_events"], source_mode=w["source_mode"],
                realtime=live, offline=offline, delta=delta, alerts=events)
    if DEMO:
        for key in ("started_at", "last_consumed_at", "completed_at"):
            ingest[key] = stamp(ingest[key])
        ingest["percent"] = round(min(100,100*ingest["received_records"]/ingest["expected_records"]),1) if ingest["expected_records"] else 0
        data["demo"] = {**demo_state, "source_window": stamp(demo_state["source_window"]),
                        "ingest": ingest,
                        "source_slots": [69,70,71,72,73], "note": "隔离循环演示，逻辑事件时间递增，原始业务时段循环"}
    return output(data, state["freshness"], tables)


def district_points(rows, metric):
    """Use the registered capacity of every piled grid, including silent ones (ADS scope)."""
    areas = {}
    for row in rows:
        key = row["xzq_name"]
        area = areas.setdefault(key, dict(id=key, charge_load=None, capacity_kw=0,
                                         grid_count=0, missing_count=0))
        area["grid_count"] += 1
        cap = row["capacity_kw"]
        if cap is None or cap < 0:
            raise HTTPException(503, "额定容量维表异常")
        area["capacity_kw"] += cap
        if row["charge_load"] is None:
            area["missing_count"] += 1
        else:
            area["charge_load"] = (area["charge_load"] or 0) + row["charge_load"]
    for area in areas.values():
        area["observed_count"] = area["grid_count"] - area["missing_count"]
        area["coverage"] = area["observed_count"] / area["grid_count"]
        value = area["charge_load"]
        if metric == "load_ratio":
            value = value / area["capacity_kw"] if value is not None and area["capacity_kw"] else None
        area["value"] = value
        area["missing"] = value is None
    return list(areas.values())


def realtime_map(dt, slot, metric, mode):
    if metric not in {"charge_load", "load_ratio"}:
        raise HTTPException(422, "实时地图仅支持 charge_load 或 load_ratio")
    with reader() as q:
        w = window(q)
        if not w or (slot and (w["slot"] != slot or w["dt"] != dt)):
            raise HTTPException(404, "请求时段与最新已完成窗口不一致")
        state = progress(q)
        rows = q("""SELECT r.grid_id AS id,a.lon,a.lat,a.xzq_name,a.jd_name,
                           r.charge_load,a.capacity_kw
                    FROM rt_grid_15min r JOIN ads_grid_15min a ON a.grid_id=r.grid_id
                    AND a.dt=%s AND a.slot=%s WHERE r.window_start=%s AND r.source_mode=%s
                    ORDER BY r.grid_id""", w["dt"], w["slot"], w["window_start"], w["source_mode"])
    if (len(rows) != 5000 or len({r["id"] for r in rows}) != 5000 or
            sum(r["charge_load"] is None for r in rows) != w["missing_grids"]):
        raise HTTPException(503, "实时地图网格或缺测计数异常")
    if mode == "district":
        rows = district_points(rows, metric)
        if len(rows) != 16:
            raise HTTPException(503, "实时地图行政区不全")
    else:
        for row in rows:
            power = row.pop("charge_load")
            cap = row.pop("capacity_kw")
            row["value"] = power if metric == "charge_load" else (
                power / cap if power is not None and cap is not None and cap > 0 else None)
            row["missing"] = row["value"] is None
    return output(dict(points=rows, source="realtime", slot=w["slot"], metric=metric, mode=mode,
                       window_start=stamp(w["window_start"]), last_update=stamp(state["last_update"])),
                  state["freshness"], ["rt_grid_15min","ads_grid_15min","rt_status","rt_window"], len(rows))


@router.get("/rules")
def rules():
    with reader() as q:
        rows = q("SELECT rule_id AS id, priority, threshold FROM rt_rule_config ORDER BY priority, rule_id")
    for row in rows:
        row.update(adjustable=row["priority"]=="p1", threshold=float(row["threshold"]))
    return output(dict(rules=rows), "ok", ["rt_rule_config"], len(rows))


@router.get("/alerts")
def latest_alerts():
    with reader() as q:
        w = window(q)
        items = alerts(q, w) if w else []
    return output(dict(items=items), "ok" if w else "waiting", ["rt_active_alert","rt_window"], len(items))


def local_write(request: Request):
    # Allow only loopback integration hosts. Vite proxies browser requests with the upstream Host.
    host = request.headers.get("host")
    web_port, api_port = (8198, 8322) if DEMO else (8197, 8320)
    if host not in {f"127.0.0.1:{web_port}", f"127.0.0.1:{api_port}", f"localhost:{web_port}", f"localhost:{api_port}"}:
        raise HTTPException(403, "仅本机联调服务允许写入")
    origins = {None, "http://"+host}
    if host == f"127.0.0.1:{api_port}":
        origins.update({f"http://127.0.0.1:{web_port}", f"http://localhost:{web_port}"})
    if request.headers.get("origin") not in origins:
        raise HTTPException(403, "禁止跨站写入")
    if request.headers.get("content-type","").split(";")[0].lower() != "application/json":
        raise HTTPException(415, "仅接受 JSON")


class RuleChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    threshold: Annotated[Decimal, Field(ge=0, max_digits=16, decimal_places=8, allow_inf_nan=False)]


class Acknowledge(BaseModel):
    model_config = ConfigDict(extra="forbid")
    acknowledged_by: str = Field(pattern=r"^[A-Za-z0-9_.一-龥-]{1,64}$")


@router.patch("/rules/{rule_id}", dependencies=[Depends(local_write)])
def set_rule(rule_id: str, change: RuleChange):
    if rule_id not in {"R-CITY-PEAK","R-MISSING"}:
        raise HTTPException(403, "只允许调整 p1 规则")
    value = change.threshold
    if value >= 100000000 or (rule_id == "R-MISSING" and value > 1):
        raise HTTPException(422, "阈值超出范围")
    with realtime_transaction() as cur:
        cur.execute("CALL cpw_set_p1(%s,%s)", (rule_id,value))
        while cur.nextset():
            pass
        cur.execute("SELECT COUNT(*) AS n FROM rt_active_alert WHERE rule_id=%s", (rule_id,))
        n = cur.fetchone()["n"]
    return output(dict(id=rule_id, threshold=float(value), active_windows=n),
                  "ok", ["rt_rule_config","rt_alert"])


@router.patch("/alerts/{alert_id}/ack", dependencies=[Depends(local_write)])
def acknowledge(alert_id: str, body: Acknowledge):
    with realtime_transaction() as cur:
        cur.execute("""SELECT alert_id,ack_by,ack_at FROM rt_alert
                       WHERE alert_id=%s AND active=1 FOR UPDATE""", (alert_id,))
        row = cur.fetchone()
        if not row or row["alert_id"] != alert_id:
            raise HTTPException(404, "未找到有效告警")
        if row["ack_at"] is None:
            cur.execute("UPDATE rt_alert SET ack_by=%s,ack_at=CURRENT_TIMESTAMP(3) WHERE alert_id=%s",
                        (body.acknowledged_by,alert_id))
            cur.execute("SELECT ack_by,ack_at FROM rt_alert WHERE alert_id=%s", (alert_id,))
            row = cur.fetchone()
    return output(dict(alert_id=alert_id, status="acknowledged", ack_by=row["ack_by"],
                       ack_at=stamp(row["ack_at"])), "ok", ["rt_alert"])
