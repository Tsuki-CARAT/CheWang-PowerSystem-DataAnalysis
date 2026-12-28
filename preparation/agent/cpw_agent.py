"""CPW master/sub-agent orchestration skeleton.

This file is intentionally transport-agnostic. Wrap ``SupervisorAgent.turn`` in
FastAPI POST /api/v1/chat/turn and stream ``EventBus`` events over SSE.
"""
from __future__ import annotations

import asyncio
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Protocol, Sequence, Tuple

try:
    from sql_guard import SQLPolicyError, validate_sql
except ImportError:  # package import when launched from parent directory
    from .sql_guard import SQLPolicyError, validate_sql


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


@dataclass
class SessionMemory:
    session_id: str
    slots: Dict[str, Any] = field(default_factory=dict)
    last_intent: Optional[str] = None
    last_result_ref: Optional[str] = None
    turns: List[Mapping[str, Any]] = field(default_factory=list)
    provenance: List[Mapping[str, Any]] = field(default_factory=list)

    def remember(self, user_text: str, run_id: str, result: Mapping[str, Any]) -> None:
        self.turns.append({"role": "user", "content": user_text, "run_id": run_id})
        self.turns.append({"role": "assistant", "run_id": run_id, "chart_type": result.get("chart_type")})
        self.last_result_ref = run_id
        self.turns = self.turns[-40:]  # 20 user/assistant turns
        self.provenance.extend(result.get("trace", {}).get("tables", []))
        self.provenance = self.provenance[-20:]


class MemoryStore(Protocol):
    async def get(self, session_id: str) -> SessionMemory: ...
    async def put(self, memory: SessionMemory) -> None: ...


class InMemoryMemoryStore:
    def __init__(self) -> None:
        self.items: Dict[str, SessionMemory] = {}

    async def get(self, session_id: str) -> SessionMemory:
        return self.items.setdefault(session_id, SessionMemory(session_id))

    async def put(self, memory: SessionMemory) -> None:
        self.items[memory.session_id] = memory


@dataclass(frozen=True)
class PlanStep:
    step_id: str
    agent: str
    tool: str
    args: Mapping[str, Any]
    depends_on: Tuple[str, ...] = ()


@dataclass(frozen=True)
class ChildResult:
    rows: Sequence[Mapping[str, Any]]
    source: str
    table: str
    query_ms: int
    data_version: str = "unknown"
    sql: Optional[str] = None
    chart_hint: Optional[str] = None
    warnings: Tuple[str, ...] = ()


class ChildAgent(Protocol):
    name: str
    async def execute(self, tool: str, args: Mapping[str, Any], *, trace_id: str) -> ChildResult: ...


class MockHiveAgent:
    name = "hive"
    async def execute(self, tool: str, args: Mapping[str, Any], *, trace_id: str) -> ChildResult:
        # Replace with a parameterized MySQL/Hive adapter. Keep values mock-only for smoke tests.
        sql = "SELECT xzq_name, SUM(pile_cnt) AS pile_cnt FROM ads_region_rank GROUP BY xzq_name"
        checked = validate_sql(sql, {"region": args.get("region")})
        return ChildResult(
            rows=[{"xzq_name": "杨浦区", "pile_cnt": 4200}], source="hive",
            table="ads_region_rank", query_ms=4, data_version="2026-09-07",
            sql=checked.sql, chart_hint="bar_horizontal",
        )


class MockHBaseAgent:
    name = "hbase"
    async def execute(self, tool: str, args: Mapping[str, Any], *, trace_id: str) -> ChildResult:
        return ChildResult(
            rows=[{"p96": "18:00", "charge_load": 123.4}], source="hbase",
            table="street_15min", query_ms=6, data_version="2026-09-07", chart_hint="line",
        )


