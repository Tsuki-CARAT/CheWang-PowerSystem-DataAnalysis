"""Grounded multi-source plans. Model plans never carry SQL, URLs or free arguments."""
from __future__ import annotations
import asyncio
import json
import re
import time
if __package__:
    from .query_requirements import require_scope
else:
    from query_requirements import require_scope


from pydantic import BaseModel, ConfigDict, Field

try:
    from . import deepseek
    from .agent_service import Gateway
    from .resolver import resolve, parse_date, QueryError, need
    from .domain import METRICS, STATIC_ARCHIVE_METRICS, DISTRICTS, STREETS
    from .reporting import metric_name
    from .cluster_adapters import ClusterEmpty, ClusterUnavailable
except ImportError:
    import deepseek
    from agent_service import Gateway
    from resolver import resolve, parse_date, QueryError, need
    from domain import METRICS, STATIC_ARCHIVE_METRICS, DISTRICTS, STREETS
    from reporting import metric_name
    from cluster_adapters import ClusterEmpty, ClusterUnavailable

SOURCE = re.compile(r"hive|hbase|mysql|实时|预测|(?<![A-Za-z])v5(?![A-Za-z])", re.I)
NAMES = {"hive": "hive", "hbase": "hbase", "mysql": "history", "实时": "realtime", "预测": "forecast", "v5": "forecast"}


class SourceStep(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=r"^s[1-6]$")
    agent: str
    tool: str
    depends_on: list[str] = Field(max_length=5)


class SourcePlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    steps: list[SourceStep] = Field(min_length=2, max_length=6)


def explicit_sources(q):
    return list(dict.fromkeys(NAMES[m[0].lower()] for m in SOURCE.finditer(q)))


def validate_plan(raw, sources):
    plan = SourcePlan.model_validate(raw)
    reads, final = plan.steps[:-1], plan.steps[-1]
    if (len(reads) != len(sources) or {s.agent for s in reads} != set(sources)
            or len({s.id for s in plan.steps}) != len(plan.steps)
            or any(s.tool != "read" or s.depends_on for s in reads)
            or final.agent != "answer" or final.tool != "merge"
            or len(final.depends_on) != len(reads) or set(final.depends_on) != {s.id for s in reads}):
        raise ValueError("跨源计划不符合已锁定工具及依赖")
    return plan.steps


async def plan_sources(q, sources, enabled):
    fallback = {"steps": [dict(id=f"s{i+1}", agent=s, tool="read", depends_on=[]) for i, s in enumerate(sources)] +
                [dict(id=f"s{len(sources)+1}", agent="answer", tool="merge", depends_on=[f"s{i+1}" for i in range(len(sources))])]}
    if enabled:
        prompt = ("你是车桩网跨源主管，只输出JSON计划，不回答业务问题。格式为 " + json.dumps(fallback, ensure_ascii=False) +
                  "。取数步骤可调整顺序，各数据源恰好一次，tool固定read，无依赖。最后一步answer.merge依赖全部取数步骤。"
                  "不得添加参数、SQL、URL或其他工具。本地已锁定数据源 " + str(sources))
        raw, method = await deepseek.request_json(q, prompt, 650)
        if raw is not None:
            try:
                return validate_plan(raw, sources), method
            except (ValueError, TypeError):
                pass
    return validate_plan(fallback, sources), "规则降级" if enabled else "规则"


