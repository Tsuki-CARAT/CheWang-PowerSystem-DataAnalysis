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
  async function reply(value) {
    const card = page.locator(".follow-up-card");
    await card.locator(".follow-up-write").click();
    const editor = card.getByLabel("追问回复");
    await editor.fill(value);
    const response = page.waitForResponse((r) => r.url().endsWith("/ask"));
    await editor.press("Enter");
    return (await response).json();
  }
  async function reset() {
    await page.goto("http://127.0.0.1:8197/chat");
    await page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); });
  }

  await reset();
  let result = await ask("9月7日 Hive 区榜前五、HBase 桃浦镇曲线");
  assert.equal(result.status, "clarify", result.answer);
  assert.deepEqual(result.clarification.missing, ["metric"]);
  result = await reply("日充电量");
  assert.equal(result.status, "ok", result.answer);
  assert.equal(result.source_results.length, 2);
  assert.equal(result.source_results[0].source, "hive");
  assert.equal(result.source_results[0].rows.length, 5);
  assert.equal(result.source_results[1].source, "hbase");
  assert.equal(result.source_results[1].rows.length, 96);

  await reset();
  result = await ask("用 Hive 先找9月7日日电量第一的街镇，再用 HBase 查它当天96点负荷。");
  assert.equal(result.status, "clarify", result.answer);
  assert.deepEqual(result.clarification.missing, ["location"]);
  result = await reply("全市");
  assert.equal(result.status, "ok", result.answer);
  assert.equal(result.source_results.length, 2);
  assert.equal(result.source_results[0].source, "hive");
  assert.equal(result.source_results[1].source, "hbase");
  assert.equal(result.source_results[1].rows.length, 96);

  await reset();
  result = await ask("查日充电量最高的10个街道和18点的全市充电负荷是多少");
  assert.equal(result.status, "clarify", result.answer);
  assert.deepEqual(result.clarification.missing, ["date"]);
  result = await reply("2026-09-02");
  assert.equal(result.status, "clarify", result.answer);
  assert.deepEqual(result.clarification.missing, ["location"]);
  assert.deepEqual(result.trace.requests, []);
  result = await reply("全市");
  assert.equal(result.status, "ok", result.answer);
  assert.equal(result.source_results.length, 2);
  assert.equal(result.source_results[0].tool, "street_rank");
  assert.equal(result.source_results[0].rows.length, 10);
  assert.match(result.source_results[1].answer, /18:00|第73时段/);
  assert.match(result.source_results[1].answer, /2026-09-02/);
  assert.deepEqual(errors, []);
  console.log("PASS metric, location, and date follow-ups bind to the correct compound-query clauses");
} finally {
  await browser.close();
}