class MockRealtimeAgent:
    name = "realtime"
    async def execute(self, tool: str, args: Mapping[str, Any], *, trace_id: str) -> ChildResult:
        return ChildResult(
            rows=[{"grid_id": args.get("grid_id"), "charge_load": 123.4, "last_update": "2026-09-07T18:00:10Z"}],
            source="realtime", table="rt_grid_15min", query_ms=7, data_version="window-18:00",
        )


class MockForecastAgent:
    name = "forecast"
    async def execute(self, tool: str, args: Mapping[str, Any], *, trace_id: str) -> ChildResult:
        return ChildResult(
            rows=[{"grid_id": args.get("grid_id"), "pred_load": 130.0, "horizon": 1}],
            source="forecast", table="ads_forecast", query_ms=8, data_version="model-v1",
        )


class SlotResolver:
    METRICS = {"桩数": "pile_cnt", "充电桩": "pile_cnt", "负载率": "load_ratio", "电量": "energy_kwh", "充电量": "energy_kwh", "负荷": "charge_load", "充电负荷": "charge_load"}
    INTENT_WORDS = {
        "aggregate": ("多少", "总数", "平均", "最大", "最小"),
        "ranking": ("最高", "最多", "前", "top", "排名"),
        "filter": ("超过", "低于", "大于", "小于"),
        "time": ("点", "时段", "哪一天", "趋势"),
        "compare": ("对比", "比较", "差多少", "差值"),
        "jump": ("定位", "详情", "跳转"),
    }

    def resolve(self, text: str, previous: Mapping[str, Any]) -> Tuple[str, Dict[str, Any]]:
        slots = dict(previous)
        for label, metric in self.METRICS.items():
            if label in text:
                slots["metric"] = metric
                break
        region = re.search(r"(浦东新区|杨浦区|黄浦区|徐汇区|长宁区|静安区|普陀区|虹口区|闵行区|宝山区|嘉定区|金山区|松江区|青浦区|奉贤区|崇明区)", text)
        if region:
            slots["region"] = region.group(1)
        hour = re.search(r"(\d{1,2})\s*点", text)
        if hour:
            slots["slot"] = min(96, int(hour.group(1)) * 4)
        topn = re.search(r"(?:top|前|前面)\s*(\d+)", text, re.I)
        if topn:
            slots["topn"] = min(20, max(1, int(topn.group(1))))
        intent = "aggregate"
        lower = text.lower()
        for name, words in self.INTENT_WORDS.items():
            if any(word in lower or word in text for word in words):
                intent = name
                break
        return intent, slots


class Planner:
    """Deterministic planner for common paths. LLM planner can implement the same interface."""
    def make_plan(self, intent: str, slots: Mapping[str, Any], text: str) -> List[PlanStep]:
        if intent == "jump":
            return []
        if intent == "compare" and ("预测" in text and "实时" in text):
            return [PlanStep("realtime", "realtime", "window", slots), PlanStep("forecast", "forecast", "forecast_next", {**slots, "horizon": 1})]
        if "预测" in text:
            return [PlanStep("forecast", "forecast", "forecast_next", {**slots, "horizon": 1})]
        if "实时" in text or "当前窗口" in text:
            return [PlanStep("realtime", "realtime", "window", slots)]
        if "街道" in text and ("曲线" in text or "趋势" in text or "点" in text):
            return [PlanStep("hbase", "hbase", "street_series", slots)]
        return [PlanStep("hive", "hive", "query", slots)]


