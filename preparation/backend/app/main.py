from __future__ import annotations

import asyncio
import json
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from .config import API_VERSION
from .data import (
    district_ranking,
    envelope,
    heatmap,
    meta,
    overview,
    street_ranking,
    timeseries,
)
from .schemas import AlertAck, ApiEnvelope, ChatAskRequest, ChatSessionCreate, RulePatch

app = FastAPI(title="车桩网充电服务运行监测 API", version=API_VERSION)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:4173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/v1/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "version": API_VERSION, "dependencies": {"data": "local_csv", "realtime": "waiting", "forecast": "unavailable"}}


@app.get("/api/v1/meta/overview", response_model=ApiEnvelope)
def get_overview(dt: str | None = None) -> dict[str, Any]:
    try:
        data = overview(dt)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return envelope(data, source="local_csv", row_count=1, provenance=[{"table": "dim_grid + pile_info + station_info + power_15min", "partition": dt or "20260907", "grain": "city/day", "formula": "energy_kwh=sum(charge_load*0.25)"}])


@app.get("/api/v1/kpi", response_model=ApiEnvelope)
def get_kpi(dt: str | None = None, slot: int = Query(0, ge=0, le=96), mode: str = "history") -> dict[str, Any]:
    data = overview(dt)
    data.update({"slot": slot, "mode": mode})
    if mode != "history":
        data["status"] = "waiting" if mode == "realtime" else "unavailable"
    return envelope(data, source="local_csv", status="ok" if mode == "history" else data["status"], placeholder=False, row_count=1)


@app.get("/api/v1/heatmap", response_model=ApiEnvelope)
def get_heatmap(dt: str | None = None, slot: int = Query(0, ge=0, le=96), metric: str = "charge_load", mode: str = "grid", source: str = "history") -> dict[str, Any]:
    if mode not in {"grid", "district"}:
        raise HTTPException(400, "mode must be grid or district")
    points = heatmap(dt, slot, metric)
    if mode == "district":
        # 区划模式只返回聚合点，前端可在同一底图上渲染 choropleth。
        from collections import defaultdict
        grouped: dict[str, dict[str, Any]] = defaultdict(lambda: {"value": 0.0, "count": 0})
        for row in points:
            g = grouped[row["xzq_name"]]
            g["value"] += float(row["value"])
            g["count"] += 1
        points = [{"id": k, "value": v["value"], "grid_count": v["count"]} for k, v in grouped.items()]
    return envelope({"mode": mode, "metric": metric, "slot": slot, "source": source, "points": points}, source="local_csv", row_count=len(points), provenance=[{"table": "sh_grid_500m + power_15min", "partition": dt or "20260907", "grain": "grid×slot", "formula": "p99 clip + sqrt normalization"}])


@app.get("/api/v1/grids/{grid_id}", response_model=ApiEnvelope)
def get_grid(grid_id: str, dt: str | None = None, slot: int = Query(0, ge=0, le=96)) -> dict[str, Any]:
    points = [p for p in heatmap(dt, slot, "charge_load") if p["id"] == grid_id]
    if not points:
        raise HTTPException(404, "grid not found")
    row = points[0]
    row.update({"grid_id": grid_id, "slot": slot, "energy_kwh": float(row["value"] * 0.25 if slot else row["value"] * 0.25), "missing": False})
    return envelope(row, source="local_csv", row_count=1, provenance=[{"table": "sh_grid_500m + power_15min + pile_info", "partition": dt or "20260907", "grain": "grid×slot", "formula": "charge_load×0.25"}])


@app.get("/api/v1/timeseries", response_model=ApiEnvelope)
def get_timeseries(dt: str | None = None, scope: str = "city", id: str | None = None, metrics: str = "charge_load") -> dict[str, Any]:
    if scope not in {"city", "district", "street", "grid"}:
        raise HTTPException(400, "invalid scope")
    series = timeseries(dt, scope, id)
    return envelope({"scope": scope, "id": id, "metrics": metrics, "points": series, "outage_slots": list(range(69, 81))}, source="local_csv", row_count=len(series), provenance=[{"table": "power_15min + sh_grid_500m", "partition": dt or "20260907", "grain": "scope×slot", "formula": "sum charge_load by slot"}])


@app.get("/api/v1/rankings/districts", response_model=ApiEnvelope)
def get_district_rankings(dt: str | None = None, metric: str = "energy_kwh", limit: int = 16) -> dict[str, Any]:
    if limit < 1 or limit > 16:
        raise HTTPException(400, "limit must be between 1 and 16")
    items = district_ranking(dt, metric, limit)
    return envelope({"metric": metric, "items": items}, source="local_csv", row_count=len(items), provenance=[{"table": "power_15min + sh_grid_500m", "partition": dt or "20260907", "grain": "district/day", "formula": "sum charge_load×0.25 for energy_kwh"}])


@app.get("/api/v1/rankings/streets", response_model=ApiEnvelope)
def get_street_rankings(dt: str | None = None, district: str | None = None, metric: str = "energy_kwh", limit: int = 10) -> dict[str, Any]:
    if limit < 1 or limit > 20:
        raise HTTPException(400, "limit must be between 1 and 20")
    items = street_ranking(dt, district, metric, limit)
    return envelope({"metric": metric, "district": district, "items": items}, source="local_csv", row_count=len(items), provenance=[{"table": "power_15min + sh_grid_500m", "partition": dt or "20260907", "grain": "street/day", "formula": "sum charge_load×0.25 for energy_kwh"}])


