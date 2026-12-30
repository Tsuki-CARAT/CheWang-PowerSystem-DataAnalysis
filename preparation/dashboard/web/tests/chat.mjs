import { chromium } from "playwright-core";
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
const browser = await chromium.launch({
  channel: process.env.BROWSER || "msedge",
  headless: true,
});
const page = await browser.newPage({ viewport: { width: 1366, height: 768 } });
page.setDefaultTimeout(6000);
const url = "http://127.0.0.1:8196/chat";
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const l = (s) => page.locator(s);
const click = (s) => l(s).first().click();
const shot = async (name) => {
  await page.waitForTimeout(450);
  await page.screenshot({ path: ".cache/shots/" + name + ".png" });
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  );
};
const ask = async (n) => {
  await l(".examples button").nth(n).click();
  await page.getByLabel("输入问题").press("Enter");
  await l(".activeTurn .process pre").waitFor({ state: "attached" });
};
try {
  await mkdir(".cache/shots", { recursive: true });
  await page.goto(url);
  await l(".newChat").waitFor();
  await shot("chat-empty");
  await ask(0);
  await click(".result .link");
  await ask(2);
  assert.equal(await l(".thread").count(), 1);
  assert.equal(await l(".feed article").count(), 2);
  await click(".newChat");
  assert.equal(await l(".feed article").count(), 0);
  await ask(3);
  await l(".single").waitFor();
  await click(".newChat");
  await ask(1);
  await l(".result .plot canvas").waitFor();
  await shot("chat-1366");
  await click(".newChat");
  await ask(4);
  await page.mouse.move(1, 1);
  await shot("chat-week");
  const summary = await l(".insight").boundingBox();
  const composer = await l(".composer").boundingBox();
  assert.ok(
    summary.y + summary.height <= composer.y,
    "Seven-day summary fits above composer",
  );
  assert.equal(await l(".result details, .result pre").count(), 0);
  assert.doesNotMatch(await l(".result").innerText(), /执行记录|SQL/);
  assert.equal(
    await l(".activeTurn .processHead").getAttribute("aria-expanded"),
    "false",
  );
  const positions = await l(
    ".activeTurn .bubble, .activeTurn .process, .replyLead, .inlineReport .dataScroll, .insight",
  ).evaluateAll((elements) =>
    elements.map((el) => el.getBoundingClientRect().top),
  );
  assert.equal(positions.length, 5);
  assert.ok(positions.every((y, i) => !i || y > positions[i - 1]));
  assert.equal(
    await l(
      ".activeTurn .process + .inlineReport .replyLead ~ .dataScroll + .insight",
    ).count(),
    1,
  );
  await click(".processHead");
  await l(".activeTurn .process pre").waitFor();
  await shot("chat-process");
  await click(".processHead");
  await l(".activeTurn .process pre").waitFor({ state: "hidden" });
  await click(".removeThread");
  await click(".confirmRemove");
  await l(".inlineReport").waitFor();

  assert.equal(await l(".inlineReport tbody tr").count(), 5);
  await click(".processHead");
  await l(".activeTurn .process pre").waitFor();
  await click(".processHead");
  const handle = l(".resizeResult");
  const start = await handle.boundingBox();
  const initial = await l(".result").boundingBox();
  await page.mouse.move(start.x + start.width / 2, start.y + start.height / 2);
  await page.mouse.down();
  await page.mouse.move(start.x - 105, start.y + 100, { steps: 5 });
  await page.mouse.up();
  assert.ok((await l(".result").boundingBox()).width > initial.width + 80);
  await shot("chat-drag");
  await handle.dblclick();
  assert.ok(
    Math.abs((await l(".result").boundingBox()).width - initial.width) < 2,
  );
  await handle.press("ArrowLeft");
  assert.ok((await l(".result").boundingBox()).width > initial.width);
  await handle.press("Home");
  await click('[title="放大分析结果"]');
  assert.ok((await l(".result").boundingBox()).width > 1300);
  await shot("chat-max");
  await page.keyboard.press("Escape");
  assert.ok(await l(".conversation").isVisible());
  await click('[title="隐藏分析结果"]');
  assert.equal(await l(".result").count(), 0);
  assert.ok((await l(".conversation").boundingBox()).width > 1050);
  await page.reload();
  await l(".showResult").waitFor();
  await shot("chat-hidden");
  await click(".showResult");
  await l(".result .plot canvas").waitFor();

  const columns = await page
    .locator(".historyRail, .conversation, .result")
    .evaluateAll((elements) =>
      elements.map((el) => el.getBoundingClientRect().top),
    );
  assert.equal(new Set(columns).size, 1);
  await page.setViewportSize({ width: 1920, height: 1080 });
  await shot("chat-v2");
  await l(".switcher button").last().click();
  assert.equal(await l(".result tbody tr").count(), 5);
  await click(".switcher button");
  await l(".result .plot canvas").waitFor();
  await l(".thread").last().click();
  await l(".result .plot canvas").waitFor();
  assert.match(await l(".result h3").innerText(), /杨浦/);
  await l(".search input").fill("负载率");
  assert.equal(await l(".thread").count(), 1);
  await click(".thread");
  await l(".single").waitFor();
  await l(".search input").fill("");
  await l(".historyFilter button").last().click();
  assert.equal(await l(".thread").count(), 1);
  await click(".thread");
  assert.match(await l(".result h3").innerText(), /充电桩数量最多/);
  await page.reload();
  await l(".gold").first().waitFor();
  assert.match(await l(".result h3").innerText(), /充电桩数量最多/);
  await click(".historyRail h2 button");
  await l(".showHistory").waitFor();
  await click(".showHistory");
  await l(".newChat").waitFor();
  await page.setViewportSize({ width: 390, height: 844 });
  await shot("chat-mobile");
  await click(".thread");
  await l(".showHistory").waitFor();
  await shot("chat-mobile-main");
  await click('[title="放大分析结果"]');
  await shot("chat-phone-full");
  await click('[title="隐藏分析结果"]');
  await l(".showResult").waitFor();
  await click(".showResult");
  await l(".result").waitFor();
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.setViewportSize({ width: 1366, height: 768 });
  await click(".showHistory");
  await click(".newChat");
  const long = "上海市".repeat(120) + "充电量最高的5个街道";
  await l("textarea").fill(long);
  await l("textarea").press("Enter");
  await l(".activeTurn .process pre").waitFor({ state: "attached" });
  await shot("chat-long");
  await page.evaluate(() => {
    localStorage.cpwHistory = JSON.stringify([
      { q: "旧问题", conclusion: "旧回答", star: true },
    ]);
    sessionStorage.clear();
  });
  await page.reload();
  await l(".thread").waitFor();
  assert.equal(await l(".result h3").innerText(), "旧问题");
  await ask(1);
  await page.reload();
  await l(".activeTurn .process pre").waitFor({ state: "attached" });
  assert.equal(await l(".feed article").count(), 2);
  await click(".newChat");
  await ask(4);
  assert.equal(await l(".inlineReport tbody tr").count(), 7);
  assert.match(
    await l(".replyLead").innerText(),
    /2026-09-02.*最高.*2,569,595\.97/,
  );
  assert.match(
    await l(".insight").innerText(),
    /2026-09-01.*日均.*2,414,574\.83/,
  );
  await shot("chat-daily");
  await l(".removeThread").last().click();
  await page.keyboard.press("Escape");
  assert.equal(await l(".thread").count(), 2);
  await l(".removeThread").last().click();
  await shot("chat-remove");
  await click(".confirmRemove");
  assert.equal(await l(".thread").count(), 1);
  assert.match(await l(".result h3").innerText(), /哪一天/);
  await page.reload();
  await l(".thread").waitFor();
  assert.equal(await l(".thread").count(), 1);
  await click(".removeThread");
  await click(".confirmRemove");
  assert.equal(await l(".thread").count(), 0);
  await l(".welcome").waitFor();
  await page.reload();
  await l(".noHistory").waitFor();
  assert.equal(await l(".thread").count(), 0);
  assert.deepEqual(errors, []);
  console.log(
    "history, multi-turn context, switch, favorites, filter, reload, charts, responsive and legacy passed",
  );
} finally {
  await browser.close();
}
