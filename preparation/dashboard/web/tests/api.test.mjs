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
