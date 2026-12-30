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
    await page.goto("http://127.0.0.1:8197/chat?q=" + encodeURIComponent(question));
    return (await response).json();
  }

  const high = await ask(
    "先查9月7日实时slot73的缺网率。如果超过10%，再查同一窗口历史缺报格数和有桩格数；否则查预测负荷。",
  );
  assert.equal(high.status, "ok", high.answer);
  assert.match(high.answer, /17\.32%/);
  assert.match(high.answer, /866/);
  assert.match(high.answer, /5,000/);
  assert.equal(high.trace.plan.condition.selected, "history");
  assert.deepEqual(high.trace.plan.steps.map((s) => s.status), ["completed", "completed", "skipped"]);
  assert.equal(high.trace.plan.steps[2].agent, "forecast");
  assert.equal(high.trace.requests.filter((r) => r.meta?.source === "forecast_archive").length, 0);

  const low = await ask(
    "先看9月7日实时slot73缺网率。超过20%才查历史缺报，否则单独查100_119这个时段的v5预测负荷。",
  );
  assert.equal(low.status, "ok", low.answer);
  assert.equal(low.trace.plan.condition.selected, "forecast");
  assert.deepEqual(low.trace.plan.steps.map((s) => s.status), ["completed", "completed", "skipped"]);
  assert.equal(low.trace.plan.steps[2].agent, "history");
  assert.ok(Math.abs(low.rows[0].kW - 24.4244) < 0.0001);
  assert.equal(low.trace.requests.filter((r) => r.meta?.source_mode === "historical_ads").length, 0);
  assert.deepEqual(errors, []);
  console.log("PASS M10/M11 dynamic conditional branches, semicolon prose, and skipped-source evidence");
} finally {
  await browser.close();
}
