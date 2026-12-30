import { chromium } from "playwright-core";
import assert from "node:assert/strict";
import { resolve } from "node:path";
const browser = await chromium.launch({ channel: "msedge", headless: true });
try {
  const page = await browser.newPage({
    viewport: { width: 1440, height: 900 },
  });
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on("pageerror", (e) => (console.log(e.message), errors.push(e.message)));
  const url = "http://127.0.0.1:8197/chat";
  const requests = [];
  page.on("request", (r) => {
    if (r.url().endsWith("/ask")) requests.push(r.url());
  });
  const right = page.locator(".result");
  const tabs = right.locator(".stepButtons button");
  const report = page.locator(".activeTurn .inlineReport");
  const shot = async (name) => {
    if (process.env.CPW_QA_SHOTS)
      await page.screenshot({
        path: resolve("../../../work", "report-" + name + ".png"),
      });
  };
  async function ask(q) {
    const response = page.waitForResponse((r) => r.url().endsWith("/ask"));
    await page.goto(url + "?q=" + encodeURIComponent(q));
    const r = await (await response).json();
    assert.equal(r.status, "ok", r.answer);
    await report.locator(".answerParts").waitFor();
    assert.equal(await tabs.count(), r.source_results.length);
    for (const locator of [report, right.locator(".conclusion")]) {
      assert.deepEqual(
        await locator.locator(".answerParts li div").allTextContents(),
        r.answer_parts.map((p) => p.text),
      );
    }
    return r;
  }
  async function checkTab(i, item) {
    await tabs.nth(i).click();
    assert.equal(await tabs.nth(i).getAttribute("aria-pressed"), "true");
    assert.ok(page.url().startsWith(url));
    assert.ok(
      (await right.locator(".stepEvidence").innerText()).includes(
        item.meta.provenance[0].table,
      ),
    );
    await right.locator(".plot canvas").waitFor();
    await right.locator(".switcher button").last().click();
    const rows = right.locator("tbody tr");
    await rows.first().waitFor();
    assert.equal(await rows.count(), item.rows.length);
    const txt = await rows.first().innerText();
    if (item.rows[0].slot) {
      assert.equal(await right.locator(".peakRow").count(), 1);
      const peak = item.rows.find((row) => row.slot === item.link.slot);
      assert.ok(
        (await right.locator(".peakRow").innerText()).includes(
          peak.kW.toLocaleString("zh-CN", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
          }),
        ),
      );
    } else assert.ok(txt.includes(Object.values(item.rows[0])[0]));
    await right.locator(".switcher button").first().click();
  }
  const r = await ask(
    "请告诉我9月7日桩最多的区和这个区电量前三的街镇以及第一名街镇的96点负荷和峰值",
  );
  const [district, streets, curve] = r.source_results;
  assert.equal(await report.locator("tbody tr").count(), 96);
  assert.deepEqual(
    await report.locator(".insight p").allTextContents(),
    r.insights,
  );
  assert.ok(r.insights[0].includes(streets.rows[1].jd_name));
  assert.ok(r.insights[1].includes("一致"));
  assert.equal(await right.locator(".sourceBreakdown").count(), 0);
  assert.equal(await tabs.nth(2).getAttribute("aria-pressed"), "true");
  await right.locator(".plot canvas").waitFor();
  await shot("main");
  await page.locator(".activeTurn .processHead").click();
  const processPanel = page.locator(".activeTurn .process");
  assert.ok(
    await processPanel
      .locator(".step")
      .first()
      .evaluate((e) => e.classList.contains("planStep")),
  );
  const plan = await processPanel.locator(".planStep").innerText();
  assert.ok(
    plan.includes("上海市") &&
      !plan.includes(curve.link.focus) &&
      !plan.includes(curve.link.street),
  );
  assert.equal(await processPanel.locator(".executionStep li").count(), 3);
  assert.deepEqual(
    await processPanel.locator(".executedSQL").allTextContents(),
    r.sqls,
  );
  await shot("plan");
  for (const [i, item] of r.source_results.entries()) await checkTab(i, item);
  assert.equal(requests.length, 1);
  await page.setViewportSize({ width: 1150, height: 768 });
  await tabs.nth(1).click();
  await shot("streets");
  assert.ok(await right.evaluate((el) => el.scrollWidth <= el.clientWidth + 1));
  await page.reload();
  await tabs.nth(2).waitFor();
  assert.equal(await tabs.nth(2).getAttribute("aria-pressed"), "true");
  const next = await ask(
    "9月6日电量最高的区和该区桩数前五的街镇以及第二名街镇的96点负荷和峰值",
  );
  assert.equal(next.link.street, next.source_results[1].rows[1].jd_name);
  assert.ok(next.answer_parts[2].text.includes(next.link.street));
  assert.equal(await tabs.nth(2).getAttribute("aria-pressed"), "true");
  await tabs.first().click();
  await right.locator(".tool").click();
  await page.waitForURL((u) => u.pathname === "/");
  const params = new URL(page.url()).searchParams;
  assert.equal(params.get("focus"), next.source_results[0].link.focus);
  assert.equal(params.get("metric"), next.source_results[0].link.metric);
  assert.ok(!params.get("street"));
  assert.deepEqual(errors, []);
  console.log(
    "PASS plan, execution scopes, three answers, insights, result switch, reload, second place and location",
  );
} finally {
  await browser.close();
}
