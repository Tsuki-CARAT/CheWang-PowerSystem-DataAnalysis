// Stage-6 browser acceptance against the real 8197 proxy and 8319 Agent.
import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const browser = await chromium.launch({
  channel: process.env.BROWSER || "msedge",
  headless: true,
});
const errors = [];
try {
  const page = await browser.newPage({
    viewport: { width: 1440, height: 900 },
  });
  page.setDefaultTimeout(15000);
  page.on("pageerror", (error) => errors.push(error.message));
  const query =
    "分别查询Hive全市 2026-09-07 日充电量，HBase桃浦镇 2026-09-07 全天充电负荷曲线，实时全市最新负荷，v5全市预测评估指标";
  const response = page.waitForResponse((r) =>
    /\/api\/v1\/chat\/sessions\/[^/]+\/ask$/.test(r.url()),
  );
  await page.goto("http://127.0.0.1:8197/chat?q=" + encodeURIComponent(query));
  const payload = await (await response).json();
  assert.equal(payload.status, "ok");
  assert.deepEqual(
    payload.source_results.map((item) => item.source),
    ["hive", "hbase", "realtime", "forecast"],
  );
  await page.locator(".sourceSummary").waitFor();
  assert.equal(await page.locator(".sourceBadge").count(), 4);
  assert.equal(await page.locator(".sourceCard").count(), 4);
  assert.equal(await page.locator(".sourceProvenance").count(), 4);
  await page.locator(".processHead").click();
  assert.ok((await page.locator(".eventList li").count()) >= 5);
  assert.match(await page.locator(".sourceSummary").innerText(), /Hive/);
  assert.match(await page.locator(".sourceSummary").innerText(), /HBase/);
  assert.match(await page.locator(".sourceSummary").innerText(), /实时回放/);
  assert.match(await page.locator(".sourceSummary").innerText(), /v5 预测/);

  const locate = page.locator(".sourceLocate").first();
  await locate.click();
  await page.waitForURL(/127\.0\.0\.1:8197\/\/?/);
  const url = new URL(page.url());
  assert.equal(url.searchParams.get("dt"), "2026-09-07");
  assert.ok(url.searchParams.get("slot"));
  assert.ok(url.searchParams.get("metric"));
  assert.deepEqual(errors, []);
  console.log(
    "PASS stage-6 multi-source cards, events, provenance and locate link",
  );
} finally {
  await browser.close();
}
