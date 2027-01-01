import test from "node:test";
import assert from "node:assert/strict";
import { ringHit } from "../src/night.js";
import {
  dayScenes,
  clock,
  forecastLevel,
  streamState,
  pct,
} from "../src/api.js";
test("slot and outage boundaries", () =>
  assert.deepEqual([0, 1, 69, 72, 73, 80, 96].map(clock), [
    "全天",
    "00:00",
    "17:00",
    "17:45",
    "18:00",
    "19:45",
    "23:45",
  ]));
test("zero and missing have different labels", () => {
  assert.equal(pct(0), "0.00%");
  assert.equal(pct(null), "—");
});
test("8 s stream boundary and recovery", () => {
  const d = { last_update: new Date(10000).toISOString() };
  assert.equal(streamState(null, 0), "等待数据");
  assert.equal(streamState(d, 18000), "实时运行中");
  assert.equal(streamState(d, 18001), "断流");
  assert.equal(
    streamState({ ...d, last_update: new Date(18001).toISOString() }, 18002),
    "实时运行中",
  );
});
test("strict overload and queue rules", () => {
  const level = (kw, veh, over = 0.9, queue = 0.8) =>
    forecastLevel(
      { pred_kw: kw, capacity_kw: 100, pred_veh: veh, pile_cnt: 10 },
      over,
      queue,
    );
  assert.equal(level(90, 8), "normal");
  assert.equal(level(90.01, 8), "overload");
  assert.equal(level(90, 8.1), "queue");
  assert.equal(level(90, 8, 0.89), "overload");
  assert.equal(level(90, 8, 0.9, 0.79), "queue");
  assert.equal(level(null, null), "missing");
});

test("day scenes ignore missing readings and do not turn null into a minimum", () => {
  const a = Array(96).fill(null);
  a[4] = 2;
  a[8] = 0;
  a[29] = 4;
  a[30] = 5;
  a[71] = 10;
  assert.deepEqual(
    dayScenes(a).map((s) => s.slot),
    [9, 31, 72],
  );
  assert.deepEqual(dayScenes([]), []);
});
test("clockwise perimeter maps all 96 bins into the correct slot", () => {
  const a = Array(96).fill(20);
  for (let i = 0; i < 96; i++) {
    const phi = ((i + 0.5) * Math.PI) / 48;
    const tick = ringHit(
      505 + 394 * Math.sin(phi),
      516 - 407 * Math.cos(phi),
      1000,
      1000,
      a,
    );
    assert.equal(tick.slot, i + 1);
  }
  assert.equal(ringHit(505, 516, 1000, 1000, a), undefined);
});

import { readFileSync } from "node:fs";
import { checkOutlook, pointLabel, pointReason } from "../src/outlook.js";

const examples = JSON.parse(
  readFileSync(
    new URL(
      "../../../../implementation/history-api/evidence/outlook-examples-17.8.json",
      import.meta.url,
    ),
    "utf8",
  ).replace(/^\uFEFF/, ""),
);
function sample(id) {
  const { data, meta } = structuredClone(examples[id]);
  return { ...data, meta };
}
const params = (model = "v5", slot = 72) => ({
  model,
  slot,
  dt: "2026-09-07",
  mode: "official",
  queue: 0.8,
});
test("all saved outlook responses match their date, model, thresholds and four target slots", () => {
  for (const id of Object.keys(examples)) {
    const [model, grid, slot] = id.split("-");
    assert.equal(
      checkOutlook(sample(id), grid, params(model, +slot)),
      true,
      id,
    );
  }
});
test("a different grid, version, origin, source or trial cannot replace current outlook", () => {
  const data = sample("v5-100_119-72");
  assert.ok(!checkOutlook(data, "103_132", params()));
  for (const change of [
    { release_id: "old" },
    { slot: 73 },
    { model: "full82" },
    { mode: "trial", queue: 0.95 },
  ])
    assert.ok(!checkOutlook(data, "100_119", { ...params(), ...change }));
  data.meta.placeholder = true;
  assert.ok(!checkOutlook(data, "100_119", params()));
});
test("partial charging counts and missing load must remain explicit", () => {
  const { points } = sample("full82-100_134-72");
  assert.equal(pointLabel(points[0]), "缺失");
  assert.match(pointReason(points[0]), /负荷输入缺测/);
  assert.match(pointReason(points[0]), /4\/6/);
  assert.equal(pointLabel(points[2]), "排队");
  assert.match(pointReason(points[2]), /排队阈值/);
  assert.equal(
    forecastLevel({ pred_veh: 3, pile_cnt: 10, pred_kw: null }, 0.9, 0.8),
    "missing",
  );
});
test("day-end windows never show zero as a next-day prediction", () => {
  const { points } = sample("v5-100_119-95");
  assert.equal(points[0].slot, 96);
  assert.ok(
    points
      .slice(1)
      .every((p) => pointReason(p) === "超出回放日" && p.pred_kw === null),
  );
});
test("double alarms report both reasons and are labelled together", () => {
  const p = { overload: true, queue: true, status: "ok", level: "overload" };
  assert.equal(pointLabel(p), "过载及排队");
  assert.match(pointReason(p), /容量阈值.*排队阈值/);
});
