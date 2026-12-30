// Isolated browser profile, actual 8197 proxy and 8319 service. No network stubs.
import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const browser = await chromium.launch({
  channel: process.env.BROWSER || "msedge",
  headless: true,
});
const errors = [];
try {
  const page = await browser.newPage({ viewport: { width: 1366, height: 768 } });
  page.setDefaultTimeout(12000);
  page.on("pageerror", (e) => errors.push(e.message));
  const url = "http://127.0.0.1:8197/chat";
  const turn = page.locator(".activeTurn");
  async function ask(text) {
    const response = page.waitForResponse((r) =>
      /\/api\/v1\/chat\/sessions\/[^/]+\/ask$/.test(r.url()),
    );
    await page.goto(url + "?q=" + encodeURIComponent(text));
    const result = await (await response).json();
    await turn.locator(".process .spin").waitFor({ state: "detached" });
    return result;
  }
  const result = await ask("杨浦区的平均负载率是多少");
  assert.equal(result.status, "ok");
  assert.equal(result.trace.read_only, true);
  assert.equal(result.meta.placeholder, false);
  assert.match(result.sql, /cpw_app\.ads_district_supply/);
  assert.match(result.sql, /杨浦区/);
  await page.locator(".result .single").waitFor();
  await turn.locator(".processHead").click();
  const sql = turn.locator(".executedSQL");
  await sql.waitFor();
  assert.equal(await sql.innerText(), result.sql);
  assert.match(await turn.innerText(), /实际执行 SQL/);
  assert.match(await turn.innerText(), /分区 20260907/);
  assert.ok(await turn.locator(".copySQL").isEnabled());
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.reload();
  await turn.locator(".processHead").click();
  assert.equal(await sql.innerText(), result.sql);
  const week = await ask("哪一天的电量最高");
  await turn.locator(".processHead").click();
  assert.equal(week.trace.partitions.length, 7);
  assert.ok((await turn.innerText()).includes(week.trace.partitions.join("、")));
  const denied = await ask("全市桩数;");
  assert.equal(denied.status, "rejected");
  await turn.getByText("校验拒绝，未执行查询").waitFor();
  assert.equal(await sql.count(), 0);
  const forecast = await ask("预测误差");
  assert.equal(forecast.status, "ok");
  assert.equal(forecast.sql, null);
  assert.equal(await sql.count(), 0);
  assert.deepEqual(errors, []);
  console.log("PASS 8197 SQL, scope, refresh, seven partitions, rejection and archive");
} finally {
  await browser.close();
}
