const labels = {
  normal: "正常",
  overload: "过载",
  queue: "排队",
  missing: "缺失",
};
const reasons = {
  input_load_missing: "负荷输入缺测",
  input_vehicle_missing: "车数输入缺测",
  input_both_missing: "负荷与车数输入均缺测",
  outside_replay_day: "超出回放日",
};
export function pointLabel(p) {
  return p.overload && p.queue ? "过载及排队" : labels[p.level] || "缺失";
}
export function pointReason(p) {
  const notes = [];
  if (p.overload) notes.push("负荷超过容量阈值");
  if (p.queue) notes.push("充电车数超过排队阈值");
  if (p.missing_reason)
    notes.push(reasons[p.missing_reason] || "预测数据不完整");
  if (!notes.length)
    notes.push(p.status === "ok" ? "两项均未超过阈值" : "数据不完整");
  if (p.reported_types != null && p.reported_types < 6 && p.pred_veh != null)
    notes.push("车数仅含 " + p.reported_types + "/6 类车型");
  return notes.join(" · ");
}
export function checkOutlook(data, grid, q) {
  const { meta: m, thresholds: t, points } = data,
    official = q.model === "v5";
  return (
    data.grid_id === grid &&
    data.date === q.dt &&
    data.slot === q.slot &&
    data.input_time_idx === 575 + q.slot &&
    typeof data.issued_at === "string" &&
    m?.source === "forecast_archive" &&
    m.placeholder === false &&
    m.source_mode ===
      (official ? "historical_replay" : "experimental_replay") &&
    m.model_version === (official ? "cpw-swin-v5" : "cpw-swin-full82-v1") &&
    !!m.release_id &&
    (!q.release_id || m.release_id === q.release_id) &&
    ["ok", "partial", "missing"].includes(m.status) &&
    t?.queue === q.queue &&
    t.overload === 0.9 &&
    t.mode === q.mode &&
    t.trial === (q.mode === "trial") &&
    t.operator === ">" &&
    Number.isFinite(t.overload_kw) &&
    Number.isFinite(t.queue_vehicles) &&
    Math.abs(t.overload_kw - t.overload * data.capacity_kw) < 1e-6 &&
    Math.abs(t.queue_vehicles - t.queue * data.pile_cnt) < 1e-6 &&
    Array.isArray(points) &&
    points.length === 4 &&
    points.every((p, i) => {
      const target = q.slot + i + 1;
      if (p.horizon !== i + 1 || !Object.hasOwn(labels, p.level)) return false;
      if (target > 96)
        return (
          p.slot === null &&
          p.status === "missing" &&
          p.level === "missing" &&
          p.pred_kw == null &&
          p.pred_veh == null &&
          p.missing_reason === "outside_replay_day"
        );
      if (
        ![p.pred_kw, p.pred_veh].every((x) => x === null || Number.isFinite(x))
      )
        return false;
      const n = Number(p.pred_kw == null) + Number(p.pred_veh == null);
      const level = p.overload
        ? "overload"
        : p.queue
          ? "queue"
          : n
            ? "missing"
            : "normal";
      return (
        p.slot === target &&
        p.target_time_idx === 575 + target &&
        p.level === level &&
        p.status === ["ok", "partial", "missing"][n] &&
        p.overload === (p.pred_kw == null ? null : p.pred_kw > t.overload_kw) &&
        p.queue === (p.pred_veh == null ? null : p.pred_veh > t.queue_vehicles)
      );
    })
  );
}
