import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const browser = await chromium.launch({ channel: "msedge", headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(20000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const input = page.getByLabel("输入问题");
  async function ask(question) {
    await page.goto("http://127.0.0.1:8197/chat");
    const response = page.waitForResponse((r) => r.url().endsWith("/ask"));
    await input.fill(question);
    await input.press("Enter");
    return (await response).json();
  }

  for (const question of [
    "查上海市总共有多少根充电桩和充电桩数量最多的5个区",
    "全市登记桩总量是多少，再列出桩数排名前5的区",
    "上海登记桩总量是多少，充电桩数最多的五个区是哪些",
  ]) {
    const result = await ask(question);
    assert.equal(result.status, "ok", result.answer);
    assert.match(result.answer, /56,708/);
    assert.match(result.answer, /浦东新区/);
    assert.match(result.answer, /杨浦区/);
    assert.equal(result.source_results.length, 2);
    assert.equal(result.trace.plan.steps.filter((step) => step.agent === "history" && step.status === "completed").length, 2);
    assert.doesNotMatch(result.answer, /2026-09-07/);
  }

  const rankedTotal = await ask("查上海市总共有多少根充电桩和日充电量最高的10个街道 2026-09-05");
  assert.equal(rankedTotal.status, "ok", rankedTotal.answer);
  assert.match(rankedTotal.answer, /56,708/);
  assert.equal(rankedTotal.source_results.length, 2);
  assert.equal(rankedTotal.source_results[0].tool, "read");
  assert.equal(rankedTotal.source_results[1].tool, "street_rank");
  assert.equal(rankedTotal.source_results[0].scope.dt, null);
  assert.equal(rankedTotal.source_results[1].rows.length, 10);

  const compound = await ask("查浦东新区和杨浦区的桩数对比，再查哪一天的电量最高，课程7天");
  assert.equal(compound.status, "ok", compound.answer);
  assert.equal(compound.source_results.length, 3);
  assert.deepEqual(compound.source_results.map((part) => part.tool), ["regions", "week", "week"]);
  assert.match(compound.answer, /浦东新区/);
  assert.match(compound.answer, /杨浦区/);
  assert.match(compound.answer, /日充电量最高的是/);
  assert.equal(compound.trace.plan.steps.filter((step) => step.agent === "history" && step.status === "completed").length, 3);

  await page.goto("http://127.0.0.1:8197/chat");
  const initial = page.waitForResponse((r) => r.url().endsWith("/ask"));
  await input.fill("查浦东新区和杨浦区的桩数对比，再查哪一天的电量最高");
  await input.press("Enter");
  let prompted = await (await initial).json();
  assert.equal(prompted.status, "clarify", prompted.answer);
  assert.deepEqual(prompted.clarification.missing, ["date_range"]);
  assert.deepEqual(prompted.trace.requests, []);

  const card = page.locator(".follow-up-card");
  async function reply(value) {
    await card.locator(".follow-up-write").click();
    const editor = card.getByLabel("追问回复");
    await editor.fill(value);
    const response = page.waitForResponse((r) => r.url().endsWith("/ask"));
    await editor.press("Enter");
    return (await response).json();
  }
  prompted = await reply("2026-09-06");
  assert.equal(prompted.status, "clarify", prompted.answer);
  assert.deepEqual(prompted.clarification.missing, ["date_range"]);
  assert.match(prompted.clarification.detail, /至少两个日期/);
  assert.deepEqual(prompted.trace.requests, []);
  const recovered = await reply("课程7天");
  assert.equal(recovered.status, "ok", recovered.answer);
  assert.equal(recovered.source_results.length, 3);
  assert.match(recovered.answer, /日充电量最高的是/);

  await page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); });
  let streetRank = await ask("日充电量最高的10个街道");
  assert.equal(streetRank.status, "clarify", streetRank.answer);
  assert.deepEqual(streetRank.clarification.missing, ["date"]);
  streetRank = await reply("2026-09-02");
  assert.equal(streetRank.status, "clarify", streetRank.answer);
  assert.deepEqual(streetRank.clarification.missing, ["location"]);
  assert.deepEqual(streetRank.trace.requests, []);
  streetRank = await reply("全市");
  assert.equal(streetRank.status, "ok", streetRank.answer);
  assert.equal(streetRank.rows.length, 10);
  assert.equal(streetRank.scope.district, "上海市");

  await page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); });
  let rankedClarification = await ask("查上海市总共有多少根充电桩和日充电量最高的10个街道");
  assert.equal(rankedClarification.status, "clarify", rankedClarification.answer);
  assert.deepEqual(rankedClarification.clarification.missing, ["date"]);
  assert.match(rankedClarification.answer, /日充电量前十街道/);
  assert.match(rankedClarification.clarification.detail, /桩总数共用同一份设备档案，不需要日期/);
  rankedClarification = await reply("2026-09-05");
  assert.equal(rankedClarification.status, "ok", rankedClarification.answer);
  assert.match(rankedClarification.answer, /56,708/);
  assert.equal(rankedClarification.source_results[1].rows.length, 10);
  await page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); });
  const crossType = await ask("查充电桩数量最多的5个区，查杨浦区的平均负载率是多少");
  assert.equal(crossType.status, "clarify", crossType.answer);
  assert.match(crossType.answer, /平均负载率/);
  assert.doesNotMatch(crossType.answer, /汇总表查询桩数/);
  assert.deepEqual(crossType.trace.requests, []);
  let loadFollowup = await reply("2026-09-01");
  assert.equal(loadFollowup.status, "clarify", loadFollowup.answer);
  assert.deepEqual(loadFollowup.clarification.missing, ["slot"]);
  assert.deepEqual(loadFollowup.trace.requests, []);
  loadFollowup = await reply("全天");
  assert.equal(loadFollowup.status, "clarify", loadFollowup.answer);
  assert.deepEqual(loadFollowup.clarification.missing, ["aggregation"]);
  assert.deepEqual(loadFollowup.trace.requests, []);
  const combinedRankAndLoad = await reply("容量加权");
  assert.equal(combinedRankAndLoad.status, "ok", combinedRankAndLoad.answer);
  assert.equal(combinedRankAndLoad.source_results.length, 2);
  assert.equal(combinedRankAndLoad.source_results[0].tool, "district_rank");
  assert.equal(combinedRankAndLoad.source_results[0].rows.length, 5);
  assert.match(combinedRankAndLoad.source_results[1].answer, /杨浦区/);
  assert.match(combinedRankAndLoad.source_results[1].answer, /负载率/);

  await page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); });
  let mixed = await ask("查日充电量最高的10个街道和查询浦东新区和杨浦区的桩数对比");
  assert.equal(mixed.status, "clarify", mixed.answer);
  assert.match(mixed.answer, /日充电量|街道.*排名/);
  assert.doesNotMatch(mixed.answer, /汇总表查询桩数/);
  assert.deepEqual(mixed.trace.requests, []);
  mixed = await reply("2026-09-03");
  assert.equal(mixed.status, "clarify", mixed.answer);
  assert.deepEqual(mixed.clarification.missing, ["location"]);
  assert.deepEqual(mixed.trace.requests, []);
  mixed = await reply("全市");
  assert.equal(mixed.status, "ok", mixed.answer);
  assert.equal(mixed.source_results.length, 2);
  assert.equal(mixed.source_results[0].tool, "street_rank");
  assert.equal(mixed.source_results[0].rows.length, 10);
  assert.match(mixed.source_results[1].answer, /浦东新区/);
  assert.match(mixed.source_results[1].answer, /杨浦区/);

  await page.evaluate(() => { localStorage.clear(); sessionStorage.clear(); });
  mixed = await ask("查全市负载率超过1%的网格有几个和上海市总共有多少根充电桩");
  assert.equal(mixed.status, "clarify", mixed.answer);
  assert.match(mixed.answer, /哪一天/);
  assert.deepEqual(mixed.trace.requests, []);
  mixed = await reply("2026-09-05");
  assert.equal(mixed.status, "clarify", mixed.answer);
  assert.deepEqual(mixed.clarification.missing, ["slot"]);
  assert.deepEqual(mixed.trace.requests, []);
  mixed = await reply("全天");
  assert.equal(mixed.status, "ok", mixed.answer);
  assert.equal(mixed.source_results.length, 2);
  assert.match(mixed.source_results[0].answer, /网格/);
  assert.match(mixed.source_results[1].answer, /56,708/);
  assert.doesNotMatch(mixed.source_results[1].answer, /2026-09-05/);
  assert.deepEqual(errors, []);
  console.log("PASS M23 multi-intent aggregation, ranking, date clarification, and comparison");
} finally {
  await browser.close();
}