class AnswerComposer:
    @staticmethod
    def chart_type(rows: Sequence[Mapping[str, Any]], hint: Optional[str] = None) -> str:
        if hint:
            return hint
        if not rows:
            return "table"
        keys = list(rows[0])
        if len(rows) == 1 and len(keys) == 1:
            return "single"
        if any(k in {"slot", "p96", "data_date"} for k in keys):
            return "line"
        if len(keys) == 2 and len(rows) <= 15:
            return "bar_horizontal"
        return "table"

    @staticmethod
    def compose(intent: str, slots: Mapping[str, Any], results: Sequence[ChildResult], run_id: str) -> Mapping[str, Any]:
        rows = [row for result in results for row in result.rows][:500]
        chart = AnswerComposer.chart_type(rows, results[0].chart_hint if results else None)
        warnings = [warning for result in results for warning in result.warnings]
        if not rows:
            conclusion = "没有找到相关数据，请检查区、街道、日期或时段。"
        elif chart == "single":
            conclusion = "已返回符合条件的单值指标。"
        else:
            conclusion = f"已返回 {len(rows)} 行结果，图表类型为 {chart}。"
        link = {k: slots.get(k) for k in ("region", "street", "slot", "grid") if slots.get(k) is not None}
        return {"schema_version": "chat.v1", "run_id": run_id, "answer": conclusion,
                "rows": rows, "chart_type": chart, "conclusion": conclusion, "link": link,
                "trace": {"path": "→".join(r.source for r in results), "tables": [r.table for r in results],
                          "query_ms": sum(r.query_ms for r in results), "row_count": len(rows)},
                "sql": next((r.sql for r in results if r.sql), None), "warnings": warnings}


class SupervisorAgent:
    def __init__(self, agents: Iterable[ChildAgent], memory: Optional[MemoryStore] = None) -> None:
        self.agents = {agent.name: agent for agent in agents}
        self.memory = memory or InMemoryMemoryStore()
        self.resolver, self.planner = SlotResolver(), Planner()

    async def turn(self, session_id: str, text: str, *, scope: Optional[Mapping[str, Any]] = None) -> Mapping[str, Any]:
        if not text.strip():
            return {"error": {"code": "INVALID_REQUEST", "message": "请输入问题"}}
        if len(text) > 8_000:
            return {"error": {"code": "INVALID_REQUEST", "message": "问题过长，请缩小范围"}}
        memory = await self.memory.get(session_id)
        intent, slots = self.resolver.resolve(text, memory.slots)
        plan = self.planner.make_plan(intent, slots, text)
        if len(plan) > 6:
            return {"error": {"code": "AGENT_PLAN_FAILED", "message": "问题过于复杂，请拆成更小的问题"}}
        run_id, trace_id = new_id("run"), new_id("trace")
        results: List[ChildResult] = []
        # No dependencies in the deterministic common paths. General planner may
        # topologically schedule steps and pass prior outputs through args.
        try:
            async def one(step: PlanStep) -> ChildResult:
                agent = self.agents.get(step.agent)
                if agent is None:
                    raise RuntimeError(f"unknown child agent: {step.agent}")
                return await asyncio.wait_for(agent.execute(step.tool, step.args, trace_id=trace_id), timeout=10)
            results = list(await asyncio.gather(*(one(step) for step in plan))) if plan else []
        except asyncio.TimeoutError:
            return {"run_id": run_id, "error": {"code": "DATA_TIMEOUT", "message": "查询超时，请缩小范围"}}
        except SQLPolicyError as exc:
            return {"run_id": run_id, "error": {"code": "SQL_POLICY_REJECTED", "message": exc.message}}
        except Exception:
            return {"run_id": run_id, "error": {"code": "DATA_UNAVAILABLE", "message": "数据服务暂不可用"}}
        result = AnswerComposer.compose(intent, slots, results, run_id)
        if intent == "jump":
            result = {"schema_version": "chat.v1", "run_id": run_id, "answer": "已生成大屏定位参数。", "rows": [], "chart_type": "single", "link": slots, "warnings": []}
        memory.slots, memory.last_intent = slots, intent
        memory.remember(text, run_id, result)
        await self.memory.put(memory)
        return result


async def demo() -> None:
    supervisor = SupervisorAgent([MockHiveAgent(), MockHBaseAgent(), MockRealtimeAgent(), MockForecastAgent()])
    print(await supervisor.turn("s_demo", "18点杨浦区充电负荷"))
    print(await supervisor.turn("s_demo", "这里再看预测"))


if __name__ == "__main__":
    asyncio.run(demo())
