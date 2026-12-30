import { clock, fmt, pct } from "./api.js";

const labels = {
  dt: "日期",
  xzq_name: "行政区",
  jd_name: "街道",
  grid_id: "网格编号",
  slot: "时段",
  kWh: "日充电量",
  kW: "充电负荷",
  负载率百分比: "负载率",
  桩数: "充电桩数量",
  正常桩数: "正常充电桩数量",
  rule_id: "告警规则",
  level: "级别",
  metric_value: "指标值",
  threshold: "阈值",
  pile_cnt: "登记桩数（根）",
  energy_kwh: "日充电量（kWh）",
  avg_load_kw: "日均负荷（kW）",
  capacity_kw: "额定容量（kW）",
  load_ratio: "负载率（比值）",
};
const units = {
  kW: "kW",
  kWh: "kWh",
  桩数: "根",
  正常桩数: "根",
  告警数: "条",
  站点数: "个",
  负载率百分比: "%",
  网格数: "个",
  有桩网格: "个",
};
function display(key, v) {
  if (v == null) return "—";
  if (key === "slot" && Number.isInteger(v) && v >= 1 && v <= 96)
    return clock(v);
  if (typeof v !== "number" || key === "grid_id") return String(v);
  return fmt(
    v,
    ["kW", "kWh", "负载率百分比"].includes(key)
      ? 2
      : Number.isInteger(v)
        ? 0
        : 2,
  );
}
export function resultMarker(turn) {
  const rows = turn?.rows;
  if (turn?.chart_type !== "line" || !rows?.length || !turn.link) return null;
  const daily = !!(rows[0].dt && turn.link.dt && turn.scope?.date_range);
  const key = daily ? "kWh" : "kW";
  const values = rows.map(r => r[key]).filter(Number.isFinite);
  if (!values.length) return null;
  if (daily) {
    const index = rows.findIndex(r => r.dt === turn.link.dt);
    const value = rows[index]?.kWh;
    if (value === Math.max(...values)) return { index, label: "最高" };
    if (value === Math.min(...values)) return { index, label: "最低" };
    return null;
  }
  // A forecast link can reference the first target rather than a peak.
  if (turn.source === "forecast" || turn.source === "forecast_archive" ||
      turn.trace?.path?.endsWith("forecast") || !turn.link.slot) return null;
  const index = rows.findIndex(r => r.slot === turn.link.slot);
  return rows[index]?.kW === Math.max(...values) ? { index, label: "峰值" } : null;
}

