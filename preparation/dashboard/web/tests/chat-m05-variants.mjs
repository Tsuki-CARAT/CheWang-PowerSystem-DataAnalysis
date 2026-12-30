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
  async function send(question) {
    const response = page.waitForResponse((r) => r.url().endsWith("/ask"));
    await input.fill(question);
    await input.press("Enter");
    return (await response).json();
  }
  const ranked = await send("9月7日全市当前窗口slot73容量利用率排名前三的网格");
  assert.equal(ranked.status, "ok", ranked.answer);
  assert.equal(ranked.rows.length, 3);
  const compared = await send("同一时段这三格的历史负荷和v5预测值，逐格计算预测减实时的差值");
  assert.equal(compared.status, "ok", compared.answer);
  assert.equal(compared.rows.length, 3);
  assert.deepEqual(compared.rows.map((row) => row["网格"]), ranked.rows.map((row) => row["网格"]));

  await page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); });
  await page.reload();
  const combined = await send("9月7日全市slot73实时负载率前三格，同时列同键历史和模型v5预测，并指出预测与实时的最大绝对偏差");
  assert.equal(combined.status, "ok", combined.answer);
  assert.equal(combined.rows.length, 3);
  assert.equal(combined.trace.requests.length, 6);
  assert.match(combined.answer, /绝对偏差最大/);
  assert.deepEqual(errors, []);
  console.log("PASS M05 reordered synonyms, two-turn follow-up, and combined wording");
} finally {
  await browser.close();
}
