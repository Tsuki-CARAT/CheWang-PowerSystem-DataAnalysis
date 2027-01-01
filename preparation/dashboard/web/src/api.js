export const last = "2026-09-07";
export const fmt = (n, d = 0) =>
  n == null || !Number.isFinite(+n)
    ? "—"
    : (+n).toLocaleString("zh-CN", {
        minimumFractionDigits: d,
        maximumFractionDigits: d,
      });
export const pct = (n, d = 2) => (n == null ? "—" : fmt(n * 100, d) + "%");
export const clock = (s) =>
  s
    ? String(Math.floor((s - 1) / 4)).padStart(2, "0") +
      ":" +
      String(((s - 1) % 4) * 15).padStart(2, "0")
    : "全天";
export const daily = {
  energy_kwh: ["日充电量", "kWh"],
  avg_load_kw: ["日均功率", "kW"],
  load_ratio: ["日均负载率", "%"],
  capacity_kw: ["额定容量", "kW"],
  pile_cnt: ["充电桩数", "根"],
  veh_avg: ["日均车流", "辆"],
};
export const instant = {
  charge_load: ["充电负荷", "kW"],
  load_ratio: ["当前负载率", "%"],
  station_load: ["台区负荷", "kW"],
  pv_gen: ["光伏出力", "kW"],
  veh: ["车流量", "辆"],
  chg: ["充电车辆", "辆"],
};
export async function api(path, params = {}, body, method = "POST") {
  const query = new URLSearchParams(
    Object.entries(params).filter(([, v]) => v != null && v !== ""),
  );
  const r = await fetch("/api/v1/" + path + (query.size ? "?" + query : ""), {
    signal: AbortSignal.timeout(path.startsWith("chat/") ? 15000 : 10000),
    ...(body
      ? {
          method,
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : {}),
  });
  if (!r.ok) {
    const error = new Error("数据不可用");
    error.status = r.status;
    throw error;
  }
  const res = await r.json(),
    d = res.data ?? res;
  if (
    [res.meta?.status, d.data_status, res.data_status].includes("unavailable")
  )
    throw Error(d.message || d.conclusion || "数据不可用");
  return { ...d, meta: res.meta || {} };
}
export function streamState(data, now) {
  if (!data?.last_update) return "等待数据";
  const t = new Date(data.last_update).getTime();
  return data.meta?.status === "stale" || !Number.isFinite(t) || now - t > 8000
    ? "断流"
    : "实时运行中";
}
export function forecastLevel(a, over, queue) {
  if (
    a.pred_kw != null &&
    a.capacity_kw != null &&
    a.pred_kw > a.capacity_kw * over
  )
    return "overload";
  if (
    a.pred_veh != null &&
    a.pile_cnt != null &&
    a.pred_veh > a.pile_cnt * queue
  )
    return "queue";
  if (a.pred_kw == null && a.pred_veh == null) return a.level || "missing";
  if (a.pred_kw == null || a.pred_veh == null) return "missing";
  return "normal";
}
export const pointList = (d) => d.points || d.items || [];
export function checkForecast(meta, selected, release) {
  const experiment = selected === "full82";
  if (
    meta?.model_version !==
      (experiment ? "cpw-swin-full82-v1" : "cpw-swin-v5") ||
    meta.source_mode !==
      (experiment ? "experimental_replay" : "historical_replay") ||
    meta.placeholder !== false ||
    !meta.release_id ||
    (release && meta.release_id !== release)
  )
    throw Error("预测模型或发布版本不一致");
}
export async function model(dt, selected = "v5") {
  const d = await api("forecast/series", {
    dt,
    date: dt,
    scope: "city",
    model: selected,
    horizon: 1,
  });
  if (
    selected === "full82" ||
    !(d.meta.placeholder || d.meta.source_mode === "fixture" || d.placeholder)
  )
    checkForecast(d.meta, selected);
  if (!pointList(d).length) throw Error("数据不可用");
  if (!d.metrics?.wape && d.metrics?.wape !== 0) {
    const scores = await api("forecast/metrics", {
      dt,
      date: dt,
      model: selected,
    });
    if (selected === "full82" || d.meta.release_id)
      checkForecast(scores.meta, selected, d.meta.release_id);
    d.metrics = scores.metrics || scores;
  }
  return {
    ...d,
    points: pointList(d),
    placeholder:
      d.meta.placeholder || d.meta.source_mode === "fixture" || d.placeholder,
  };
}
export function frameCache() {
  const cache = new Map();
  return (p) => {
    const k = JSON.stringify(p);
    if (!cache.has(k)) {
      if (cache.size >= 8) cache.delete(cache.keys().next().value);
      cache.set(
        k,
        api("heatmap", p)
          .then((d) => {
            if (
              p.source === "forecast" &&
              (p.model === "full82" || p.release_id)
            )
              checkForecast(d.meta, p.model, p.release_id);
            if (p.source === "realtime" && d.meta.source === "local_csv")
              throw Error("尚无实时点位");
            if (!d.points?.length) throw Error("地图数据不可用");
            return d.points.map((x) => ({
              ...x,
              id: x.id ?? x.grid_id,
              value: x.missing ? null : x.value,
            }));
          })
          .catch((e) => {
            cache.delete(k);
            throw e;
          }),
      );
    }
    return cache.get(k);
  };
}

export function dayScenes(loads) {
  const peak = Math.max(0, ...loads);
  if (!peak) return [];
  const windows = [
    ["夜谷", 0, 6, -1],
    ["早峰", 6, 11, 1],
    ["午谷", 11, 16, -1],
    ["晚峰", 16, 22, 1],
  ];
  return windows.flatMap(([name, a, b, sign], i) => {
    let slot = 0,
      v = null;
    for (let j = a * 4; j < b * 4; j++) {
      const value = loads[j];
      if (value != null && (v === null || value * sign > v * sign)) {
        slot = j + 1;
        v = value;
      }
    }
    return slot
      ? [
          {
            i,
            name,
            slot,
            v,
            peak,
            bounds: clock(a * 4 + 1) + "–" + clock(b * 4 + 1),
          },
        ]
      : [];
  });
}