def source_questions(q, sources):
    """A shared scope or one explicitly named clause per source. Never invent scopes."""
    hits = list(SOURCE.finditer(q))
    # A source named as the comparison target ("跟 Hive 比") is a reference
    # to the earlier result, not another request to read that source.
    source_hits = list(SOURCE.finditer(q))
    hits = [hit for hit in hits if not (
        NAMES[hit[0].lower()] == "hive" and
        any(NAMES[prior[0].lower()] == "hbase" for prior in source_hits if prior.start() < hit.start()) and
        re.search(r"(?:跟|与|和)\s*$", q[max(0, hit.start()-5):hit.start()]) and
        re.match(r"\s*(?:比|比较|核对|对账)", q[hit.end():])
    )]
    # ``预测 v5`` names one source twice. Keep the first boundary and let the
    # second alias enrich the same clause instead of creating a duplicate step.
    collapsed = []
    for hit in hits:
        name = NAMES[hit[0].lower()]
        if collapsed and collapsed[-1][0] == name:
            continue
        collapsed.append((name, hit))
    hits = [hit for _, hit in collapsed]
    if len(sources) == 1:
        text = SOURCE.sub("", q)
        if sources[0] == "forecast" and re.search(r"(?<![A-Za-z])v5(?![A-Za-z])", q, re.I):
            text = "v5 " + text
        return {sources[0]: text}
    # Two adjacent names share the subsequent business question.
    shared = any(not re.sub(r"[和与、及以及\s]", "", q[a.end():b.start()]) for a, b in zip(hits, hits[1:]))
    if shared:
        text = SOURCE.sub("", q)
        return {s: text for s in sources}
    parts = {}
    for i, hit in enumerate(hits):
        name = NAMES[hit[0].lower()]
        text = q[hit.end(): hits[i+1].start() if i+1 < len(hits) else len(q)].strip(" ，,、和与；;")
        if name in parts:
            need("同一数据源有多个子问题，请拆分为两轮问答。")
        parts[name] = text
    # When the same sentence explicitly asks for the registered pile total and
    # a district ranking, the shared ranking basis is present in the request.
    # Carry that stated metric into the Hive clause instead of asking for an
    # unspecified ranking metric or inventing one from dashboard state.
    if "hive" in parts and re.search(r"桩总数|充电桩数量|桩数", q) and re.search(r"区榜|各区|行政区.{0,6}(?:前|top)|(?:前|top)\d+.{0,6}区", parts["hive"], re.I):
        if not re.search(r"桩总数|充电桩数量|桩数", parts["hive"]):
            parts["hive"] = "桩数 " + parts["hive"]
    # A single explicit date applies to every source clause that omitted one.
    # This avoids silently comparing different session dates while preserving
    # independently stated dates in clauses that contain them.
    dates = re.findall(r"(?:(?:20\d{2})[-年/]\d{1,2}[-月/]\d{1,2}|\d{1,2}[-月/]\d{1,2})[日号]?", q)
    if len(set(dates)) == 1:
        day = dates[0]
        for name, text in list(parts.items()):
            if not re.search(r"(?:20\d{2}[-年/]\d{1,2}[-月/]\d{1,2}|\d{1,2}[-月/]\d{1,2})[日号]?", text):
                # Keep a punctuation boundary so a ranking count such as 前5
                # cannot fuse with the next month into the invalid date 59月.
                parts[name] = f"{text}，{day}"
    if "forecast" in parts and re.search(r"(?<![A-Za-z])v5(?![A-Za-z])", q, re.I):
        parts["forecast"] = "v5 " + parts["forecast"]
    return parts


def merge_comparison(results, slots):
    """Only Hive/HBase observations of the exact same scope can be subtracted."""
    if set(results) != {"hive", "hbase"}:
        need("跨源差值仅支持同日同范围的 Hive 与 HBase 快照对账，其他来源可分别展示。")
    a, b = slots["hive"], slots["hbase"]
    keys = ("dt", "slot", "metric", "street", "grid", "areas")
    if any(a[k] != b[k] for k in keys) or a.get("ranking") or b.get("ranking"):
        need("对账日期、地域、指标和时段必须完全一致。")
    left, right = results["hive"]["rows"], results["hbase"]["rows"]
    if len(left) != len(right) or not left or set(left[0]) != set(right[0]):
        raise QueryError("跨源返回的结果形状或记录数量不一致。")
    fields = list(left[0])
    value = fields[-1]
    ids = fields[:-1]
    index = {tuple(r[k] for k in ids): r for r in right}
    if len(index) != len(right):
        raise QueryError("跨源对账键不唯一。")
    rows = []
    for r in left:
        key = tuple(r[k] for k in ids)
        if key not in index:
            raise QueryError("跨源对账键未完全匹配。")
        x, y = r[value], index[key][value]
        if any(v is not None and (not isinstance(v, (int, float)) or isinstance(v, bool)) for v in (x, y)):
            raise QueryError("跨源对账指标不是数值。")
        rows.append({**{k: r[k] for k in ids}, "Hive": x, "HBase": y,
                     "差值": None if x is None or y is None else x-y,
                     "缺测一致": (x is None) == (y is None)})
    paired = [r for r in rows if r["差值"] is not None]
    null_mismatch = sum(not r["缺测一致"] for r in rows)
    maximum = max((abs(r["差值"]) for r in paired), default=None)
    metric = a.get("metric")
    if metric not in METRICS:
        need("请指定 Hive 与 HBase 要核对的指标。")
    unit = METRICS[metric].unit.strip()
    scope = a.get("street") or f"网格 {a['grid']}"
    prefix = f"{a['dt']} {scope}的{metric_name(metric)}"
    if not paired:
        return rows, prefix + "没有成对有效值，无法判断两个来源是否一致。"
    verdict = "全部一致" if not maximum and not null_mismatch and len(paired) == len(rows) else "存在差异或缺测"
    if len(rows) == 1:
        values = paired[0]
        detail = f"Hive 为 {values['Hive']:,.8g} {unit}，HBase 为 {values['HBase']:,.8g} {unit}"
    else:
        detail = f"共 {len(rows)} 个时段，{len(paired)} 个可比较，缺测状态不同的有 {null_mismatch} 个"
    gap_unit = "个百分点" if unit == "%" else unit
    return rows, f"{prefix}在 Hive 和 HBase 中{verdict}。{detail}，最大绝对差为 {maximum:,.8g} {gap_unit}。"