@app.get("/api/v1/supply-demand/gaps", response_model=ApiEnvelope)
def get_gaps(dt: str | None = None, limit: int = 50) -> dict[str, Any]:
    # 供需缺口的正式口径依赖 ADS/Hive 中的车流需求项。骨架不把充电负荷误当车流，
    # 因此在 ADS 未挂载前返回明确不可用状态，而不是返回伪造的 Top50。
    return envelope({"items": [], "message": "供需缺口需要 ADS 车流需求项，当前本地骨架未挂载该表"}, source="hive", status="unavailable", placeholder=False, row_count=0, provenance=[{"table": "ads_grid_gap", "grain": "grid/day", "formula": "0.45×demand + 0.25×(100−supply) + 0.30×pressure"}])


@app.get("/api/v1/realtime/current", response_model=ApiEnvelope)
def realtime_current(grid_id: str | None = None) -> dict[str, Any]:
    return envelope({"grid_id": grid_id, "window_start": None, "window_end": None, "last_update": None, "realtime": None, "offline": None, "delta": None, "alerts": [], "message": "Kafka/Flink 未连接，当前为等待数据状态"}, source="flink", status="waiting", row_count=0, provenance=[{"table": "rt_grid_15min", "grain": "grid×15min", "formula": "AVG charge_load, SUM veh/chg_veh"}])


@app.get("/api/v1/realtime/stream")
async def realtime_stream():
    async def events():
        payload = {"event": "status", "data": {"status": "waiting", "message": "等待 Kafka/Flink 数据"}}
        yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
        await asyncio.sleep(15)
    return StreamingResponse(events(), media_type="text/event-stream")


@app.get("/api/v1/forecast/series", response_model=ApiEnvelope)
def forecast_series() -> dict[str, Any]:
    return envelope({"points": [], "metrics": {}, "baseline": {}, "alerts": [], "message": "预测模型产物尚未挂载"}, source="model", status="unavailable", placeholder=True, row_count=0, provenance=[{"table": "ads_forecast / ads_forecast_series", "grain": "grid×slot", "formula": "horizon=1"}])


@app.get("/api/v1/forecast/grids/{grid_id}", response_model=ApiEnvelope)
def forecast_grid(grid_id: str) -> dict[str, Any]:
    return envelope({"grid_id": grid_id, "points": [], "alerts": [], "message": "数据不可用"}, source="model", status="unavailable", placeholder=True, row_count=0)


@app.get("/api/v1/alerts", response_model=ApiEnvelope)
def alerts() -> dict[str, Any]:
    return envelope({"items": []}, source="mysql", status="waiting", row_count=0)


@app.patch("/api/v1/alerts/{alert_id}/ack", response_model=ApiEnvelope)
def ack_alert(alert_id: str, body: AlertAck | None = None) -> dict[str, Any]:
    return envelope({"alert_id": alert_id, "status": "acknowledged", "acknowledged_by": body.acknowledged_by if body else None}, source="mysql", row_count=1)


@app.post("/api/v1/chat/sessions", status_code=201)
def create_session(body: ChatSessionCreate | None = None) -> dict[str, Any]:
    return {"session_id": f"s-{uuid.uuid4().hex[:12]}", "created_at": datetime.now(timezone.utc), "context": (body.context.model_dump() if body and body.context else {})}


@app.post("/api/v1/chat/sessions/{session_id}/ask")
def ask(session_id: str, body: ChatAskRequest) -> dict[str, Any]:
    # 真实主子 Agent 逻辑在 work/agent 中，API 层先固定响应契约并显式标记待接入。
    return {"answer_id": f"a-{uuid.uuid4().hex[:12]}", "question": body.question, "chart_type": "table", "rows": [], "conclusion": "问数 Agent 尚未连接数据集群，请先配置 Hive/HBase/MySQL 连接。", "sql": None, "path": "fallback", "link": None, "trace": {"intent": "unknown", "subagents": [], "validation": [], "duration_ms": 0}, "meta": meta(source="mixed", status="unavailable", placeholder=True)}


@app.get("/api/v1/rules", response_model=ApiEnvelope)
def get_rules() -> dict[str, Any]:
    return envelope({"rules": [{"id": "R-OVERLOAD", "level": "p0", "threshold": 0.05, "adjustable": False}, {"id": "R-CITY-PEAK", "level": "p1", "threshold": 230000, "adjustable": True}, {"id": "R-MISSING", "level": "p1", "threshold": 0.05, "adjustable": True}]}, source="local_csv", row_count=3)


@app.patch("/api/v1/rules/{rule_id}", response_model=ApiEnvelope)
def patch_rule(rule_id: str, body: RulePatch) -> dict[str, Any]:
    if rule_id == "R-OVERLOAD":
        raise HTTPException(400, "R-OVERLOAD 为 p0 固定规则，不允许调参")
    return envelope({"id": rule_id, "threshold": body.threshold, "status": "recompute_queued"}, source="mysql", row_count=1)