export function describe(t) {
  const rows = t.rows || [];
  if (!rows.length) return { analysis: t.conclusion };
  const historical =
    t.source === "mysql" ||
    t.meta?.source_mode?.includes("historical") ||
    t.trace?.path?.includes("本地规则查询") ||
    /规则\s*→\s*history/i.test(t.trace?.path || "");
  const keys = Object.keys(rows[0]);
  const id = keys[0],
    key = keys.at(-1);
  const name = (k) =>
    k === "kW" && (t.trace?.path?.endsWith("forecast") || t.source === "forecast" || t.source === "forecast_archive")
      ? "预测负荷"
      : k === "kW" && t.metric_title
      ? t.metric_title
      : k === "kW" && (t.sql?.includes("capacity_kw") || t.q?.includes("容量"))
        ? "额定容量"
        : labels[k] || k;
  const columns = keys.map((k) => ({
    key: k,
    title: name(k) + (units[k] ? "（" + units[k] + "）" : ""),
    numeric: rows.some((row) => typeof row[k] === "number") && k !== "slot",
  }));
  const values = rows.map((row) =>
    keys.map((k) =>
      ((k === "kWh" && (id === "jd_name" || t.schema_version === "chat.v1" || t.step_id)) ||
        /^(WAPE|RMSE|MAE|预测|实测|差值)\(/.test(k)) && Number.isFinite(row[k])
        ? row[k].toLocaleString("zh-CN", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 4,
          })
        : display(k, row[k]),
    ),
  );
  const model = {
    columns,
    values,
    ranked: false,
    lead: `本次查询返回 ${rows.length} 行数据，包含${columns.map((c) => c.title).join("、")}。`,
    analysis: t.conclusion || "本次查询没有附带分析结论。",
  };
  // The backend has the complete question, supplements and calculation basis.
  // Keep the shape-based narrator below only for old local conversation records.
  if (t.schema_version === "chat.v1" && (t.conclusion || t.answer)) {
    model.lead = t.conclusion || t.answer;
    model.analysis = "";
    model.ranked = t.chart_type === "bar_horizontal" && ["xzq_name", "jd_name"].includes(id);
    if (model.ranked) model.ranks = rows.map((_, i) => i + 1);
    return model;
  }
  if (!units[key] || keys.length > 2 || !historical) return model;
  const usable = rows.filter((row) => Number.isFinite(row[key]));
  if (!usable.length) {
    model.analysis = "当前范围内没有有效读数，无法计算均值或比较高低。";
    return model;
  }
  const number = (v, unit = units[key]) =>
    display(key, v) + (unit === "%" ? "" : " ") + unit;
  const metric = name(key);
  const label = (r) => (id === "grid_id" ? "网格 " : "") + display(id, r[id]);
  const params = t.trace?.params || [];
  const area =
    t.scope?.street ||
    t.scope?.district ||
    t.scope?.grid ||
    params
      .filter((v) => typeof v === "string" && v.endsWith("区"))
      .join("、") ||
    "";
  const time = t.link?.slot ? clock(t.link.slot) : "";
  if (rows.length === 1) {
    const row = rows[0];
    if (["xzq_name", "jd_name"].includes(id) && t.conclusion) {
      model.lead = t.conclusion;
      model.analysis =
        "按" +
        metric +
        "从高到低排序，表中只显示排名第一的" +
        (id === "jd_name" ? "街镇" : "区") +
        "。";
      return model;
    }
    model.highlight = number(row[key]);
    const threshold = params.at(-1);
    if (
      key === "网格数" &&
      Number.isFinite(threshold) &&
      t.sql?.includes("load_ratio>")
    ) {
      const limit = (threshold * 100).toLocaleString("zh-CN", {
        maximumSignificantDigits: 12,
      });
      model.lead = `${area}负载率超过 ${limit}% 的网格共有 `;
      model.analysis = `按网格统计，负载率恰好等于 ${limit}% 或缺少读数的网格均未计入。`;
    } else if (id === "grid_id" && key === "kW") {
      model.lead =
        `${time} ${area}充电负荷最高的是${label(row)}，负荷为 `.trimStart();
      model.analysis =
        "该值是所选时段内单个网格的最高负荷。要判断它是否也是全天峰值，还需比较其他时段。";
    } else {
      const subject = keys.length === 2 ? label(row) : area;
      const instant = key === "kW" && metric === "充电负荷" && time;
      model.lead = `${subject}${instant ? " " + time : ""}的${metric}为 `;
      model.analysis =
        {
          负载率百分比:
            "负载率按平均负荷合计除以额定容量合计计算，容量较大的网格对结果影响更大。",
          有桩网格:
            "每个有充电桩的网格只计一次，同一网格内增加充电桩不会改变这一数量。",
          桩数: "该数量统计范围内的全部充电桩。要判断充电设施的覆盖情况，还需结合有桩网格数。",
          kWh: "该值是所选日期内的累计充电量。要判断用电高峰出现的时间，还需查看分时负荷曲线。",
          kW: instant
            ? "该值是所选时段各网格的充电负荷之和。判断全天峰值还需比较其他时段。"
            : "额定容量反映设备的供电能力，实际使用程度可结合负载率判断。",
        }[key] || model.analysis;
    }
    return model;
  }
  if (keys.length !== 2) return model;
  if (usable.length === 1) {
    model.lead = `只有${label(usable[0])}的读数有效，${metric}为 `;
    model.highlight = number(usable[0][key]);
    model.analysis = `其余 ${rows.length - 1} 条记录缺测，无法比较高低。`;
    return model;
  }
  const ordered = [...usable].sort((a, b) => b[key] - a[key]);
  const high = ordered[0],
    low = ordered.at(-1),
    second = ordered[1];
  const avg = usable.reduce((total, r) => total + r[key], 0) / usable.length;
  const difference = (a, b) =>
    number(a[key] - b[key], units[key] === "%" ? "个百分点" : units[key]);
  const ranked =
    rows.every((row, i) => row === ordered[i]) &&
    id !== "slot" &&
    !(id === "dt" && t.scope?.date_range);
  model.ranked = ranked;
  if (ranked) {
    let rank = 1;
    model.ranks = rows.map((r, i) => {
      if (i > 0 && rows[i - 1][key] !== r[key]) rank = i + 1;
      return rank;
    });
  }
  const count = usable.length;
  const tied = ordered.filter((r) => r[key] === high[key]);
  const peak =
    tied.slice(0, 2).map(label).join("、") +
    (tied.length > 2 ? `等 ${tied.length} 项` : "");
  const daily = id === "dt" && key === "kWh";
  if (daily && t.scope?.date_range && t.conclusion) {
    // The user's choice (highest, lowest or just a series) belongs to this turn.
    model.lead = t.conclusion;
    model.analysis =
      count +
      " 天日均充电量为 " +
      number(avg) +
      "，最高与最低相差 " +
      difference(high, low) +
      "。";
    return model;
  }
  model.highlight = number(high[key]);
  if (high[key] === low[key]) {
    model.lead = `${count} 条有效记录的${metric}均为 `;
    model.analysis =
      id === "slot"
        ? "各时段读数一致，峰谷差为零，没有明显的负荷高峰。"
        : "所有有效读数相同，没有单独领先的一项。";
  } else if (id === "slot") {
    model.lead = `${area}的${metric}在 ${peak} 达到峰值，为 `;
    model.analysis = `${label(low)} 的负荷最低，为 ${number(low[key])}，峰谷差为 ${difference(high, low)}。${count} 个有效时段的平均负荷为 ${number(avg)}。`;
  } else {
    const tie = tied.length > 1;
    model.lead = `${peak}${daily ? " " : ""}的${metric}${tie ? "并列最高，均" : "最高，"}为 `;
    const mean = daily
      ? `${count} 天日均充电量为 ${number(avg)}`
      : `表中 ${count} ${id === "jd_name" ? "个街道" : id === "xzq_name" ? "个行政区" : "项"}的平均值为 ${number(avg)}`;
    const gap = second[key] > 0 ? (high[key] - second[key]) / second[key] : 0;
    const margin = gap >= 0.00005 && gap < 0.01 ? `，仅领先 ${pct(gap)}` : "";
    const comparison = tie
      ? `最高值与最低值相差 ${difference(high, low)}`
      : daily
        ? `当天比排名第二的 ${label(second)} 多 ${difference(high, second)}${margin}`
        : `${label(high)}比第二名${label(second)}高 ${difference(high, second)}${margin}`;
    const above =
      avg > 0 && (high[key] - avg) / avg >= 0.00005
        ? `，${tie ? "最高值" : daily ? "当天" : "第一名"}高出 ${pct((high[key] - avg) / avg)}`
        : "";
    model.analysis = `${comparison}。${mean}${above}。`;
  }
  if (
    ["jd_name", "xzq_name"].includes(id) &&
    t.conclusion &&
    t.chart_type === "bar_horizontal"
  ) {
    model.lead = t.conclusion;
    model.highlight = null;
  }
  if (usable.length !== rows.length)
    model.analysis +=
      "计算时已排除 " + (rows.length - usable.length) + " 条缺测记录。";
  return model;
}