def curve_energy_check(question, sources):
    """Recognize Hive-ranked street to HBase curve integration requests."""
    q = question
    names_street_winner = bool(re.search(r"街镇|街道|街", q) and
                               re.search(r"第一|榜首|冠军|最高|top\s*1", q, re.I))
    has_curve_integration = bool(re.search(r"曲线|96\s*点|全天负荷", q) and
                                 re.search(r"反算|积分|核算|折算|计算日电量", q))
    requests_validation = bool(re.search(r"对账|核对|比较|对比|差多少|差值|是否一致|是否相同|核验", q))
    return set(sources) == {"hive", "hbase"} and names_street_winner and has_curve_integration and requests_validation


def ranked_street_curve_dependency(question, sources):
    """Recognize a Hive street winner referenced by a downstream HBase curve read."""
    if set(sources) != {"hive", "hbase"}:
        return False
    parts = source_questions(question, sources)
    hive_text, hbase_text = parts.get("hive", ""), parts.get("hbase", "")
    ranked_street = bool(re.search(r"街镇|街道|街", hive_text) and
                         re.search(r"第一|榜首|冠军|最高|top\s*1", hive_text, re.I))
    refers_to_winner = bool(re.search(
        r"它|其|该(?:街镇|街道|镇)|这个(?:街镇|街道|镇)|榜首(?:街镇|街道)|第一名(?:街镇|街道)", hbase_text))
    reads_curve = bool(re.search(r"曲线|96\s*点|全天负荷|分时负荷", hbase_text))
    return ranked_street and refers_to_winner and reads_curve


