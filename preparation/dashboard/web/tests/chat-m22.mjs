import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const browser = await chromium.launch({ channel: "msedge", headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(20000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("http://127.0.0.1:8197/chat");
  await page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); });
  await page.reload();
  const input = page.getByLabel("输入问题");
  const response = page.waitForResponse((r) => r.url().endsWith("/ask"));
  await input.fill("9月7日查 MySQL 桩总数、Hive 区榜前五、HBase 桃浦镇曲线、实时最新告警、预测模型版本");
  await input.press("Enter");
  const result = await (await response).json();
  console.log("M22", result.status, result.answer, result.trace?.plan?.steps?.map((s) => [s.agent, s.status]));
  assert.equal(result.status, "ok", result.answer);
  assert.equal(result.source_results.length, 5);
  assert.deepEqual(result.source_results.map((item) => item.source), ["history", "hive", "hbase", "realtime", "forecast"]);
  assert.equal(result.trace.plan.steps.filter((step) => step.agent !== "answer" && step.status === "completed").length, 5);
  const bySource = Object.fromEntries(result.source_results.map((item) => [item.source, item]));
  assert.doesNotMatch(bySource.history.answer, /2026-09-07/);
  assert.doesNotMatch(bySource.hive.answer, /2026-09-07/, "static Hive device inventory must not imply daily partitions");
  assert.equal(bySource.hive.rows.length, 5);
  assert.equal(bySource.hbase.rows.length, 96);
  assert.match(bySource.hbase.answer, /桃浦镇/);
  assert.ok(bySource.realtime.rows.length > 0);
  assert.match(bySource.realtime.answer, /回放已断流/);
  assert.equal(bySource.realtime.meta.status, "stale");
  assert.equal(bySource.forecast.rows[0]["模型版本"], "cpw-swin-v5");
  assert.ok(bySource.forecast.meta.provenance.length > 0);
  assert.deepEqual(errors, []);
  console.log("PASS M22 all five sources executed and attributed");
} finally {
  await browser.close();
}
