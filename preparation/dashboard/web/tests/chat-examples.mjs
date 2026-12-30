import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const browser = await chromium.launch({ channel: "msedge", headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(20000);
  let askRequests = 0;
  page.on("request", (request) => {
    if (request.url().endsWith("/ask")) askRequests += 1;
  });
  await page.goto("http://127.0.0.1:8197/chat");
  const input = page.getByLabel("输入问题");
  const cards = page.locator(".examples button");
  assert.equal(await cards.count(), 10);

  const multiTurn = cards.nth(9);
  assert.equal(await multiTurn.locator(".example-type").innerText(), "多轮对话");
  assert.equal(await multiTurn.locator(".example-question").innerText(), "浦东新区和杨浦区的桩数");
  await multiTurn.click();
  assert.equal(await input.inputValue(), "浦东新区和杨浦区的桩数");
  assert.equal(askRequests, 0, "Clicking an example must only fill the editor");
  assert.equal(await page.locator(".activeTurn").count(), 0);

  const response = page.waitForResponse((r) => r.url().endsWith("/ask"));
  await input.press("Enter");
  const payload = await (await response).json();
  assert.ok(["ok", "clarify"].includes(payload.status));
  assert.equal(askRequests, 1, "The explicit send action should issue one request");
  assert.deepEqual(
    await page.locator(".example-type").allInnerTexts(),
    ["日期分析", "街道排名", "复合查询", "复合查询", "依赖查询", "跨源查询",
      "三源联合", "条件分支", "联合问答", "多轮对话"],
  );
  await page.setViewportSize({ width: 390, height: 844 });
  const mobile = await page.evaluate(() => ({
    pageWidth: document.documentElement.scrollWidth,
    viewportWidth: window.innerWidth,
    composerHeight: document.querySelector(".composer").getBoundingClientRect().height,
    cardStripWidth: document.querySelector(".examples").clientWidth,
    cardContentWidth: document.querySelector(".examples").scrollWidth,
  }));
  assert.ok(mobile.pageWidth <= mobile.viewportWidth, "Card strip must not widen the page");
  assert.ok(mobile.composerHeight < 260, "Cards must stay compact on mobile");
  assert.ok(mobile.cardContentWidth > mobile.cardStripWidth, "Cards should scroll horizontally on narrow screens");
  console.log("PASS example cards fill without sending and omit category text from the question");
} finally {
  await browser.close();
}
