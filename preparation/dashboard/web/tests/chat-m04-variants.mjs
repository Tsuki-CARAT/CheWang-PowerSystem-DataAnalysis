import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const browser = await chromium.launch({ channel: "msedge", headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(20000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  async function ask(question) {
    const response = page.waitForResponse((r) => r.url().endsWith("/ask"));
    await page.goto(`http://127.0.0.1:8197/chat?q=${encodeURIComponent(question)}`);
    return (await response).json();
  }
  const variants = [
    "用 Hive 查9月7日全市日充电量第一街镇，再让 HBase 读取榜首街镇全天96点曲线，积分后与日电量核对是否一致。",
    "Hive 查9月7日全市日充电量最高街镇，再用 HBase 读取该镇全天负荷曲线并积分，比较积分电量和日报差多少。",
    "Hive 查9月7日全市电量榜首街镇，HBase 读其全天96点负荷曲线，积分结果跟 Hive 比差多少？",
  ];
  for (const question of variants) {
    const result = await ask(question);
    console.log("M04 variant", result.status, result.answer, result.clarification, result.trace);
    assert.equal(result.status, "ok", result.answer);
    assert.deepEqual(result.meta.sources.map((source) => source.source), ["hive", "hbase"]);
    assert.equal(result.source_results.length, 2);
    assert.equal(result.source_results[0].rows.length, 1);
    assert.equal(result.source_results[1].rows.length, 96);
    assert.equal(result.source_results[0].link.street, "桃浦镇");
    assert.match(result.answer, /0\.000 kWh/);
    const hive = result.trace.plan.steps.find((step) => step.agent === "hive");
    const hbase = result.trace.plan.steps.find((step) => step.agent === "hbase");
    assert.ok(hbase.depends_on.includes(hive.id));
  }
  assert.deepEqual(errors, []);
  console.log("PASS M04 wording variants preserve ranked dependency and 96-point reconciliation");
} finally {
  await browser.close();
}
