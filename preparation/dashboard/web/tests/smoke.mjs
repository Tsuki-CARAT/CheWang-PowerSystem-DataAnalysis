import { chromium } from "playwright-core";
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
const browser = await chromium.launch({
  channel: process.env.BROWSER || "msedge",
  headless: true,
});
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
const errors = [];
page.on("pageerror", (e) => {
  console.log(e);
  errors.push(e.message);
});
const base = "http://127.0.0.1:8196";
const L = (s) => page.locator(s);
const count = (n) => L('[data-count="' + n + '"]').waitFor();
const wait = (t) => page.waitForTimeout(t);
const click = (s) => L(s).first().click();
const nav = (i) => L("nav button").nth(i).click();
const text = (s) => L(s).first().innerText();
const param = (k) => new URL(page.url()).searchParams.get(k);
page.setDefaultTimeout(8000);
try {
  await mkdir(".cache/shots", { recursive: true });
  const t = Date.now();
  await page.goto(base);
  await count(28110);
  await L(".forecast .scores").waitFor();
  console.log(browser.version(), "initial ms", Date.now() - t);
  assert.equal(await L(".rankrow").count(), 26);
  assert.match(await text(".kpis"), /7,176,144/);
  for (const [width, height] of [
    [1366, 768],
    [2560, 1440],
    [1920, 1080],
  ]) {
    await page.setViewportSize({ width, height });
    await page.waitForFunction(
      ([width, height]) => {
        const rect = document.querySelector(".stage").getBoundingClientRect();
        const scale = Math.min(width / 1920, height / 1080);
        return (
          Math.abs(rect.width - 1920 * scale) < 1 &&
          Math.abs(rect.height - 1080 * scale) < 1
        );
      },
      [width, height],
    );
    const b = await L(".stage").boundingBox();
    assert.ok(
      b.x >= -1 && b.y >= -1 && b.width <= width + 1 && b.height <= height + 1,
    );
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollHeight <= innerHeight + 2,
      ),
    );
    await page.screenshot({ path: ".cache/shots/" + width + ".png" });
  }
  await L(".peakbox").waitFor();
  await click(".peakbox");
  await L(".detail .link").waitFor();
  await click(".maphead .chip");
  const m = await L("[data-map]").boundingBox();
  await L("[data-map]").click({
    position: {
      x: m.width * 0.505 + Math.min(m.width * 0.394, m.height * 0.745) * 1.035,
      y: m.height * 0.516 + 5,
    },
  });
  await count(5000);
  assert.equal(param("slot"), "25");
  await click(".tourStart");
  await L(".theater").waitFor();
  const firstScene = param("slot");
  await page.waitForFunction(
    (initial) => new URL(location.href).searchParams.get("slot") !== initial,
    firstScene,
    { timeout: 9500 },
  );
  await click('[title="暂停巡演"]');
  await L(".theater .sceneList button").last().click();
  assert.equal(param("slot"), "72");
  await L(".theater .notice").waitFor();
  await page.keyboard.press("Escape");
  assert.equal(param("slot"), "25");
  await click("footer .tool");
  await count(28110);
  assert.equal(await L(".edition").count(), 0);
  await page.goto(base + "/?edition=classic");
  await count(28110);
  await page.waitForSelector(".stage.showcase");
  await count(28110);
  assert.equal(param("edition"), null);
  console.log(
    "ring, peak detail, automatic tour, scene selection and single-edition navigation passed",
  );
  await click(".rankrow");
  await page.waitForFunction(() =>
    document.querySelector(".curve h2").textContent.includes("杨浦区"),
  );
  await page.waitForFunction(() =>
    document.querySelector(".ranks .rankrow")?.textContent.includes("长海路"),
  );
  await click(".ranks .rankrow");
  assert.equal(param("street"), "长海路街道");
  await click(".maphead .chip");
  await click(".supply .tablebody button");
  await L(".detail .link").waitFor();
  assert.equal(await L(".detail>div").count(), 8);
  await click(".detail h2 button");
  await click(".maphead .chip");
  await click('[title="放大"]');
  const zoom = await L("[data-map]").getAttribute("data-zoom");
  await click(".maphead .seg button:last-child");
  await count(16);
  await click(".maphead .seg button:first-child");
  await count(28110);
  await Promise.all([
    page.waitForResponse(
      (r) => r.url().includes("heatmap") && r.url().includes("capacity_kw"),
    ),
    L(".map select").selectOption("capacity_kw"),
  ]);
  assert.equal(await L("[data-map]").getAttribute("data-zoom"), zoom);
  await click('[title="复位"]');
  const t1 = Date.now();
  await click(".outage");
  await count(5000);
  console.log("slot ms", Date.now() - t1);
  assert.equal(param("slot"), "69");
  await L(".map select").selectOption("veh");
  await click(".play");
  await wait(1900);
  await click(".play");
  assert.ok([70, 71].includes(+param("slot")));
  await nav(4);
  await click(".examples button");
  await L("textarea[aria-label='输入问题']").press("Enter");
  await L(".result .plot canvas").waitFor();
  assert.equal(await page.locator(".result details, .result pre").count(), 0);
  await click(".activeTurn .processHead");
  assert.match(await text(".activeTurn .process pre"), /select/i);
  await click(".result h2 .link");
  await page.reload();
  await L(".result .plot").waitFor();
  await click(".chat header button");
  await count(5000);
  assert.equal(param("metric"), "veh");
  await page.goto(
    base + "/chat?q=" + encodeURIComponent("17:45负荷最高的网格"),
  );
  await page.getByText("17:45负荷最高的网格", { exact: true }).last().waitFor();
  await page.waitForFunction(() =>
    document.querySelector(".result h3")?.textContent.includes("17:45"),
  );
  await L(".result h2 .tool").click();
  await L(".detail .link").waitFor();
  assert.equal(param("slot"), "72");
  await page.goto(base + "/history");
  await count(28110);
  await L(".historyfilter select").last().selectOption({ label: "长海路街道" });
  assert.equal(param("focus"), "杨浦区");
  await click(".week>div button");
  await page.waitForFunction(() =>
    document.querySelector(".kpis").textContent.includes("2,566,769"),
  );
  await page.goto(base + "/forecast");
  await L(".alertrow").first().waitFor();
  assert.match(await text(".forecast"), /占位预测/);
  await click(".alertrow button");
  assert.match(await text(".alertrow button"), /已读/);
  await click(".forecast h3 button");
  const before = await L(".alertrow").count();
  await L(".rule input").last().fill("100");
  await L(".rule input").last().press("Tab");
  await wait(450);
  assert.notEqual(await L(".alertrow").count(), before);
  await click(".alertrow");
  await L(".detail .link").waitFor();
  assert.equal(param("slot"), "18");
  await L("header select").selectOption("2026-09-01");
  await page.getByText("预测数据不可用", { exact: true }).first().waitFor();
  assert.equal(await L(".scores").count(), 0);
  console.log("rank, street, grid, chat, history, forecast passed");
  let updated = new Date().toISOString();
  await page.route("**/api/v1/realtime/current*", (r) =>
    r.fulfill({
      json: {
        data: {
          last_update: updated,
          window_start: "2026-09-07T04:00:00",
          window_end: "2026-09-07T04:15:00",
          realtime: { charge_load: 13579, veh: 120, chg_veh: 40 },
          alerts: [],
        },
        meta: { source_mode: "fixture" },
      },
    }),
  );
  await page.route("**/api/v1/heatmap*source=realtime*", (r) =>
    r.fulfill({
      json: {
        data: { points: [{ id: "test", lat: 31.2, lon: 121.45, value: 10 }] },
        meta: { source_mode: "fixture" },
      },
    }),
  );
  await page.goto(base + "/realtime");
  await L(".realtime em.ok").waitFor();
  await L(".realtime.stale").waitFor({ timeout: 11000 });
  assert.match(await text(".rtgrid"), /13,579/);
  updated = new Date().toISOString();
  await L(".realtime em.ok").waitFor();
  console.log("stale + recovery passed");
  await page.goto(base + "/?view=capacity_kw&slot=17");
  await L(".inspect .rankrow").first().waitFor();
  assert.match(await text(".summary"), /7,176,144/);
  await page.goto(base + "/?view=map&slot=17");
  await L(".map.expanded").waitFor();
  await count(5000);
  await page.reload();
  await count(5000);
  console.log("direct links and repeated frames passed");
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
