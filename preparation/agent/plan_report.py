"""Present the grounded plan separately from the evidence collected during execution."""
if __package__:
    from .domain import METRICS, STATIC_ARCHIVE_METRICS
    from .reporting import amount, difference, metric_name
    from .history import fmt, energy_text
    from .planning import TOOLS
    from .resolver import window
else:
    from domain import METRICS, STATIC_ARCHIVE_METRICS
    from reporting import amount, difference, metric_name
    from history import fmt, energy_text
    from planning import TOOLS
    from resolver import window


def describe_step(step, facts):
    metric = METRICS.get(step.args.metric)
    label = TOOLS[step.agent][step.tool]
    basis = "充电桩数量" if step.args.metric == "pile_count" else metric.title if metric else ""
    if step.agent == "answer":
        return {"summarize": "汇总各项查询结果", "peak": "从负荷曲线中找出峰值时段",
                "compare": "对比同一指标的结果", "reconcile": "核对同一窗口的实时与离线数据"}[step.tool]
    if facts.drill:
        if step.tool == "district_rank":
            return f"在上海市各区中按{basis}从高到低取第 1 名"
        if step.tool == "street_rank":
            population = "在上海市全部街镇中" if facts.city_streets else "在上一步选出的区内"
            return f"{population}，按{basis}取前 {facts.top} 个街镇"
        return f"读取街镇榜第 {facts.drill[2]} 名的全天 96 点充电负荷，找出峰值和时段"
    if step.tool == "read" and metric:
        label = "查询" + metric.title
    elif step.tool in ("district_rank", "street_rank"):
        label += f" · 按{basis}取前 {facts.top} 名"
    when = [step.args.dt, window(step.args.slot) if step.args.slot else None]
    return " · ".join(v for v in [*when, label] if v)


def section(step, data):
    slots = data.get("resolved", {})
    metric = METRICS.get(slots.get("metric"))
    title = TOOLS[step.agent][step.tool]
    if step.tool == "read" and metric:
        title = "负荷与峰值" if data["chart"] == "line" else metric.title
    if step.tool == "read" and slots.get("slot"):
        title += " · " + window(slots["slot"]).split("（")[0]
    if step.tool == "district_rank":
        title = "全市区排名"
    if step.tool == "street_rank":
        title = "区内街镇排名" if slots.get("areas") else "全市街镇排名"
    if step.tool == "week":
        area = "、".join(slots.get("areas", [])) or "上海市"
        title = f"{area}日充电量最高日"
    scope = dict(dt=slots.get("dt"), district="、".join(slots.get("areas", [])),
                 street=slots.get("street"), grid=slots.get("grid"), slot=slots.get("slot"),
                 date_range=slots.get("date_range"))
    # Device archive metrics share one table across dates. The date can still
    # scope a dependent daily-energy or load read, but it must not be attached
    # to the device-count result shown to the user.
    if slots.get("metric") in STATIC_ARCHIVE_METRICS and not slots.get("week"):
        scope["dt"] = None
    if step.agent == "realtime" and data.get("link"):
        scope.update(dt=data["link"].get("dt"), slot=data["link"].get("slot"))
    if slots.get("confirmed_city") and not any(scope.get(k) for k in ("district","grid","street")):
        scope["district"] = "上海市"
    return dict(data, step_id=step.id, title=title, chart_type=data["chart"],
                source=step.agent, scope=scope, metric_title=metric.title if metric else None)


def drill_insights(facts, sections):
    _, metric, position = facts.drill
    item = METRICS[metric]
    streets = sections[1]["rows"]
    district = sections[1]["scope"]["district"]
    notes = []
    if len(streets) > 1:
        first, second = streets[:2]
        gap = first[item.label] - second[item.label]
        unit = " 个百分点" if item.unit == "%" else item.unit
        if gap:
            gap_text = energy_text(gap) if metric == "energy_kwh" else fmt(gap)
            notes.append(f"在{district}，{first['jd_name']}的{item.title}比第二名{second['jd_name']}多 {gap_text}{unit}。")
        else:
            notes.append(f"{first['jd_name']}与{second['jd_name']}的{item.title}相同，列表按街镇名称排序。")
    if position:
        chosen = streets[position-1]
        name = chosen["jd_name"]
        series = sections[2]["rows"]
        valid = [r for r in series if r["kW"] is not None]
        if len(valid) < len(series):
            notes.append(f"{name}有 {len(series)-len(valid)} 个时段缺测，峰值只按有效时段计算。")
        elif metric == "energy_kwh":
            energy = sum(r["kW"] for r in valid) * 0.25
            delta = abs(energy - chosen[item.label])
            check = ("与街镇榜的日充电量一致" if energy_text(energy) == energy_text(chosen[item.label])
                     else f"与街镇榜的日充电量相差 {delta:,.6f} kWh")
            notes.append(f"{name}的 {len(valid)} 个负荷值分别乘以 0.25 小时再相加，得到 {energy_text(energy)} kWh，{check}。")
        else:
            notes.append(f"曲线对应{district}{item.title}排名第 {position} 的{name}，峰值按该街镇全天负荷计算。")
    if not notes:
        notes.append(f"街镇排名比较{district}内的街镇，排序依据为{item.title}。")
    return notes


