import { chromium } from "playwright-core";
import assert from "node:assert/strict";
import fs from "node:fs";
const mode = process.argv[2] || "formal",
  port = mode === "formal" ? 18462 : 18472;
const base = "http://127.0.0.1:" + port,
  dir = ".runtime/18.6/";
const browser = await chromium.launch({ channel: "msedge", headless: true });
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
page.setDefaultTimeout(16000);
const errors = [],
  results = [];
page.on("pageerror", (e) => errors.push(e.message));
const L = (s) => page.locator(s),
  go = (path) => page.goto(base + path),
  snap = (n) => page.screenshot({ path: dir + n + ".png" });
const wait = (s, v) => L(s).filter({ hasText: v }).first().waitFor();
const question = "2026-09-07 网格100_119 slot72下一时段预测负荷";
async function ask(q, model) {
  const input = L('[aria-label="输入问题"]');
  await input.fill(q);
  const answer = page.waitForResponse((r) => r.url().endsWith("/ask"));
  await input.press("Enter");
  const response = await answer,
    res = await response.json();
  assert.equal(response.request().postDataJSON().context.forecast_model, model);
  console.log(q, model, res.status, res.answer.slice(0, 115));
  assert.equal(res.status, "ok");
  assert.equal(res.trace.forecast_model, model);
  await L('[aria-label="发送"] .spin').waitFor({ state: "hidden" });
  return res;
}
async function fit() {
  await page.waitForFunction(
    () =>
      Math.abs(
        document.querySelector(".stage").getBoundingClientRect().width -
          1920 * Math.min(innerWidth / 1920, innerHeight / 1080),
      ) < 1,
  );
  const nodes = await L(
    ".forecast h2,.forecast .scores,.forecast .windows button,.stage,.detail,.detail .step-row,.forecast .forecast-pick",
  ).evaluateAll((nodes) =>
    nodes
      .filter(
        (n) =>
          n.scrollWidth > n.clientWidth + 2 ||
          n.scrollHeight > n.clientHeight + 2 ||
          n.getBoundingClientRect().right > innerWidth + 1,
      )
      .map((n) => [
        n.className,
        n.clientWidth,
        n.scrollWidth,
        n.clientHeight,
        n.scrollHeight,
      ]),
  );
  assert.deepEqual(nodes, []);
}
try {
  if (mode === "formal") {
    await go("/forecast?slot=72&grid=100_119");
    for (const [m, kw, count] of [
      ["v5", "24.42", 934],
      ["full82", "22.64", 700],
      ["v5", "24.42", 934],
    ]) {
      if (m === "full82") await L(".model-switch button").last().click();
      else await L(".forecast-pick").selectOption(m);
      await wait(".trajectory", kw);
      await wait(".forecast h3", String(count));
      assert.equal(await L(".forecast-pick").inputValue(), m);
      if (m === "full82") {
        await page.reload();
        await wait(".trajectory", kw);
        await wait(".forecast h3", "700");
        for (const [width, height] of [
          [1366, 768],
          [2560, 1440],
          [1920, 1080],
        ]) {
          await page.setViewportSize({ width, height });
          await fit();
        }
        await snap("forecast-full82");
      }
      await L("nav button").last().click();
      await wait(".chat-model", m);
      const res = await ask(question, m);
      assert.equal(
        res.trace.model_version,
        m === "full82" ? "cpw-swin-full82-v1" : "cpw-swin-v5",
      );
      assert.equal(res.rows[0].slot, 73);
      assert.equal(res.rows[0].kW.toFixed(2), kw);
      assert.ok(res.answer.includes(kw));
      results.push([m, kw, count, res.trace.release_id]);
      await L(".activeTurn").waitFor();
      await page.waitForTimeout(500);
      await snap("chat-" + m);
      await L("button.back").click();
      await wait(".trajectory", kw);
    }
    await L(".forecast-pick").selectOption("full82");
    await wait(".trajectory", "22.64");
    await L("nav button").first().click();
    await wait(".forecast.mini", "full82");
    await wait(".windows", "197");
    await fit();
    await snap("home-full82");
  } else {
    await go("/realtime");
    await wait(".realtime h2", "隔离循环演示");
    await L(".demoProgress").waitFor();
    await snap("live-demo");
    await L("nav button").last().click();
    const res = await ask("全市最新完整窗口实时充电负荷是多少？", "v5");
    assert.equal(res.trace.realtime_source, "continuous_demo");
    assert.ok(res.answer.includes("隔离演示"));
    results.push([res.trace.realtime_source, res.answer]);
    await page.waitForTimeout(450);
    await snap("chat-demo");
  }
  assert.deepEqual(errors, []);
  fs.writeFileSync(
    dir + mode + "-browser.json",
    JSON.stringify({ results, errors }, null, 2),
  );
  console.log(results);
} catch (e) {
  console.log("page", page.url(), errors);
  await snap("fail-" + mode);
  throw e;
} finally {
  await browser.close();
}
