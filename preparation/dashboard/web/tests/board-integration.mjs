import { createServer } from "vite";
import { chromium } from "playwright-core";
import fs from "node:fs";
import assert from "node:assert/strict";
const dir = ".runtime/18.6/",
  host = "127.0.0.1",
  port = 18285,
  base = "http://" + host + ":" + port;
const official = "http://127.0.0.1:18460";
Object.assign(process.env, {
  CPW_API: official,
  CPW_MODEL: official,
  CPW_STREAM: official,
});
fs.mkdirSync(dir, { recursive: true });
const server = await createServer({
  server: { host, port, strictPort: true, open: false },
  plugins: [
    {
      name: "read-only-test",
      configureServer(s) {
        s.middlewares.use((req, res, next) => {
          if (
            req.url.startsWith("/api/") &&
            (req.method !== "GET" || /\/api\/v1\/(chat|agent)\//.test(req.url))
          ) {
            res.writeHead(405);
            res.end();
            return;
          }
          next();
        });
      },
    },
  ],
});
let browser;
try {
  await server.listen();
  browser = await chromium.launch({ channel: "msedge", headless: true });
  const page = await browser.newPage({
    viewport: { width: 1920, height: 1080 },
  });
  page.setDefaultTimeout(15000);
  const errors = [];
  page.on("pageerror", (e) => {
    errors.push(e.message);
    console.error(e.message);
  });
  page.on("response", (r) => {
    if (r.status() >= 400)
      console.log("http", r.status(), r.url().slice(0, 120));
  });
  const L = (s) => page.locator(s),
    go = async (path) => {
      await page.goto(base + path);
    },
    pause = async (ms = 350) => page.waitForTimeout(ms);
  const snap = async (n) => {
    await pause(550);
    await page.screenshot({ path: dir + n + ".png" });
  };
  const dimensions = async (s) =>
    page
      .locator(s)
      .evaluateAll((els) =>
        els.map((e) => [
          e.className,
          e.clientWidth,
          e.clientHeight,
          e.scrollWidth,
          e.scrollHeight,
        ]),
      );

  const checks = [];
  const mark = (label) => {
    checks.push(label);
    console.log("PASS", label);
  };
  const wait = async (sel, part) =>
    page.waitForFunction(
      ([s, t]) => document.querySelector(s)?.innerText.includes(t),
      [sel, part],
    );
  const range = async (n) =>
    L('input[aria-label="时间轴"]').evaluate((el, v) => {
      el.value = String(v);
      el.dispatchEvent(new Event("input", { bubbles: true }));
    }, n);
  const fit = async (selector) => {
    // Windows may deliver resize after the first composited frame during a cold build.
    await page.waitForFunction(() => {
      const stage = document.querySelector(".stage").getBoundingClientRect();
      const scale = Math.min(innerWidth / 1920, innerHeight / 1080);
      return (
        Math.abs(stage.width - 1920 * scale) < 1 &&
        Math.abs(stage.height - 1080 * scale) < 1
      );
    });
    const overflow = await page.locator(selector).evaluateAll((nodes) =>
      nodes
        .filter((n) => {
          const r = n.getBoundingClientRect();
          return (
            r.x < -1 ||
            r.y < -1 ||
            r.right > innerWidth + 1 ||
            r.bottom > innerHeight + 1 ||
            n.scrollWidth > n.clientWidth + 2 ||
            n.scrollHeight > n.clientHeight + 2
          );
        })
        .map((n) => [
          n.className,
          n.clientWidth,
          n.scrollWidth,
          n.clientHeight,
          n.scrollHeight,
        ]),
    );
    assert.deepEqual(
      overflow,
      [],
      selector + " overflow " + JSON.stringify(overflow),
    );
  };
  const requests = [];
  page.on("request", (r) => {
    if (r.url().includes("/api/")) requests.push(r.method() + " " + r.url());
  });
  await go("/?slot=72");
  await L('[data-count="5000"]').waitFor();
  await wait(".windows", "255");
  await wait(".pair-row", "170,906");
  assert.equal(await L(".rank .rankrow").count(), 16);
  assert.equal(await L(".ranks .rankrow").count(), 10);
  assert.equal(await L(".windows button").count(), 4);
  assert.match(await L(".scores").innerText(), /46.08%/);
  for (const [i, val] of ["170,906.0", "333,959", "13,862"].entries()) {
    const cells = await L(".pair-row").nth(i).locator("b").allInnerTexts();
    assert.deepEqual(cells, [val, val, "0"]);
  }
  mark("P1 same-window comparison and model baseline");
  for (const [width, height] of [
    [1366, 768],
    [1920, 1080],
    [2560, 1440],
  ]) {
    await page.setViewportSize({ width, height });
    await pause();
    await fit(
      ".stage,.footcharts,.footcharts .panel,.predict-body,.scores,.rtcontent,.pair-row,.windows button,.workspace,.rank,.ranks,.quality",
    );
    await snap("p1-" + width);
    mark("P1 " + width + "x" + height);
  }
  await page.setViewportSize({ width: 1920, height: 1080 });
  for (let i = 0; i < 6; i++) {
    await L(".help").nth(i).click();
    await wait(".tip", "dt=20260907");
    assert.match(await L(".tip").innerText(), /cpw_app\.ads_/);
    await fit(".tip");
    await L(".help").nth(i).click();
  }
  mark("six KPI lineage popovers");
  await L("footer .tool").click();
  await L('[data-count="28110"]').waitFor();
  await wait(".kpis", "3.12%");
  await L(".help").last().click();
  await wait(".tip", "ads_quality");
  await snap("kpi-help");
  await L(".help").last().click();
  await L(".rank .rankrow").first().click();
  await L(".map .chip").waitFor();
  await L(".map .chip").click();
  await L(".supply .tablebody .srow").nth(1).click();
  await L(".detail .link").waitFor();
  assert.equal(await L(".detail>div").count(), 8);
  await range(72);
  await L(".grid-tabs button").last().click();
  await L(".step-row b").first().waitFor();
  await fit(".detail,.step-row");
  await L(".detail h2 button").click();
  await L("footer .play").click();
  await page.waitForFunction(
    () => Number(new URL(location.href).searchParams.get("slot")) >= 73,
  );
  await L("footer .play").click();
  await range(72);
  await wait(".windows", "255");
  mark(
    "day snapshot, area selection, supply grid detail and timeline playback",
  );
  await L(".forecast.mini .link").click();
  await wait(".forecast h3", "934");
  await L(".windows button").nth(1).click();
  await L(".alertrow").first().click();
  await wait(".input-label", "输入 17:45");
  assert.equal(new URL(page.url()).searchParams.get("slot"), "74");
  await wait(".forecast h3", "条预警");
  assert.equal(await L(".step-row:not(.step-head)").count(), 4);
  mark("H2 alert keeps slot72 origin when map targets slot74");
  await go("/forecast?slot=72&grid=103_132");
  await wait(".trajectory", "90.75");
  await wait(".forecast h3", "934");
  for (const [width, height] of [
    [1366, 768],
    [1920, 1080],
    [2560, 1440],
  ]) {
    await page.setViewportSize({ width, height });
    await pause();
    await fit(".stage,.panel.forecast,.detail,.step-row,.windows button");
    await snap("forecast-" + width);
    mark("forecast " + width + "x" + height);
  }
  await page.setViewportSize({ width: 1920, height: 1080 });
  await L(".forecast h3 .tool").click();
  const threshold = L(".forecast .rule input").last();
  await threshold.fill("95");
  await threshold.blur();
  await wait(".forecast h3", "571");
  await wait(".input-label", "试算");
  await threshold.fill("80");
  await threshold.blur();
  await wait(".forecast h3", "934");
  await wait(".input-label", "正式阈值");
  mark("readonly queue trial and return to official 934/571/934");
  await go("/forecast?slot=72&grid=100_119");
  await wait(".trajectory", "24.42");
  const switchModel = async (i) => L(".model-switch button").nth(i).click();
  await switchModel(1);
  await wait(".trajectory", "22.64");
  await wait(".trajectory", "5/6");
  await switchModel(0);
  await wait(".trajectory", "24.42");
  await L(".grid-tabs button").first().click();
  assert.equal(await L(".detail>div").count(), 8);
  await L(".grid-tabs button").last().click();
  await wait(".trajectory", "24.42");
  mark("v5 and full82 with separate coverage, snapshot tab");
  await range(95);
  await wait(".input-label", "23:30");
  assert.equal(
    await L(".step-row small").filter({ hasText: "超出回放日" }).count(),
    3,
  );
  await range(96);
  await wait(".input-label", "23:45");
  await wait(".forecast h3", "超出回放日");
  assert.equal(
    await L(".step-row small").filter({ hasText: "超出回放日" }).count(),
    4,
  );
  await L("footer .tool").click();
  await wait(".input-label", "前日");
  await wait(".mapstate", "00:00");
  assert.equal(
    await L(".step-row:not(.step-head) b").first().innerText(),
    "00:00",
  );
  mark("slot95/96 outside replay and slot0 previous day");
  for (const [grid, reason] of [
    ["100_127", "均缺测"],
    ["100_134", "负荷输入缺测"],
  ]) {
    await go("/forecast?slot=72&grid=" + grid);
    await switchModel(0);
    await wait(".trajectory", "cpw-dws-v5");
    await switchModel(1);
    await wait(".trajectory", reason);
    assert.ok(!/两项均未/.test(await L(".trajectory").innerText()));
    await snap("partial-" + grid);
  }
  mark("full82 missing and partial inputs");

  const outlookPattern = "**/api/v1/forecast/grids/*/outlook?*";
  await page.route(outlookPattern, (r) =>
    r.fulfill({ status: 503, json: { detail: "test" } }),
  );
  await switchModel(0);
  await wait(".outlook-message", "暂不可用");
  assert.equal(await L(".trajectory").count(), 0);
  await page.unroute(outlookPattern);
  await L(".outlook-message button").click();
  await wait(".trajectory", "cpw-dws-v5");
  await page.route(outlookPattern, async (r) => {
    if (r.request().url().includes("model=full82")) {
      await pause(600);
      await r.fulfill({ status: 409, json: { detail: "test" } });
    } else await r.continue();
  });
  await switchModel(1);
  await pause(100);
  await switchModel(0);
  await wait(".trajectory", "cpw-dws-v5");
  await pause(850);
  assert.match(await L(".trajectory").innerText(), /cpw-dws-v5/);
  await page.unroute(outlookPattern);
  mark("injected 503, retry and stale 409 after model switch");
  await go("/?dt=2026-09-06");
  await wait(".forecast", "回放仅覆盖");
  await L('[data-count="28110"]').waitFor();
  mark("date without forecast keeps historical layer");
  await go("/history");
  await L(".week").waitFor();
  await L('[data-count="28110"]').waitFor();
  await go("/realtime");
  await wait(".pair-row", "170,906");
  await L(".realtime.stale").waitFor();
  await fit(".stage,.realtime,.rtcontent");
  mark("history and stale official realtime pages");
  const current = "**/api/v1/realtime/current*";
  await page.route(current, (r) =>
    r.fulfill({
      json: {
        data: { last_update: null, realtime: null, alerts: [] },
        meta: { status: "waiting", source_mode: "ods_replay" },
      },
    }),
  );
  await go("/realtime");
  await wait(".realtime", "等待数据");
  assert.ok(!(await L(".rtgrid").innerText()).includes("170,906"));
  await page.unroute(current);
  await page.route(current, (r) =>
    r.fulfill({ status: 503, json: { detail: "test" } }),
  );
  await go("/realtime");
  await wait(".realtime", "接口离线");
  await page.unroute(current);
  mark("injected waiting and disconnected realtime");
  await page.route("**/api/v1/**", async (r) => {
    const u = new URL(r.request().url());
    if (
      u.pathname === "/api/v1/realtime/current" ||
      u.searchParams.get("source") === "realtime" ||
      u.pathname === "/api/v1/rules"
    ) {
      assert.equal(r.request().method(), "GET");
      const response = await r.fetch({
        url: "http://127.0.0.1:8322" + u.pathname + u.search,
      });
      await r.fulfill({ response });
    } else await r.continue();
  });
  await go("/realtime");
  await L(".demoProgress").waitFor();
  await L(".realtime .tablebody .compare").first().waitFor();
  await fit(".stage,.realtime,.rtcontent");
  await snap("demo-realtime");
  const sourceState = await L(".realtime h2").innerText();
  await go("/?slot=72");
  await wait(".realtime.mini", "演示");
  await wait(".windows", "255");
  await fit(".rtcontent,.realtime.mini");
  await snap("demo-home");
  mark("isolated demo 8322 read-only layout " + sourceState);
  assert.ok(requests.every((r) => r.startsWith("GET ")));
  assert.deepEqual(errors, []);
  fs.writeFileSync(
    dir + "checks.json",
    JSON.stringify(
      {
        checks,
        apiCalls: requests.length,
        methods: [...new Set(requests.map((r) => r.split(" ")[0]))],
        errors,
      },
      null,
      2,
    ),
  );
  console.log("passed", checks.length, "read-only calls", requests.length);
  assert.deepEqual(errors, []);
} finally {
  await browser?.close();
  await server.close();
}
