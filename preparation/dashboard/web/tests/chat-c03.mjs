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
  const first = await send("9月7日浦东新区和杨浦区的桩数");
  assert.equal(first.status, "ok");
  assert.equal(first.scope.dt, null, "shared pile archive must not expose a storage partition date");
  assert.doesNotMatch(first.answer, /2026-09-07/, "shared archive answer must not imply a dated device snapshot");
  const follow = await send("它的日充电量呢？");
  assert.equal(follow.status, "clarify");
  assert.deepEqual(follow.clarification.missing, ["district"]);
  assert.deepEqual(follow.clarification.options.map((item) => item.value), ["浦东新区", "杨浦区"]);
  const card = page.locator(".follow-up-card");
  assert.equal(await card.locator(".follow-up-option").count(), 2);
  const response = page.waitForResponse((r) => /\/sessions\/[^/]+\/ask$/.test(r.url()));
  await card.locator(".follow-up-option").filter({ hasText: "杨浦区" }).click();
  const selected = await (await response).json();
  console.log("C03 selected follow-up", selected.status, selected.answer, selected.clarification?.missing, selected.scope);
  assert.equal(selected.status, "ok");
  assert.match(selected.answer, /杨浦区.*392,410\.675 kWh/);
  assert.equal(selected.scope.dt, "2026-09-07");
  assert.equal(selected.scope.district, "杨浦区");
  assert.equal(selected.trace.requests.length, 1);

  // Continue the same conversation for six turns total. The initial pile query
  // hides its shared-table date publicly, while explicit referential turns keep
  // the user-provided date internally until the user changes it.
  const daySix = await send("那它6号的日充电量呢？");
  console.log("C03 turn 4", daySix.status, daySix.answer, daySix.scope);
  assert.equal(daySix.status, "ok");
  assert.match(daySix.answer, /2026-09-06.*杨浦区/);
  assert.equal(daySix.scope.dt, "2026-09-06");
  assert.equal(daySix.scope.district, "杨浦区");

  const dayFive = await send("那它5号呢？");
  console.log("C03 turn 5", dayFive.status, dayFive.answer, dayFive.scope);
  assert.equal(dayFive.status, "ok");
  assert.match(dayFive.answer, /2026-09-05.*杨浦区/);
  assert.equal(dayFive.scope.dt, "2026-09-05");
  assert.equal(dayFive.scope.district, "杨浦区");

  const daySeven = await send("再看7号呢？");
  console.log("C03 turn 6", daySeven.status, daySeven.answer, daySeven.scope);
  assert.equal(daySeven.status, "ok");
  assert.match(daySeven.answer, /2026-09-07.*杨浦区/);
  assert.equal(daySeven.scope.dt, "2026-09-07");
  assert.equal(daySeven.scope.district, "杨浦区");
  assert.deepEqual(errors, []);
  console.log("PASS C03 six-turn date, ambiguity, selection, and referential chain");
} finally {
  await browser.close();
}