def historical_report(facts, sections, final):
    # Preserve the table or curve's original schema. Independent metrics must
    # never be concatenated into rows with incompatible columns.
    parts = []
    insights = []
    if facts.drill:
        district = sections[0]
        position = facts.drill[2]
        day = facts.dates[0]
        for item in sections:
            item["answer"] = item["answer"].removeprefix(day + " ")
        if district["resolved"].get("metric") not in STATIC_ARCHIVE_METRICS:
            district["answer"] = f"{day}，" + district["answer"]
        if position:
            curve = sections[2]
            curve["answer"] = f"街镇榜第 {position} 名" + curve["answer"]
        insights = drill_insights(facts, sections)
    elif final["tool"] == "compare" and len(sections) == 2:
        left, right = sections
        key = left["resolved"]["metric"]
        metric = METRICS[key]
        def period(part):
            scope = part["scope"]
            return scope["dt"] + (" " + window(scope["slot"]) if scope["slot"] else "")
        if all(len(x["rows"]) == 1 and metric.label in x["rows"][0] for x in sections):
            a, b = [x["rows"][0][metric.label] for x in sections]
            delta = difference(a,b)
            higher, lower = (left, right) if a > b else (right, left)
            insights.append(f"{period(higher)} 的{metric_name(key)}比 {period(lower)} 高 {amount(key,delta,gap=True)}。"
                            if delta else f"两个查询时段的{metric_name(key)}相同。")
            for part in sections:
                part["title"] = window(part["scope"]["slot"]) if part["scope"]["slot"] else part["scope"]["dt"]
    elif len(sections) == 2 and sections[0]["tool"] == "district_rank" and len(sections[1]["resolved"]["areas"]) == 2:
        first = sections[0]["rows"][0]["xzq_name"]
        higher = sections[1]["rows"][0]["xzq_name"]
        metric = METRICS[sections[1]["resolved"]["metric"]]
        if first != higher and sections[1]["rows"][0][metric.label] != sections[1]["rows"][1][metric.label]:
            insights.append(f"{first}在区榜上排名第一，但本次对比中{higher}的{metric.title}更高。")
    if not facts.drill and not insights:
        insights.extend(note for part in sections for note in part.get("insights", []))
    for part in sections:
        metric = part["resolved"].get("metric")
        if metric in STATIC_ARCHIVE_METRICS:
            insights.append(METRICS[metric].definition)
    insights = list(dict.fromkeys(insights))
    if len({s["title"] for s in sections}) < len(sections):
        for part in sections:
            if part["scope"].get("dt"):
                part["title"] = part["scope"]["dt"] + " · " + part["title"]
    for part in sections:
        parts.append(dict(step_id=part["step_id"], title=part["title"], text=part["answer"]))
    target = sections[-1]
    result = dict(target, source_results=sections, answer_parts=parts, insights=insights,
                  answer="\n".join(part["text"] for part in parts), result_step_id=target["step_id"])
    if not facts.tools and final["tool"] == "summarize":
        result.update(rows=[{"查询项": p["title"], "结果": p["text"]} for p in parts],
                      chart="table", sql=None, link=None, result_step_id=None)
    if final["tool"] == "compare":
        result.update(rows=final["rows"], chart=final["chart"], sql=None, link=None, result_step_id=None)
        if insights:
            result["answer"] += "\n" + " ".join(insights)
    if facts.requested_total or facts.compound_mode:
        result.update(rows=[{"查询项": part["title"], "结果": part["text"]} for part in parts],
                      chart="table", sql=None, link=None, result_step_id=None)
    return result
