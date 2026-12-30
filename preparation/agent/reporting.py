"""Answer the question from returned observations, independently of chart selection."""
import re
from decimal import Decimal

if __package__:
    from .domain import METRICS
    from .resolver import window
else:
    from domain import METRICS
    from resolver import window


def fmt(value):
    return "缺测" if value is None else f"{value:,.2f}".rstrip("0").rstrip(".")


def energy_text(value):
    # 0.01 kW × 0.25 h. Preserve small differences even for near-tied results.
    text = f"{value:,.4f}"
    return text[:-2] + text[-2:].rstrip("0")


def difference(a, b):
    return abs(Decimal(str(a)) - Decimal(str(b)))


def amount(metric, value, *, gap=False):
    unit = METRICS[metric].unit.strip()
    if gap and unit == "%":
        unit = "个百分点"
    text = energy_text(value) if metric == "energy_kwh" else fmt(value)
    if value and text in ("0", "0.00"):
        text = f"{value:,.8g}"
    return text + ("" if unit == "%" else " ") + unit


def metric_name(metric):
    return {"pile_count": "充电桩数量", "normal_pile_count": "正常充电桩数量",
            "station_cnt": "充电站数量"}.get(metric, METRICS[metric].title)


def comparative(metric):
    return "多" if METRICS[metric].unit.strip() in {"根", "个", "kWh"} else "高"


def compare_areas(prefix, metric, rows):
    key = METRICS[metric].label
    first, second = sorted(rows, key=lambda row: row[key], reverse=True)
    a, b = first["xzq_name"], second["xzq_name"]
    delta = difference(first[key], second[key])
    label = metric_name(metric)
    prefix = (prefix + "，") if prefix else ""
    if not delta:
        return f"{prefix}{a}和{b}的{label}相同，均为 {amount(metric, first[key])}。"
    return (f"{prefix}{a}的{label}为 {amount(metric, first[key])}，"
            f"{b}为 {amount(metric, second[key])}。{a}比{b}{comparative(metric)} {amount(metric, delta, gap=True)}。")


def rank_note(metric, rows, key):
    if len(rows) < 2:
        return None
    label = METRICS[metric].label
    first, second = rows[:2]
    gap = difference(first[label], second[label])
    if not gap:
        names = "、".join(r[key] for r in rows if r[label] == first[label])
        return f"返回的名单中，{names}的{metric_name(metric)}并列最高，均为 {amount(metric, first[label])}。"
    return (f"{first[key]}的{metric_name(metric)}比第二名{second[key]}{comparative(metric)} "
            f"{amount(metric, gap, gap=True)}。")


def daily_energy(q, area, rows, notes):
    first, last = rows[0], rows[-1]
    period = f"{first['dt']} 至 {last['dt']}"
    summaries, winners = [], []
    for pattern, label, reverse in (("最高|最大|最多", "高", True), ("最低|最小|最少", "低", False)):
        if not re.search(pattern, q):
            continue
        ordered = sorted(rows, key=lambda r: r["kWh"], reverse=reverse)
        value = ordered[0]["kWh"]
        tied = [r["dt"] for r in ordered if r["kWh"] == value]
        winners.extend(tied)
        dates = "、".join(tied)
        if len(tied) == len(rows):
            return f"{period}，{area}这 {len(rows)} 天的日充电量相同，每天均为 {amount('energy_kwh',value)}，没有唯一的极值日。", None
        if len(tied) > 1:
            summaries.append(f"{dates} 并列最{label}，均为 {amount('energy_kwh', value)}")
        else:
            summaries.append(f"最{label}的是 {dates}，为 {amount('energy_kwh', value)}")
        other = ordered[len(tied)]["kWh"]
        next_dates = "、".join(r["dt"] for r in ordered if r["kWh"] == other)
        position = "第二" + label if len(tied) == 1 else "下一档"
        delta = difference(value, other)
        notes.append(f"{dates} 比日充电量{position}的 {next_dates}（{amount('energy_kwh',other)}）"
                     f"{'多' if reverse else '少'} {amount('energy_kwh',delta)}。")
    if summaries:
        return f"{period}，{area}日充电量" + "，".join(summaries) + "。", winners[0] if len(winners) == 1 else None
    total = sum(Decimal(str(r["kWh"])) for r in rows)
    delta = difference(first["kWh"], last["kWh"])
    direction = "增加" if last["kWh"] > first["kWh"] else "减少"
    change = f"{direction}了 {amount('energy_kwh',delta)}" if delta else "没有变化"
    notes.append(f"{last['dt']} 的充电量与 {first['dt']} 相比{change}。")
    return f"{period}，{area}这 {len(rows)} 天共充电 {amount('energy_kwh',total)}，每天的电量见下表。", None


def curve_note(rows):
    valid = [r for r in rows if r.get("kW") is not None]
    if len(valid) < 2:
        return None
    peak = max(valid, key=lambda r: r["kW"])
    bottom = min(valid, key=lambda r: r["kW"])
    gap = difference(peak["kW"], bottom["kW"])
    if not gap:
        return f"{len(valid)} 个有效时段的负荷相同，没有唯一的峰值时段。"
    return (f"有效时段中，{window(bottom['slot'])}的负荷最低，为 {amount('charge_load', bottom['kW'])}。"
            f"峰值比它高 {amount('charge_load', gap)}。")
