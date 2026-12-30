import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const browser = await chromium.launch({ channel: "msedge", headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(15000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const query =
    "9月7日请在 MySQL 分三次查全市桩数、日充电量最高的三个区、全市负荷最高的三个时段。各给一张图和各自的 SQL。";
  const response = page.waitForResponse((r) =>
    /\/api\/v1\/chat\/sessions\/[^/]+\/ask$/.test(r.url()),
  );
  await page.goto("http://127.0.0.1:8197/chat?q=" + encodeURIComponent(query));
  const payload = await (await response).json();
  assert.equal(payload.status, "ok");
  assert.equal(payload.trace.requests.length, 3);
  assert.equal(payload.sqls.length, 3);
  assert.deepEqual(payload.answer_parts.map((part) => part.step_id), ["s1", "s2", "s3"]);
  assert.deepEqual(payload.answer_parts.map((part) => part.rows.length), [1, 3, 3]);
  assert.equal(payload.answer_parts[0].text, "上海市登记充电桩共 56,708 根。");
  await page.locator(".activeTurn .answerParts li").nth(2).waitFor();
  assert.equal(await page.locator(".activeTurn .answerParts li").count(), 3);
  assert.equal(await page.locator(".activeTurn .answerParts .plot").count(), 3);
  assert.deepEqual(errors, []);
  console.log("PASS M01 three independent queries and three rendered charts");
} finally {
  await browser.close();
}
