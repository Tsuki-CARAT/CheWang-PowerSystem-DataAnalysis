from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ResponseMeta(BaseModel):
    trace_id: str
    source: str
    generated_at: datetime
    freshness_seconds: float | None = None
    status: str = "ok"
    placeholder: bool = False
    row_count: int = 0
    provenance: list[dict[str, Any]] = Field(default_factory=list)


class ApiEnvelope(BaseModel):
    data: Any
    meta: ResponseMeta


class FocusContext(BaseModel):
    dt: str | None = None
    slot: int | None = Field(default=None, ge=0, le=96)
    district: str | None = None
    street: str | None = None
    grid: str | None = None
    metric: str | None = None


class ChatAskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    context: FocusContext | None = None


class ChatSessionCreate(BaseModel):
    context: FocusContext | None = None


class RulePatch(BaseModel):
    threshold: float


class AlertAck(BaseModel):
    acknowledged_by: str | None = None
