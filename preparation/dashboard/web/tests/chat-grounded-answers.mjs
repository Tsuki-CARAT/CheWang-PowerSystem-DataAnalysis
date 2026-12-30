import assert from "node:assert/strict";
import { chromium } from "playwright-core";
import { resolve } from "node:path";

// Use the running site and actual responses. Never intercept the chat request.
const browser = await chromium.launch({ channel: "msedge", headless: true });
try {
  const page = await browser.newPage({
    viewport: { width: 1566, height: 920 },
  });
  page.setDefaultTimeout(15000);
  const errors = [];
  let requests = 0;
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("request", (r) => {
    if (r.url().endsWith("/ask")) requests++;
  });
  const card = page.locator(".follow-up-card");
  const left = page.locator(".activeTurn .inlineReport");
  const right = page.locator(".result");
  const snap = async (name) => {
    if (process.env.CPW_QA_SHOTS)
      await page.screenshot({
        path: resolve("../../../work", "grounded-" + name + ".png"),
      });
  };
  async function send(action, pending) {
    const response = page.waitForResponse((r) => r.url().endsWith("/ask"));
    await action();
    const r = await (await response).json();
    if (pending) {
      assert.equal(r.status, "clarify", r.answer);
      assert.deepEqual(r.clarification.missing, [pending]);
      assert.equal(r.trace.requests.length, 0);
      await card
        .getByRole("heading", { name: r.answer, exact: true })
        .waitFor();
      return r;
    }
    assert.equal(r.status, "ok", r.answer);
    assert.equal(r.meta.placeholder, false);
    await left.locator(".replyLead").waitFor();
    assert.equal(
      (await left.locator(".replyLead").innerText()).trim(),
      r.answer,
    );
    assert.equal(
      (await right.locator(".conclusion p").innerText()).trim(),
      r.answer,
    );
    assert.deepEqual(
      await left.locator(".insight p").allTextContents(),
      r.insights,
    );
    assert.deepEqual(
      await right.locator(".metricNote").allTextContents(),
      r.insights,
    );
    assert.equal(await left.locator("tbody tr").count(), r.rows.length);
    return r;
  }
  const ask = (q, field) =>
    send(
      () => page.goto("http://127.0.0.1:8197/chat?q=" + encodeURIComponent(q)),
      field,
    );
  const choose = (label, field) =>
    send(
      () =>
        card
          .locator(".follow-up-option")
          .filter({ hasText: label })
          .first()
          .click(),
      field,
    );
  await ask("哪一天的电量最高", "date_range");
  await choose("课程7天", "location");
  const week = await choose("嘉定区");
  const sorted = [...week.rows].sort((a, b) => b.kWh - a.kWh);
  assert.ok(
    week.answer.includes(sorted[0].dt) && week.answer.includes("嘉定区"),
  );
  assert.ok(week.insights[0].includes(sorted[1].dt));
  assert.equal(week.link.dt, sorted[0].dt);
  assert.equal(await left.locator(".resultMarker").innerText(), "最高");
  await right.locator(".plot canvas").waitFor();
  await snap("week");
  const low = await ask("9月1日至5日嘉定区哪天电量最低");
  assert.ok(low.answer.includes("最低") && !low.answer.includes("最高"));
  assert.equal(low.link.dt, [...low.rows].sort((a, b) => a.kWh - b.kWh)[0].dt);
  assert.equal(await left.locator(".resultMarker").innerText(), "最低");
  await right.locator(".switcher button").last().click();
  assert.equal(await right.locator(".resultMarker").innerText(), "最低");
  assert.ok((await right.locator(".peakRow").innerText()).includes(low.link.dt));
  await ask("充电桩数量最多的5个区", "date");
  const single = await choose("2026-09-05");
  assert.equal(single.rows.length, 5);
  assert.ok(single.rows.every((row) => single.answer.includes(row.xzq_name)));
  assert.ok(single.insights.some((note) => note.includes("档案")));
  const daily = await ask("查询2026年9月1号到9月5号各天充电桩数量最多的5个区");
  assert.equal(daily.rows.length, 25);
  const tabs = right.locator(".dailyTabs button");
  assert.equal(await tabs.count(), 6);
  assert.equal(await right.locator("tbody tr").count(), 25);
  await snap("days");
  const before = requests;
  for (let i = 1; i <= 5; i++) {
    await tabs.nth(i).click();
    await right.locator(".plot canvas").waitFor();
    await right.locator(".switcher button").last().click();
    const values = right.locator("tbody tr");
    const expected = daily.rows.slice(5 * (i - 1), 5 * i);
    assert.equal(await values.count(), expected.length);
    for (const [j, row] of expected.entries()) {
      assert.equal(row.名次, j + 1);
      assert.ok((await values.nth(j).innerText()).includes(row.xzq_name));
      assert.ok(
        (await right.locator(".plotHead").innerText()).includes(row.dt),
      );
    }
  }
  await tabs.first().click();
  assert.equal(await right.locator("tbody tr").count(), 25);
  assert.equal(requests, before);
  await ask("9月7日全市负载率超过1%的网格有几个，全天");
  await ask("9月7日17:45全市负荷最高的网格");
  await ask("9月7日全市日充电量最高的5个街道");
  await ask("9月7日全市v5预测MAE");
  await ask("9月7日网格100_119第72时段v5四步预测负荷");
  assert.equal(await left.locator(".resultMarker").count(), 0);
  await ask("全市最新实时负荷");
  assert.deepEqual(errors, []);
  console.log(
    "PASS",
    requests,
    "live turns, both panels, 5 day switches without extra queries",
  );
} finally {
  await browser.close();
}