async def run_sources(q, context, state, agents, *, allow_model=True):
    sources = explicit_sources(q)
    # Source selection must come from the present request.
    if not sources or not set(sources).intersection({"hive", "hbase"}):
        return None
    if len(sources) > 5:
        raise QueryError("当前跨源执行器最多支持五类已注册数据源；未执行任何查询。请明确删减来源后重试。", "unsupported")
    questions, slots = source_questions(q, sources), {}
    curve_energy_comparison = curve_energy_check(q, sources)
    ranked_curve_dependency = ranked_street_curve_dependency(q, sources)
    for source in sources:
        text = questions[source]
        if source == "hbase" and ranked_curve_dependency:
            # The trailing Hive mention is a comparison reference, not an HBase
            # query token. Leaving it in the clause trips the generic resolver.
            text = re.sub(r"(?:跟|与|和)?\s*Hive\s*(?:比|比较|核对|对账)(?:差多少|差值|是否一致|是否相同)?", "", text, flags=re.I)
            text = re.sub(r"用?曲线反算日电量", "", text)
        if source == "realtime":
            text = "实时" + text
        elif source == "forecast":
            text = "预测" + text
        if len(sources) > 1:
            text = re.sub("对账|核对|是否一致|相减|差值|对比|比较", "", text)
        label = {"history":"MySQL", "hive":"Hive","hbase":"HBase","realtime":"实时","forecast":"预测"}[source]
        if source == "hbase" and ranked_curve_dependency:
            # This source's location is supplied by the preceding Hive rank.
            # Resolve only its date and initialize a bounded, not-yet-executable
            # slot. Validation is deferred until the Hive result is available.
            day = parse_date(q, None)[0]
            text = (f"{day} 全天96点充电负荷曲线" if day else
                    re.sub(r"(?:榜首|第一名?|排名第[一二三四五六七八九十\d]+名)?(?:街镇|街道|镇)|(?:该|这个)(?:街镇|街道|镇)|它", "", text))
            known = {"district": "上海市"}
            s = resolve(text + " 上海市", {}, {}, source=source)
        else:
            known = require_scope(text, source, label+" · ")
            s = resolve(text, {}, {}, source=source)
        s["confirmed_city"] = known.get("district") == "上海市"
        s["route"] = source
        if source in {"hive", "history"} and not s.get("metric"):
            need("请明确要查询的业务指标。")
        slots[source] = s
    if len(sources) == 1:
        steps = [SourceStep(id="s1", agent=sources[0], tool="read", depends_on=[])]
        method = "规则"
    else:
        steps, method = await plan_sources(q, sources, allow_model)
    if ranked_curve_dependency:
        hive_step = next(s for s in steps if s.agent == "hive")
        hbase_step = next(s for s in steps if s.agent == "hbase")
        hbase_step.depends_on = [hive_step.id]
    started, results, calls, sqls, events = time.perf_counter(), {}, [], [], []
    comparison = (len(sources) > 1 and not ranked_curve_dependency
                  and bool(re.search("对账|差值|相减|核对|一致|对比|比较", q)))
    status, error = "ok", None
    ranked_street = None
    curve_answer = None
    curve_rows = None
    for step in steps:
        events.append(dict(type="plan.step.started", step_id=step.id, agent=step.agent, tool=step.tool))
        try:
            if step.agent == "answer":
                # Shape and comparison validation happens before declaring completion.
                if curve_energy_comparison:
                    hive_result, hbase_result = results.get("hive"), results.get("hbase")
                    if not hive_result or not hbase_result or not ranked_street:
                        raise QueryError("街镇榜首依赖未完成，无法进行曲线对账。")
                    points = hbase_result["rows"]
                    slots_seen = [r.get("slot") for r in points]
                    if len(points) != 96 or sorted(slots_seen) != list(range(1, 97)):
                        raise QueryError("HBase 曲线必须包含 slot1–96 各一条记录，未返回不完整积分结果。")
                    values = [r.get("kW") for r in points]
                    if any(v is None for v in values):
                        raise QueryError("HBase 曲线存在缺测点，不能把不完整电量当成完整对账结果。")
                    energy = sum(values) * 0.25
                    hive_rows = hive_result["rows"]
                    if len(hive_rows) != 1:
                        raise QueryError("Hive 榜首未返回唯一街镇日电量。")
                    hive_value = next((v for k, v in hive_rows[0].items() if k != "jd_name" and isinstance(v, (int, float))), None)
                    if hive_value is None:
                        raise QueryError("Hive 榜首未返回可用于对账的日电量数值。")
                    delta = energy - hive_value
                    if abs(delta) < 0.0005:
                        delta = 0.0
                    curve_rows = [{"街镇": ranked_street["street"], "区": ranked_street["district"],
                                   "有效时段": 96, "HBase曲线积分(kWh)": round(energy, 3),
                                   "Hive日电量(kWh)": round(hive_value, 3), "差值(kWh)": round(delta, 3)}]
                    curve_answer = (f"Hive 日电量榜首为{ranked_street['district']}{ranked_street['street']}。"
                                    f"HBase 曲线包含 slot1–96 共 96 个唯一有效点，按 Σ(kW×0.25h) 积分为 {energy:,.3f} kWh；"
                                    f"Hive 日电量为 {hive_value:,.3f} kWh，HBase 积分减 Hive 为 {delta:,.3f} kWh。")
                elif comparison:
                    merged_rows, merged_answer = merge_comparison(results, slots)
            else:
                # M04 is an explicit dependency. Pass the actual Hive result into
                # HBase scope resolution only after the ranked read has completed.
                if step.agent == "hbase" and ranked_curve_dependency:
                    prior = results.get("hive")
                    if not prior or not prior.get("link", {}).get("street"):
                        raise QueryError("Hive 未能解析出街镇榜首，HBase 依赖未执行。")
                    street_name = prior["link"]["street"]
                    district_name = prior["link"].get("focus") or ""
                    if street_name not in STREETS:
                        raise QueryError("Hive 榜首街镇不在登记维表中，停止 HBase 查询。")
                    ranked_street = {"street": street_name, "district": district_name or STREETS[street_name].district}
                    slots["hbase"].update(street=street_name, areas=[ranked_street["district"]],
                                           rank_street=False, ranking=False, metric="charge_load", slot=0)
                    questions["hbase"] = f"{slots['hbase']['dt']} {ranked_street['district']}{street_name} 全天96点充电负荷曲线"
                gateway = Gateway()
                values = await agents[step.agent].query(gateway, questions[step.agent], slots[step.agent])
                rows, chart, answer, link = values
                calls.extend(gateway.calls)
                if gateway.sql:
                    sqls.append(gateway.sql)
                meta = gateway.calls[-1]["meta"] if gateway.calls else {}
                metric = slots[step.agent].get("metric")
                if metric in STATIC_ARCHIVE_METRICS:
                    gateway.insights.append(METRICS[metric].definition)
                results[step.agent] = dict(rows=rows, chart_type=chart, answer=answer, link=link, meta=meta,
                                           insights=gateway.insights, sql=gateway.sql)
                if gateway.definition:
                    results[step.agent]["definition"] = gateway.definition
            events.append(dict(type="plan.step.completed", step_id=step.id,
                               rows=len(results.get(step.agent, {}).get("rows", []))))
        except (QueryError, ClusterEmpty, ClusterUnavailable) as exc:
            status = "empty" if isinstance(exc, ClusterEmpty) else getattr(exc, "status", "unavailable")
            error = str(exc)
            events.append(dict(type="plan.step.failed", step_id=step.id, status=status))
            break
    plan = dict(method=method, steps=[{**s.model_dump(), "status": next(("failed" if e["type"].endswith("failed") else "completed" for e in reversed(events) if e["step_id"] == s.id and not e["type"].endswith("started")), "not_run")} for s in steps])
    provenance = [p for r in results.values() for p in r["meta"].get("provenance", [])]
    meta = dict(source=sources[0] if len(sources)==1 else "multi", source_mode="multi_source" if len(sources)>1 else "mysql_ads_snapshot",
                placeholder=False, status=status, read_only=True, provenance=provenance,
                sources=[dict(source=k, status=v["meta"].get("status"), source_mode=v["meta"].get("source_mode")) for k,v in results.items()])
    if len(sources) == 1 and results:
        meta.update(results[sources[0]]["meta"])
    warnings = ["Hive/HBase 为现有 ADS 导出的真实课程快照，未执行 ODS/DWD/DWS 全量重建。"]
    if any(r["meta"].get("status") == "stale" for r in results.values()):
        warnings.append("课程实时回放已断流，仅展示最后保存的窗口。")
    trace = dict(path=method+" → 受控数据源子智能体 → 口径核验", plan=plan, events=events, requests=calls,
                 sqls=sqls, read_only=True, tables=list(dict.fromkeys(p["table"] for p in provenance)),
                 query_ms=round((time.perf_counter()-started)*1000), row_count=0)
    base = dict(status=status, meta=meta, source=meta["source"], trace=trace, sql=sqls[0] if len(sqls)==1 else None,
                sqls=sqls, warnings=warnings, source_results=[])
    if error:
        return dict(**base, answer=error, conclusion=error, rows=[], chart_type="table", link=None, scope={})
    first = results[sources[0]]
    if len(sources) == 1:
        rows, chart, answer = first["rows"], first["chart_type"], first["answer"]
        state.update(slots=slots[sources[0]], source_preference=sources[0], last_intent=sources[0])
    elif curve_energy_comparison:
        rows, chart, answer = curve_rows or [], "table", curve_answer or "跨源曲线对账未完成。"
    elif comparison:
        rows, chart, answer = merged_rows, "table", merged_answer
    else:
        rows = [{"来源": name, "结论": result["answer"], "行数": len(result["rows"]), "状态": result["meta"].get("status", "ok")} for name,result in results.items()]
        chart, answer = "table", "。".join(r["answer"].rstrip("。") for r in results.values()) + "。"
    base["source_results"] = [{"source": name, **result} for name,result in results.items()]
    trace["row_count"] = len(rows)
    chosen = slots[sources[0]]
    base["insights"] = (["两个来源使用同一份课程汇总快照。"] if comparison else
                        list(dict.fromkeys(note for item in results.values() for note in item["insights"])))
    scope = dict(dt=chosen["dt"], district="、".join(chosen["areas"]) or ("上海市" if chosen["confirmed_city"] else None), street=chosen.get("street"),
                 street_id=chosen.get("street_id"), grid=chosen.get("grid"), slot=chosen.get("slot") or 0)
    return dict(**base, answer=answer, conclusion=answer, rows=rows, chart_type=chart, link=first["link"], scope=scope)
