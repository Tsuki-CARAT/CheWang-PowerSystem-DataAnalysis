import test from "node:test";
import assert from "node:assert/strict";
import { describe } from "../src/answerData.js";

const local = (rows) =>
  describe({ rows, trace: { path: "本地规则查询 · DuckDB" } });
test("daily values include peak, lead and average without changing the source", () => {
  const rows = [
    { dt: "2026-09-03", kWh: 100 },
    { dt: "2026-09-01", kWh: 90 },
    { dt: "2026-09-02", kWh: 80 },
  ];
  const data = local(rows);
  assert.deepEqual(data.ranks, [1, 2, 3]);
  assert.match(data.lead, /09-03.*日充电量最高/);
  assert.match(data.highlight, /100\.00\s*kWh/);
  assert.match(data.analysis, /09-01.*10.00.*90.00.*11.11%/);
  assert.equal(data.values[1][1], "90.00");
  assert.equal(rows[1].kWh, 90);
});
test("load series exclude missing data and preserve zero and chronological order", () => {
  const data = local([
    { slot: 1, kW: 0 },
    { slot: 2, kW: null },
    { slot: 3, kW: 50 },
  ]);
  assert.equal(data.ranked, false);
  assert.deepEqual(data.values, [
    ["00:00", "0.00"],
    ["00:15", "—"],
    ["00:30", "50.00"],
  ]);
  assert.match(data.lead, /00:30.*峰值/);
  assert.match(data.analysis, /00:00.*50.00.*25.00.*1 条缺测/);
});
test("tied rankings, grid counts and unrecognized agent fields", () => {
  assert.deepEqual(
    local([
      { jd_name: "A", 桩数: 3 },
      { jd_name: "B", 桩数: 3 },
      { jd_name: "C", 桩数: 1 },
    ]).ranks,
    [1, 1, 3],
  );
  assert.match(local([{ 网格数: 0 }]).highlight, /0\s个/);
  assert.equal(
    describe({ rows: [{ test: 1 }], conclusion: "已有结论" }).analysis,
    "已有结论",
  );
});

test("summaries distinguish ties, incomplete readings and percentage points", () => {
  const tied = local([
    { xzq_name: "甲区", 负载率百分比: 3 },
    { xzq_name: "乙区", 负载率百分比: 3 },
    { xzq_name: "丙区", 负载率百分比: 1 },
  ]);
  assert.match(tied.lead, /甲区、乙区.*并列最高/);
  assert.match(tied.analysis, /2\.00\s*个百分点/);
  assert.match(
    local([
      { slot: 1, kW: null },
      { slot: 2, kW: 0 },
    ]).analysis,
    /1 条记录缺测/,
  );
  assert.match(local([{ slot: 1, kW: null }]).analysis, /没有有效读数/);
  assert.match(
    local([
      { slot: 1, kW: 0 },
      { slot: 2, kW: 0 },
    ]).analysis,
    /峰谷差为零/,
  );
});
test("local single values reflect the actual time and threshold", () => {
  const trace = {
    path: "本地规则查询 · DuckDB",
    params: ["2026-09-01", "杨浦区", 0.01],
  };
  const result = describe({
    trace,
    sql: "where load_ratio>?",
    rows: [{ 网格数: 23 }],
  });
  assert.match(result.lead, /杨浦区.*超过 1%/);
  assert.match(result.analysis, /等于 1%/);
  const grid = describe({
    trace,
    link: { slot: 72 },
    rows: [{ grid_id: 98765, kW: 21 }],
  });
  assert.match(grid.lead, /17:45.*网格 98765/);
  assert.match(grid.highlight, /21\.00\s*kW/);
});
