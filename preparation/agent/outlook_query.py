"""Ground single-source outlook queries. No writes or LLM-generated numbers."""
import math
import re

if __package__:
    from .selection import selected, choice, label as model_label
else:
    from selection import selected, choice, label as model_label

if __package__:
    from .domain import LAST
    from .query_requirements import Missing
    from .resolver import DATE, RELATIVE, QueryError, geography, normalize, parse_date, parse_slot, window
else:
    from domain import LAST
    from query_requirements import Missing
    from resolver import DATE, RELATIVE, QueryError, geography, normalize, parse_date, parse_slot, window


RISK = r"预警|告警|风险|过载|排队|阈值|试算"
VEHICLES = r"充电车(?:辆)?|车辆数|车数|多少辆|几辆|预测车辆"
FOLLOW = r"同一|同样|该网格|这个网格|刚才|上次|换成|改成|调到|调整|调为|试算|那|呢|为什么|原因"
NEXT = r"下一(?:个)?(?:时段|窗口|步)|下个时段|接下来15分钟"
LABELS = {"normal": "正常", "overload": "过载", "queue": "排队", "missing": "缺失"}
REASONS = {"input_load_missing": "负荷输入缺测", "input_vehicle_missing": "充电车数输入缺测",
           "input_both_missing": "负荷与车数输入均缺测", "outside_replay_day": "超出回放日"}


def resolve_outlook(text, previous):
    """Leave ordinary historical, realtime, multi-source and H1 queries on their existing paths."""
    if not re.search(RISK + "|" + VEHICLES + "|原因|为什么|负荷|切换|[%％]|百分之", text):
        return None
    q = normalize(text)
    if re.search(r"实时|最新窗口|当前窗口|(?:最新|当前).*告警|Hive|HBase|MySQL|实测|实际值|历史|离线|误差|评估|WAPE|RMSE|MAE|排名|否则", q, re.I):
        return None
    follow = previous.get("outlook_origin") and re.search(FOLLOW, q)
    risk = re.search(RISK, q)
    vehicles = re.search(VEHICLES, q)
    trial = re.search(r"试算|%|阈值.{0,4}(?:调|改|设)|(?:调|改|设).{0,4}阈值", q)
    if not (risk or vehicles or (follow and (trial or re.search("负荷|原因|为什么", q)))):
        return None
    if not (follow or re.search(r"预测|未来|接下来|四步|下个时段|下一|v5|full82|course82", q, re.I)
            or (risk and re.search(r"\d+_\d+", q) and re.search(r"之后|后续|时段|slot", q, re.I))
            or (trial and re.search("排队|预警", q))):
        return None
    if re.search(r"full82|course82|实验版|v(?!5(?!\d))\d", q, re.I):
        raise QueryError("预测问数只支持正式 v5，未切换模型。", "unsupported")
    if re.search(r"保存|写入|生效|永久|持久|修改配置|更改配置", q):
        raise QueryError("问数只能只读试算排队阈值，不能保存或修改正式规则。", "unsupported")
    if re.search("车流|在线桩|空闲桩|负载率|日充电量|全天|按区|各区|电量排名|所有网格", q):
        raise QueryError("四步查询支持单格充电负荷、充电车辆和预警，或全市预警统计。", "unsupported")

    prev = previous if follow else {}
    day, _ = parse_date(q, prev.get("dt"))
    if not day or re.search(RELATIVE, q):
        raise Missing("date", "要查哪一天的预测？", f"{model_label()} 回放仅覆盖 2026-09-07。", [LAST])
    if day != LAST:
        raise QueryError(f"没有找到该日的{model_label()} 预测，回放仅覆盖 2026-09-07。", "empty")
    areas, street, grid, _ = geography(q, {}, prev)
    if areas or street:
        raise QueryError("预测预警仅支持指定网格或全市汇总，不能代替区街结果。", "unsupported")
    city = bool(re.search(r"全市|上海市", q))
    if grid and city and "全市" in q:
        raise Missing("location", "要查全市预警还是单个网格？", "两种范围需分别查询。")
    if grid:
        city = False
    if not grid and not city:
        grid = prev.get("grid")
        city = bool(prev.get("confirmed_city") and not grid)
    if city and (vehicles or not (risk or trial)):
        raise QueryError("全市只提供预警汇总，未来充电车辆数请指定一个网格。", "unsupported")
    if not (grid or city):
        raise Missing("grid", "要查询哪个网格？", "请提供网格编号。预警统计也可选择全市。",
                      ["全市"] if risk and not vehicles else [], "例如 100_119", {"dt": day})
    slot = parse_slot(DATE.sub(" ", q))
    if slot is None:
        slot = prev.get("slot")
    if slot is None:
        raise Missing("slot", "最后一个输入时段是哪个？", "预测从下一时段开始。slot0 表示前日最后一窗。",
                      (), "例如 slot72", {"dt": day, "grid": grid})
    if not prev and not selected.get() and not re.search(r"v5|正式模型|正式版", q, re.I):
        raise Missing("model", "要使用哪个预测模型？", "当前问数支持正式 v5。", ["正式模型v5"],
                      known={"dt": day, "slot": slot, "grid": grid})
    queue = None
    if trial:
        if ("过载" in q and "排队" not in q) or re.search(r"过载(?:率)?(?:的)?阈值|过载.{0,6}(?:改|调|设)|负荷阈值|p0", q, re.I):
            raise QueryError("过载阈值固定为 90%，仅允许对排队阈值做只读试算。", "unsupported")
        values = re.findall(r"(?<![\d.+-])(\d+(?:\.\d+)?)%", q)
        if len(values) != 1 or q.count("%") != 1 or not 0 < float(values[0]) <= 100:
            raise Missing("queue", "排队阈值试算使用多少百分比？", "请输入一个大于 0 且不超过 100 的百分数。",
                          (), "例如 95%", {"dt": day, "slot": slot, "grid": grid})
        queue = float(values[0]) / 100
    one = bool(re.search(NEXT, q)) or (prev.get("one_step", False) and not re.search("四步|4个?时段", q))
    return dict(route="forecast", intent="outlook_details", tool="alerts" if city else "outlook",
                dt=day, explicit_dt=True, areas=[], grid=grid, slot=slot, confirmed_city=city,
                metric=None, threshold=None, trial_queue=queue, one_step=one,
                outlook_origin=True, vehicles=bool(vehicles), risk=bool(risk))


