import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const browser = await chromium.launch({ channel: "msedge", headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(15000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("http://127.0.0.1:8197/chat");
  await page.evaluate(() => {
    localStorage.clear();
    sessionStorage.clear();
  });
  await page.reload();
  const input = page.getByLabel("输入问题");
  async function send(text) {
    const response = page.waitForResponse((r) => r.url().endsWith("/ask"));
    await input.fill(text);
    await input.press("Enter");
    return (await response).json();
  }
  const first = await send("9月7日实时slot73负载率最高的3格");
  assert.equal(first.status, "clarify");
  assert.deepEqual(first.clarification.missing, ["location"]);
  const card = page.locator(".follow-up-card");
  const cityResponse = page.waitForResponse((r) => /\/sessions\/[^/]+\/ask$/.test(r.url()));
  await card.locator(".follow-up-option").filter({ hasText: "全市" }).click();
  const ranked = await (await cityResponse).json();
  assert.equal(ranked.status, "ok");
  assert.equal(ranked.rows.length, 3);
  assert.equal(ranked.trace.requests.length, 2);
  assert.match(ranked.answer, /尚未查询历史或 v5/);
  assert.ok(ranked.warnings.some((warning) => warning.includes("stale")));

  const compared = await send("分别查这三个格同一时段历史和 v5 预测，按预测减实时列偏差，指出绝对偏差最大的格");
  assert.equal(compared.status, "ok");
  assert.equal(compared.rows.length, 3);
  assert.equal(compared.trace.requests.length, 6);
  assert.deepEqual(compared.rows.map((row) => row["网格"]), ranked.rows.map((row) => row["网格"]));
  assert.match(compared.answer, /123_117/);
  assert.match(compared.answer, /644\.985641/);
  assert.deepEqual(errors, []);
  console.log("PASS M05 live ranking followed by aligned history and v5 comparison");
} finally {
  await browser.close();
}
