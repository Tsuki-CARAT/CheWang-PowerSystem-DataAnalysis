"""FastAPI adapter for the CPW SupervisorAgent.

The adapter keeps the orchestration code transport-agnostic while exposing the
canonical chat contract. Replace Mock* child agents with the Hive, HBase,
Flink and forecast adapters during cluster integration.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

try:
    from .cpw_agent import MockForecastAgent, MockHBaseAgent, MockHiveAgent, MockRealtimeAgent, SupervisorAgent
except ImportError:
    from cpw_agent import MockForecastAgent, MockHBaseAgent, MockHiveAgent, MockRealtimeAgent, SupervisorAgent


class TurnRequest(BaseModel):
    question: str = Field(min_length=1, max_length=8000)
    context: dict[str, Any] = Field(default_factory=dict)


class SessionCreate(BaseModel):
    context: dict[str, Any] = Field(default_factory=dict)


app = FastAPI(title="CPW 主子 Agent API", version="0.1.0")
supervisor = SupervisorAgent([MockHiveAgent(), MockHBaseAgent(), MockRealtimeAgent(), MockForecastAgent()])


@app.post("/api/v1/chat/sessions", status_code=201)
async def create_session(body: SessionCreate | None = None) -> dict[str, Any]:
    session_id = f"s_{uuid.uuid4().hex[:12]}"
    memory = await supervisor.memory.get(session_id)
    memory.slots.update((body.context if body else {}))
    await supervisor.memory.put(memory)
    return {"session_id": session_id, "created_at": datetime.now(timezone.utc), "context": memory.slots}


@app.post("/api/v1/chat/sessions/{session_id}/ask")
async def ask(session_id: str, body: TurnRequest) -> dict[str, Any]:
    result = await supervisor.turn(session_id, body.question, scope=body.context)
    if "error" in result:
        raise HTTPException(status_code=422, detail=result["error"])
    return result


@app.post("/api/v1/chat/turn")
async def turn_alias(body: TurnRequest) -> dict[str, Any]:
    session_id = str(body.context.get("session_id") or f"s_{uuid.uuid4().hex[:12]}")
    return await ask(session_id, body)


@app.get("/api/v1/chat/sessions/{session_id}")
async def session_state(session_id: str) -> dict[str, Any]:
    memory = await supervisor.memory.get(session_id)
    return {"session_id": session_id, "slots": memory.slots, "last_intent": memory.last_intent, "turns": memory.turns[-20:], "provenance": memory.provenance[-20:]}


@app.get("/api/v1/chat/runs/{run_id}/events")
async def run_events(run_id: str) -> StreamingResponse:
    async def stream():
        yield f"data: {json.dumps({'schema_version': 'agent.v1', 'run_id': run_id, 'type': 'run.status', 'data': {'status': 'completed'}}, ensure_ascii=False)}\n\n"
        await asyncio.sleep(0)
    return StreamingResponse(stream(), media_type="text/event-stream")


@app.get("/api/v1/agent/tools")
async def tools() -> dict[str, Any]:
    return {"agents": ["hive", "hbase", "realtime", "forecast"], "limits": {"max_steps": 6, "max_rows": 500, "timeout_seconds": 10}}

