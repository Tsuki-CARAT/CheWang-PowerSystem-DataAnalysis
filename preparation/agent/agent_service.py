"""Minimal Agent orchestration skeleton.

The module is dependency-free so it can be used during interface integration. Replace
ModelGateway with the team's LLM client and ToolRegistry handlers with HTTP clients
for data/inference/dashboard services.
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Mapping, Optional


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


class AgentError(Exception):
    def __init__(self, code: str, message: str, *, retryable: bool = False):
        self.code, self.message, self.retryable = code, message, retryable
        super().__init__(message)


@dataclass(frozen=True)
class RunRequest:
    session_id: str
    message: str
    scope: Mapping[str, Any] = field(default_factory=dict)
    options: Mapping[str, Any] = field(default_factory=dict)
    tenant_id: str = "demo"
    user_id: str = "anonymous"


@dataclass
class ToolSpec:
    name: str
    description: str
    input_schema: Mapping[str, Any]
    handler: Callable[[Mapping[str, Any], RunRequest], Awaitable[Mapping[str, Any]]]
    timeout_s: float = 15.0
    read_only: bool = True


@dataclass
class RunState:
    run_id: str
    request: RunRequest
    status: str = "queued"
    events: List[Mapping[str, Any]] = field(default_factory=list)
    result: Optional[Mapping[str, Any]] = None
    error: Optional[Mapping[str, Any]] = None


class EventBus:
    def __init__(self) -> None:
        self._queues: Dict[str, List[asyncio.Queue]] = {}

    async def publish(self, run_id: str, event_type: str, data: Mapping[str, Any]) -> Mapping[str, Any]:
        event = {"schema_version": "agent.v1", "event_id": new_id("evt"),
                 "run_id": run_id, "type": event_type, "ts": now_iso(), "data": dict(data)}
        for queue in self._queues.get(run_id, []):
            await queue.put(event)
        return event

    async def subscribe(self, run_id: str) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=100)
        self._queues.setdefault(run_id, []).append(queue)
        return queue

    def unsubscribe(self, run_id: str, queue: asyncio.Queue) -> None:
        queues = self._queues.get(run_id, [])
        if queue in queues:
            queues.remove(queue)


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: Dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ValueError(f"duplicate tool: {spec.name}")
        self._tools[spec.name] = spec

    def list(self) -> List[Mapping[str, Any]]:
        return [{"name": s.name, "description": s.description,
                 "input_schema": s.input_schema, "timeout_s": s.timeout_s,
                 "read_only": s.read_only} for s in self._tools.values()]

    def get(self, name: str) -> ToolSpec:
        try:
            return self._tools[name]
        except KeyError as exc:
            raise AgentError("unknown_tool", f"unknown tool: {name}") from exc

    @staticmethod
    def _validate_scope(args: Mapping[str, Any], request: RunRequest) -> None:
        requested_org = args.get("org_id")
        allowed_org = request.scope.get("org_id")
        if requested_org and allowed_org and requested_org != allowed_org:
            raise AgentError("scope_violation", "tool scope exceeds the run scope")

    async def invoke(self, name: str, args: Mapping[str, Any], request: RunRequest) -> Mapping[str, Any]:
        spec = self.get(name)
        self._validate_scope(args, request)
        if len(json.dumps(args, ensure_ascii=False)) > 32_000:
            raise AgentError("invalid_arguments", "tool arguments exceed size limit")
        try:
            return await asyncio.wait_for(spec.handler(args, request), timeout=spec.timeout_s)
        except asyncio.TimeoutError as exc:
            raise AgentError("tool_timeout", f"tool timed out: {name}", retryable=True) from exc


class ModelGateway:
    """Adapter seam for the LLM. The default planner is deterministic for integration tests."""

    async def plan(self, message: str, tools: Iterable[Mapping[str, Any]]) -> List[Mapping[str, Any]]:
        text = message.lower()
        if any(word in text for word in ("趋势", "trend", "变化", "上升", "下降")):
            return [{"tool": "analyze_trend", "args": {"window": "30d"}},
                    {"tool": "get_dashboard_snapshot", "args": {"window": "30d"}}]
        if any(word in text for word in ("预测", "predict", "风险")):
            return [{"tool": "predict", "args": {}}]
        return [{"tool": "query_metrics", "args": {"window": "30d"}}]

    async def synthesize(self, request: RunRequest, observations: List[Mapping[str, Any]]) -> Mapping[str, Any]:
        cards, series, warnings = [], [], []
        for item in observations:
            if item.get("error"):
                warnings.append(item["error"])
                continue
            payload = item.get("result", {})
            cards.extend(payload.get("cards", []))
            series.extend(payload.get("series", []))
        answer = "已完成分析。请结合卡片、趋势序列和引用查看结果。"
        return {"answer": answer, "confidence": 0.75 if not warnings else 0.45,
                "citations": [{"source": "tool", "tool": x.get("tool")} for x in observations],
                "cards": cards, "series": series, "warnings": warnings}


class AgentService:
    MAX_STEPS = 6

    def __init__(self, registry: ToolRegistry, model: Optional[ModelGateway] = None,
                 bus: Optional[EventBus] = None) -> None:
        self.registry, self.model, self.bus = registry, model or ModelGateway(), bus or EventBus()
        self.runs: Dict[str, RunState] = {}

    async def create_run(self, request: RunRequest) -> RunState:
        message = request.message.strip()
        if not message:
            raise AgentError("invalid_request", "message is required")
        if len(message) > 8_000:
            raise AgentError("invalid_request", "message exceeds 8000 characters")
        run = RunState(new_id("run"), request)
        self.runs[run.run_id] = run
        asyncio.create_task(self._execute(run))
        return run

    async def _emit(self, run: RunState, event_type: str, data: Mapping[str, Any]) -> None:
        event = await self.bus.publish(run.run_id, event_type, data)
        run.events.append(event)

    async def _execute(self, run: RunState) -> None:
        started = time.perf_counter()
        try:
            run.status = "running"
            await self._emit(run, "run.started", {"session_id": run.request.session_id})
            plan = await self.model.plan(run.request.message, self.registry.list())
            if not plan or len(plan) > self.MAX_STEPS:
                raise AgentError("invalid_plan", "planner returned an invalid plan")
            await self._emit(run, "plan.created", {"steps": [{"tool": x.get("tool")} for x in plan]})
            observations: List[Mapping[str, Any]] = []
            for index, step in enumerate(plan):
                name, args = step.get("tool"), step.get("args") or {}
                run.status = "waiting_tool"
                await self._emit(run, "tool.started", {"index": index, "tool": name, "args": args})
                try:
                    result = await self.registry.invoke(name, args, run.request)
                    observation = {"tool": name, "result": result}
                    await self._emit(run, "tool.completed", {"index": index, "tool": name, "result": result})
                except AgentError as exc:
                    observation = {"tool": name, "error": {"code": exc.code, "message": exc.message,
                                                            "retryable": exc.retryable}}
                    await self._emit(run, "tool.failed", {"index": index, "tool": name,
                                                          "error": observation["error"]})
                observations.append(observation)
            run.status = "synthesizing"
            run.result = await self.model.synthesize(run.request, observations)
            await self._emit(run, "answer.drafted", {"result": run.result})
            run.status = "completed"
            await self._emit(run, "run.completed", {"duration_ms": round((time.perf_counter() - started) * 1000),
                                                     "result": run.result})
        except AgentError as exc:
            run.status, run.error = "failed", {"code": exc.code, "message": exc.message, "retryable": exc.retryable}
            await self._emit(run, "run.failed", run.error)
        except Exception as exc:  # pragma: no cover - defensive boundary
            run.status, run.error = "failed", {"code": "internal_error", "message": str(exc), "retryable": True}
            await self._emit(run, "run.failed", run.error)

    def get_run(self, run_id: str) -> RunState:
        try:
            return self.runs[run_id]
        except KeyError as exc:
            raise AgentError("not_found", "run not found") from exc


# Mock handlers make the contract executable before real services are wired.
async def mock_query_metrics(args: Mapping[str, Any], request: RunRequest) -> Mapping[str, Any]:
    return {"cards": [{"id": "risk_rate", "type": "metric", "title": "风险率",
                       "value": 0.127, "unit": "%", "sample_size": 1200}], "series": []}


async def mock_analyze_trend(args: Mapping[str, Any], request: RunRequest) -> Mapping[str, Any]:
    return {"cards": [], "series": [{"id": "risk_trend", "type": "line",
                                       "x": ["2026-12-01", "2026-12-15", "2026-12-28"],
                                       "y": [0.11, 0.12, 0.127], "unit": "%", "sample_size": 1200}]}


async def mock_predict(args: Mapping[str, Any], request: RunRequest) -> Mapping[str, Any]:
    return {"cards": [{"id": "prediction", "type": "metric", "title": "预测风险",
                       "value": 0.127, "unit": "%", "model_version": "mock-v1"}], "series": []}


async def mock_dashboard_snapshot(args: Mapping[str, Any], request: RunRequest) -> Mapping[str, Any]:
    return {"cards": [], "series": [], "dashboard_version": "mock-v1"}


def build_default_service() -> AgentService:
    registry = ToolRegistry()
    common = {"type": "object", "properties": {"window": {"type": "string"},
                                                   "org_id": {"type": "string"}},
              "additionalProperties": False}
    registry.register(ToolSpec("query_metrics", "查询聚合指标", common, mock_query_metrics))
    registry.register(ToolSpec("analyze_trend", "分析时间趋势", common, mock_analyze_trend))
    registry.register(ToolSpec("predict", "调用预测模型", common, mock_predict))
    registry.register(ToolSpec("get_dashboard_snapshot", "获取大屏快照", common, mock_dashboard_snapshot))
    return AgentService(registry)


if __name__ == "__main__":
    async def demo() -> None:
        service = build_default_service()
        run = await service.create_run(RunRequest("s_demo", "查看最近30天风险趋势"))
        while service.get_run(run.run_id).status not in {"completed", "failed"}:
            await asyncio.sleep(0.01)
        print(json.dumps(service.get_run(run.run_id).result, ensure_ascii=False, indent=2))
    asyncio.run(demo())
