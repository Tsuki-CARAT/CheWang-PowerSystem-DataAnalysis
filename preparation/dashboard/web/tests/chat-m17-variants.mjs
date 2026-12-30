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

  const seven = await ask("查9月7日桩最多的区，再单独查这个区电量前三的街镇，最后单独查第一名街镇的96点负荷和峰值");
  assert.equal(seven.status, "ok", seven.answer);
  assert.equal(seven.source_results.length, 3);
  assert.equal(seven.source_results[0].scope.dt, null);
  assert.doesNotMatch(seven.source_results[0].answer, /2026-09-07/);
  assert.equal(seven.source_results[1].scope.dt, "2026-09-07");
  assert.equal(seven.source_results[2].rows.length, 96);
  assert.match(seven.source_results[2].answer, /75时段/);

  const six = await ask("查桩最多的区，再单独查这个区9月6日电量前三的街镇，最后单独查第一名街镇的96点负荷和峰值");
  assert.equal(six.status, "ok", six.answer);
  assert.equal(six.source_results[0].scope.dt, null);
  assert.doesNotMatch(six.source_results[0].answer, /2026-09-06/);
  assert.equal(six.source_results[1].scope.dt, "2026-09-06");
  assert.equal(six.source_results[2].rows.length, 96);
  assert.notEqual(six.source_results[1].rows[0].kWh, seven.source_results[1].rows[0].kWh);

  const direct = await ask("查询浦东新区9月7日电量前三的街镇，再单独查第一名街镇的96点负荷和峰值");
  assert.equal(direct.status, "ok", direct.answer);
  assert.equal(direct.source_results[0].rows.length, 3);
  assert.equal(direct.source_results[1].rows.length, 96);
  assert.equal(direct.source_results[1].link.street, direct.source_results[0].rows[0].jd_name);
  assert.match(direct.answer, /峰值/);

  const second = await ask("查询浦东新区9月7日电量前三的街镇，再单独查第二名街镇的96点负荷和峰值");
  assert.equal(second.status, "ok", second.answer);
  assert.equal(second.source_results[1].rows.length, 96);
  assert.equal(second.source_results[1].link.street, second.source_results[0].rows[1].jd_name);
  assert.deepEqual(errors, []);
  console.log("PASS M17 date variants, shared static archive, and direct top-N-to-curve dependency");
} finally {
  await browser.close();
}