def check(ok):
    if not ok:
        raise QueryError("预测存档的日期、发布号、网格、时段或阈值与请求不一致，未返回推测结果。")


def value(x):
    if x is None:
        return "缺测"
    return f"{x:,.2f}".rstrip("0").rstrip(".")


def explain(p, thresholds):
    parts = []
    for label, key, limit, flag, unit in (
        ("负荷", "pred_kw", "overload_kw", "overload", "kW"),
        ("充电车数", "pred_veh", "queue_vehicles", "queue", "辆"),
    ):
        x, cut = p[key], thresholds[limit]
        if x is None:
            check(p[flag] is None)
            continue
        check(math.isfinite(x) and p[flag] is (x > cut))
        left, right = value(x), value(cut)
        if left == right and x != cut:
            left, right = str(x), str(cut)
        op = ">" if p[flag] else "≤"
        parts.append(f"{label} {left} {op} {right} {unit}")
    if p.get("missing_reason"):
        parts.append(REASONS[p["missing_reason"]])
    return "，".join(parts)


async def fetch(api, s, queue=None):
    grid, origin = s["grid"], s["slot"]
    path = f"forecast/grids/{grid}/outlook" if grid else "forecast/alerts"
    params = dict(dt=s["dt"], slot=origin)
    if queue is not None:
        params.update(mode="trial", queue=queue)
    data = await api.read(path, **params)
    meta = api.calls[-1]["meta"]
    check(meta.get("release_id") and data["date"] == s["dt"] and data["slot"] == origin)
    t = data["thresholds"]
    active = t.get("official_queue", .8)
    check(0 < active <= 1 and (active == .8 or t.get("revision", 0) > 0))
    check(t["mode"] == params.get("mode", "official") and t["trial"] is (queue is not None)
          and t["overload"] == .9 and t["queue"] == params.get("queue", active))
    if grid:
        check(data["grid_id"] == grid and data["input_time_idx"] == 575 + origin and t["operator"] == ">")
        check(math.isclose(t["queue_vehicles"], t["queue"] * data["pile_cnt"])
              and math.isclose(t["overload_kw"], .9 * data["capacity_kw"]))
        points = data["points"]
    else:
        points = data["windows"]
        check(sum(p["count"] for p in points) == data["total"] == len(data["items"]))
    check(len(points) == 4)
    for h, p in enumerate(points, 1):
        target = origin + h
        check(p["horizon"] == h and p["slot"] == (None if grid and target > 96 else target))
        if target > 96:
            check(p["status"] == "missing" and p["level"] == "missing")
            if grid:
                check(p["missing_reason"] == "outside_replay_day")
        elif grid:
            check(p["target_time_idx"] == 575 + target)
            absent = int(p["pred_kw"] is None) + int(p["pred_veh"] is None)
            check(p["status"] == ("ok", "partial", "missing")[absent])
            check(p["level"] == ("overload" if p["overload"] else "queue" if p["queue"]
                                  else "missing" if absent else "normal"))
        else:
            check((p["status"] == "ok" or (choice()=="full82" and p["status"]=="partial" and p["incomplete"]>0)) and p["count"] == p["overload"] + p["queue"] - p["both"])
    return points, t, meta["release_id"]


