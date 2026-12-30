"""Validated multi-step execution for the stage 3 supervisor.

This module contains no business data. It only passes grounded slots to the
existing read-only agents and derives comparisons from returned rows.
"""
import asyncio
import time

try:
    from .planning import plan_question, Facts
    from .plan_report import describe_step, section, historical_report
    from .resolver import QueryError, window
    from .domain import STREETS, METRICS
    from .agent_service import Gateway
except ImportError:
    from planning import plan_question, Facts
    from plan_report import describe_step, section, historical_report
    from resolver import QueryError, window
    from domain import STREETS, METRICS
    from agent_service import Gateway


def _slots(f: Facts, metric=None, dt=None, slot=None, *, district=None, street=None, grid=None):
    return dict(dt=dt or f.dates[0], explicit_dt=bool(dt or f.dates[0]), areas=[district] if district else list(f.areas),
                metric=metric or (f.metrics[0] if f.metrics else "charge_load"), slot=slot,
                street=street or f.street, street_id=STREETS[street].code if street in STREETS else None,
                rank_street=False, top=f.top, capped=f.capped, ranking=False, grid=grid or f.grid,
                route="history", threshold=f.threshold, week=False, statistics=False,
                intent="aggregate")


class PlanExecutor:
    def __init__(self, supervisor):
        self.supervisor = supervisor

    async def run(self, question, facts, *, allow_model=True):
        steps, method, plan_error = await plan_question(question, facts, allow_model)
        public = [dict(self.public_step(s), label=describe_step(s, facts)) for s in steps]
        result = await self.execute(question, facts, steps)
        completed = {e["step_id"]: e for e in result["events"] if e["type"] == "plan.step.completed"}
        for step in public:
            event = completed.get(step["id"])
            if event:
                step["status"] = "completed"
                if step["agent"] != "answer":
                    step["rows"] = event["rows"]
        result["planning"] = {"method": method, "steps": public}
        if plan_error:
            result.setdefault("warnings", []).append(plan_error)
        return result

    @staticmethod
    def public_step(s):
        return {"id": s.id, "agent": s.agent, "tool": s.tool,
                "depends_on": list(s.depends_on), "status": "planned"}

    async def execute(self, question, facts, steps):
        values, calls, sqls, events = {}, [], [], []
        started = time.perf_counter()
        remaining = list(steps)
        while remaining:
            ready = [s for s in remaining if all(dep in values for dep in s.depends_on)][:2]
            if not ready:
                raise QueryError("规划依赖无法继续执行。", "rejected")
            for step in ready:
                events.append({"type": "plan.step.started", "step_id": step.id,
                               "agent": step.agent, "tool": step.tool})
            async def execute_step(step):
                parents = [values[i] for i in step.depends_on]
                # Parallel reads can finish out of order. Associate each call with
                # its own step before publishing the ordered audit trail.
                step_calls, step_sql = [], []
                data = await self.one(question, facts, step, parents, step_calls, step_sql)
                return data, step_calls, step_sql
            try:
                outcomes = await asyncio.gather(*(execute_step(s) for s in ready), return_exceptions=True)
                for step, outcome in zip(ready, outcomes):
                    if isinstance(outcome, Exception):
                        events.append({"type": "plan.step.failed", "step_id": step.id,
                                       "error": str(outcome)[:160]})
                        if isinstance(outcome, QueryError):
                            raise outcome
                        raise QueryError("规划步骤执行失败，请缩小查询范围。", "unavailable") from None
                    outcome, step_calls, step_sql = outcome
                    calls.extend(dict(c, step_id=step.id) for c in step_calls)
                    sqls.extend(step_sql)
                    values[step.id] = outcome
                    events.append({"type": "plan.step.completed", "step_id": step.id,
                                   "rows": len(outcome.get("rows", [])) if isinstance(outcome, dict) else 0})
                remaining = [s for s in remaining if s not in ready]
            except Exception:
                raise
        final = values[steps[-1].id]
        reads = [step for step in steps if step.agent != "answer"]
        if len(reads) > 1:
            sections = [section(step, values[step.id]) for step in reads]
            if all(step.agent == "history" for step in reads):
                final = historical_report(facts, sections, final)
            else:
                windows = {(p["scope"]["dt"],p["scope"]["slot"]) for p in sections if p["source"] == "realtime"}
                if len(windows) > 1:
                    raise QueryError("回放窗口在查询期间已切换，负荷与告警不属于同一时段，请重新查询。")
                if windows and all(p["source"] == "realtime" for p in sections):
                    final["resolved"] = sections[0]["resolved"]
                final["source_results"] = sections
                final["answer_parts"] = [dict(step_id=p["step_id"], title=p["title"], text=p["answer"])
                                         for p in sections]
                final["insights"] = list(dict.fromkeys(note for p in sections for note in p.get("insights", [])))
                final["answer"] = "\n".join(p["answer"] for p in sections)
                final.update(rows=[{"查询项": p["title"], "结果": p["answer"]} for p in sections],
                             chart="table", link=None, result_step_id=None)
        final["events"] = events
        final["duration_ms"] = round((time.perf_counter() - started) * 1000)
        final["calls"] = calls
        final["sqls"] = sqls
        return final

    async def one(self, question, f, step, parents, calls, sqls):
        a = step.args
        if step.agent == "answer":
            return self.compose(step.tool, parents)
        if step.agent == "history":
            metric = a.metric or (f.metrics[0] if f.metrics else "charge_load")
            district, street, grid = a.district, a.street, a.grid
            if parents:
                p = parents[0]
                rows = p.get("rows", [])
                if not rows:
                    raise QueryError("上一步没有匹配结果，已停止下钻。", "empty")
                if p.get("tool") == "street_rank":
                    rank = f.drill[2] if f.drill else f.ranked_position
                    if len(rows) < rank:
                        raise QueryError(f"街镇榜只有{len(rows)}条，无法读取第{rank}名。", "empty")
                    street = rows[rank-1].get("jd_name")
                    district = (p.get("resolved", {}).get("areas") or [None])[0]
                    if not district and street in STREETS:
                        district = STREETS[street].district
                    if street not in STREETS or STREETS[street].district != district:
                        raise QueryError("街镇与所属区无法核对，已停止下钻。")
                elif p.get("tool") == "district_rank" and f.drill:
                    district = rows[0].get("xzq_name")
                    if not district:
                        raise QueryError("区榜缺少行政区名称，已停止下钻。")
                if p.get("tool") == "grid_max":
                    grid = rows[0].get("grid_id")
                    if not grid:
                        raise QueryError("最高负荷网格缺少编号，已停止后续查询。")
                if p.get("tool") == "week" and rows:
                    dt = (p.get("link") or {}).get("dt")
                    if not dt:
                        raise QueryError("没有唯一的极值日期，无法继续下钻。")
                else:
                    dt = a.dt
            else:
                dt = a.dt
            slots = _slots(f, metric, dt, a.slot, district=district, street=street, grid=grid)
            if f.drill:
                slots["top"] = 1 if step.tool == "district_rank" else f.top
            elif parents and parents[0].get("tool") == "district_rank":
                names = [(r.get("xzq_name") or r.get("区")) for r in parents[0]["rows"][:2]]
                if len(names) != f.top or not all(names):
                    raise QueryError("区榜返回的区名或数量不完整，无法继续比较。")
                slots["areas"] = names
                slots["intent"] = "compare"
            if step.tool in ("street_rank", "district_rank", "grid_max", "filter", "week", "statistics"):
                slots["ranking"] = step.tool in ("street_rank", "district_rank")
                slots["rank_street"] = step.tool == "street_rank"
                slots["week"] = step.tool == "week"
                if slots["week"]:
                    slots["date_range"] = f.date_range
                    slots["confirmed_city"] = not (f.grid or f.areas or f.street)
                slots["statistics"] = step.tool == "statistics"
                slots["threshold"] = f.threshold if step.tool == "filter" else None
            api = Gateway()
            api.allow_model = self.supervisor.allow_model
            rows, chart, answer, link = await self.supervisor.agents["history"].query(api, question, slots)
            calls.extend(api.calls)
            if api.sql:
                sqls.append(api.sql)
            return {"rows": rows, "chart": chart, "answer": answer, "link": link,
                    "tool": step.tool, "sql": api.sql, "resolved": slots, "insights":api.insights,
                    "meta": api.calls[-1]["meta"] if api.calls else {}}
        if step.agent == "realtime":
            api = Gateway(); slots = _slots(f, "charge_load", a.dt, a.slot, grid=a.grid)
            slots["route"] = "realtime"
            slots["tool"] = step.tool
            if step.tool == "alerts": slots["metric"] = None
            rows, chart, answer, link = await self.supervisor.agents["realtime"].query(api, question, slots)
            slots.update(dt=link["dt"], slot=link["slot"])
            calls.extend(api.calls)
            return {"rows": rows, "chart": chart, "answer": answer, "link": link, "tool": step.tool,
                    "resolved": slots, "sql": None, "insights": api.insights, "meta": api.calls[-1]["meta"] if api.calls else {}}
        if step.agent == "forecast":
            api = Gateway(); slots = _slots(f, "charge_load", a.dt, a.slot, grid=a.grid)
            slots["route"] = "forecast"; slots["paired"] = step.tool == "paired"
            slots["tool"] = step.tool
            if step.tool == "metrics": slots["metric"] = "charge_load"
            rows, chart, answer, link = await self.supervisor.agents["forecast"].query(api, question, slots)
            calls.extend(api.calls)
            return {"rows": rows, "chart": chart, "answer": answer, "link": link, "tool": step.tool,
                    "resolved": slots, "sql": None, "insights": api.insights, "meta": api.calls[-1]["meta"] if api.calls else {}}
        raise QueryError("未注册的规划工具。", "rejected")

    def compose(self, tool, parents):
        if tool == "reconcile":
            p = parents[0]; row = p["rows"][0]
            delta = row.get("差值(kW)")
            answer = p["answer"] + (f"该窗口的回放负荷与离线负荷相差 {abs(delta):,.6g} kW。" if delta is not None else "缺少同窗口离线数据，无法对账。")
            return {**p, "answer": answer, "tool": tool}
        if tool == "compare":
            p = parents[0]
            if p.get("tool") == "paired":
                rows = []
                for r in p["rows"]:
                    x, y = r.get("预测(kW)"), r.get("实测(kW)")
                    rows.append({**r, "差值(kW)": None if x is None or y is None else x-y})
                largest = max(rows, key=lambda r: abs(r["差值(kW)"]))
                delta = largest["差值(kW)"]
                comparison = ("预测与实测一致" if not delta else
                              f"预测比实测{'高' if delta > 0 else '低'} {abs(delta):,.4f} kW")
                scope = p["resolved"]
                area = "网格 " + scope["grid"] if scope.get("grid") else "上海全市"
                prefix = f"{scope['dt']} {area}的 v5 预测与实测对比，"
                if len(rows) > 1:
                    prefix += f"{len(rows)} 个有效时段中绝对误差最大的是"
                answer = (prefix + window(largest["slot"]) + f"，预测负荷为 {largest['预测(kW)']:,.4f} kW，"
                          f"实测负荷为 {largest['实测(kW)']:,.4f} kW，{comparison}。")
                return {**p, "rows": rows, "chart": "table", "answer": answer, "tool": tool,
                        "insights":["只比较同一目标时段内可评分的样本，表中差值按预测负荷减去实测负荷计算。"]}
            left, right = parents
            rows = [dict(日期=p["resolved"]["dt"], 时段=p["resolved"]["slot"] or "全天",
                         **p["rows"][0]) for p in (left,right)]
            return {**left, "rows": rows, "chart": "table", "answer": left["answer"] + "；" + right["answer"], "tool": tool}
        if tool == "peak":
            return {**parents[0], "tool": tool}
        if len(parents) == 1:
            return {**parents[0], "tool": tool}
        rows = []
        for p in parents: rows.extend(p.get("rows", []))
        return {"rows": rows, "chart": "table", "answer": "；".join(p.get("answer", "") for p in parents),
                "link": parents[0].get("link") if parents else {}, "tool": tool,
                "sql": None, "meta": parents[0].get("meta", {}) if parents else {}}
