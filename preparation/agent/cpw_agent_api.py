"""Local CPW chat API."""
import json
import os
import uuid
from pathlib import Path
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, AliasChoices

if __package__:
    from .cpw_agent import SupervisorAgent, deepseek
    from .sql_engine import SECRET, CA, SQL_SECONDS, MAX_ROWS, CONCURRENCY
    from .cluster_probe import probe as cluster_probe
else:
    from cpw_agent import SupervisorAgent, deepseek
    from sql_engine import SECRET, CA, SQL_SECONDS, MAX_ROWS, CONCURRENCY
    from cluster_probe import probe as cluster_probe


class SessionCreate(BaseModel):
    context: dict = Field(default_factory=dict)


class TurnRequest(SessionCreate):
    question: str = Field(min_length=1, max_length=500, validation_alias=AliasChoices("question", "message"))
    session_id: str | None = None


app = FastAPI(title="车桩网问数 API", version="0.5.0")
supervisor = SupervisorAgent(allow_model=os.getenv("CPW_LOCAL_VERIFY")!="1" and os.getenv("CPW_P4_PROFILE")!="test")


def new_id():
    return "s_" + uuid.uuid4().hex


@app.post("/api/v1/chat/sessions", status_code=201)
async def create_session(body: SessionCreate | None = None):
    sid = new_id()
    state = supervisor.session(sid)
    state["context"] = body.context if body else {}
    return {"session_id": sid, "created_at": datetime.now(timezone.utc), "context": state["context"]}


@app.post("/api/v1/chat/sessions/{session_id}/ask")
async def ask(session_id: str, body: TurnRequest):
    context = supervisor.session(session_id).get("context", {})
    return await supervisor.turn(session_id, body.question, scope={**context, **body.context})


@app.post("/api/v1/chat/turn")
async def turn_alias(body: TurnRequest):
    return await ask(str(body.session_id or body.context.get("session_id") or new_id()), body)


@app.get("/api/v1/chat/sessions/{session_id}")
async def session_state(session_id: str):
    if session_id not in supervisor.sessions:
        raise HTTPException(404, "会话不存在或已过期")
    return supervisor.session(session_id)


@app.get("/api/v1/chat/runs/{run_id}/events")
async def run_events(run_id: str):
    if run_id not in supervisor.runs:
        raise HTTPException(404, "运行记录不存在或已过期")
    record = supervisor.runs[run_id]
    if isinstance(record, dict):
        events = [dict(schema_version="agent.v1", run_id=run_id, type=e.get("type", "run.status"), data=e)
                  for e in record.get("events", [])]
        events.append(dict(schema_version="agent.v1", run_id=run_id, type="run.status",
                           data={"status": record.get("status", "completed")}))
    else:
        events = [dict(schema_version="agent.v1", run_id=run_id, type="run.status", data={"status": record})]
    body = ["data: " + json.dumps(e, ensure_ascii=False) + "\n\n" for e in events]
    return StreamingResponse(iter(body), media_type="text/event-stream")


@app.get("/api/v1/agent/tools")
async def tools():
    key, model = deepseek.settings()
    cluster = cluster_probe()
    available = []
    unavailable = []
    for name, ready in (("hive", cluster["hive"]["ready"] and cluster["hive"].get("data_ready", False)),
                        ("hbase", cluster["hbase"]["ready"])):
        (available if ready else unavailable).append(name)
    return dict(agents=[name for name in supervisor.agents if name not in unavailable], unavailable=unavailable,
                source_root=str(Path(__file__).resolve().parents[2]),
                deepseek_configured=bool(key), model=model, gateway="cpw-readonly",
                history="mysql-select", sql_ready=SECRET.is_file() and CA.is_file(),
                planner="deepseek-validated", plan_steps=6, event_stream="sse",
                cluster=cluster,
                sources={"hive": "HiveServer2 / HDFS ORC ADS快照", "hbase": "REST RowKey / 有界街道曲线",
                         "realtime": os.getenv("CPW_AGENT_STREAM", "ods_replay"), "forecast": "v5 / full82 跟随预测页"},
                limits={"top": 20, "timeout_seconds": 9, "sql_seconds": SQL_SECONDS,
                        "sql_rows": MAX_ROWS, "sql_concurrency": CONCURRENCY})