def risk_label(p):
    if p.get("overload") and p.get("queue"):
        return "过载并排队"
    return LABELS[p["level"]]


async def answer_outlook(api, s):
    baseline, limits, release = await fetch(api, s)
    official = limits["queue"]
    revision = limits.get("revision", 0)
    points = baseline
    trial = s["trial_queue"]
    if trial is not None:
        points, limits, other = await fetch(api, s, trial)
        check(other == release and revision == limits.get("revision", 0)
              and official == limits.get("official_queue", .8))
    grid, slot = s["grid"], s["slot"]
    if slot == 96:
        raise QueryError("所有预测目标均超出当日回放范围，没有次日预测。", "empty")
    where = f"网格 {grid}" if grid else "上海全市"
    prefix = f"{s['dt']} {where}，{model_label()}，以" + (window(slot) if slot else "前日 23:45–24:00") + "为输入。"
    if trial is not None:
        prefix += f"排队阈值由 {official*100:g}% 试算至 {trial*100:g}%" + "，未保存。"
    elif not grid and revision:
        prefix += f"当前排队阈值为 {official*100:g}%。"
    if grid:
        prefix += f"过载阈值为额定容量的 90%，排队阈值为桩数的 {limits['queue']*100:g}%。"
    if s["one_step"]:
        points = points[:1]
    rows, lines = [], []
    total, old_total = 0, 0
    for p, old in zip(points, baseline):
        target = slot + p["horizon"]
        if target > 96:
            lines.append(f"第 {p['horizon']} 步超出回放日")
            continue
        if grid:
            reason = explain(p, limits)
            if p.get("reported_types") is not None and p["pred_veh"] is not None and p["reported_types"] < 6:
                reason += f"，车数仅含 {p['reported_types']}/6 类车型"
            label = risk_label(p)
            if p["status"] == "partial":
                label += "（数据不全）"
            row = {"slot": target, "预测负荷(kW)": p["pred_kw"], "预测充电车辆数(辆)": p["pred_veh"],
                   "预警": label, "原因": reason, "状态": p["status"]}
            if trial is not None:
                row["正式预警"] = risk_label(old)
                label = f"正式 {row['正式预警']} → 试算 {label}"
            lines.append(f"{window(target)} {label}，{reason}")
        else:
            row = {"slot": target, "预警条数": p["count"], "过载": p["overload"],
                   "排队": p["queue"], "双命中": p["both"]}
            if p.get("incomplete"):
                row["资料不全网格数"] = p["incomplete"]
            total += p["count"]
            old_total += old["count"]
            if trial is not None:
                row["正式条数"] = old["count"]
            lines.append(f"第{target}时段 {p['count']} 条")
        rows.append(row)
    if not grid:
        if any(p.get("incomplete") for p in points):
            prefix += "存在缺测，仅统计已命中的预警。"
        prefix += (f"正式 {old_total} 条，试算 {total} 条，变化 {total-old_total:+d} 条。"
                   if trial is not None else f"共 {total} 条预警。")
    elif s["vehicles"] and not s["risk"] and all(r["预测充电车辆数(辆)"] is None for r in rows):
        raise QueryError("所选时段的充电车辆预测均缺测，无法给出车数。", "empty")
    api.definition = (f"{model_label()} 同一起点预测，过载按负荷严格大于额定容量的 90%，"
                      f"排队按充电车数严格大于桩数的 {limits['queue']*100:g}%。按原值判断，双命中只计一条。")
    api.insights.append(api.definition)
    link = dict(dt=s["dt"], slot=slot+1)
    if grid:
        link["grid"] = grid
        link["metric"] = "charge_load"
    return rows, "table", prefix + "。".join(lines) + "。", link
