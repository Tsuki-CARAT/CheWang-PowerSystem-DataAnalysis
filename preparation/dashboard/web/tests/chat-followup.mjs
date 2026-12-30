import { chromium } from "playwright-core";
import assert from "node:assert/strict";

const browser = await chromium.launch({
  channel: process.env.BROWSER || "msedge",
  headless: true,
});
const page = await browser.newPage({ viewport: { width: 1366, height: 768 } });
page.setDefaultTimeout(12000);
const input = page.getByLabel("输入问题");
try {
  await page.goto(process.env.CPW_TEST_URL || "http://127.0.0.1:8196/chat");
  await page.evaluate(() => {
    localStorage.clear();
    sessionStorage.clear();
  });
  await page.reload();
  await input.fill("上海市网格负荷");
  await input.press("Enter");
  const card = page.locator(".follow-up-card");
  await card.waitFor();
  assert.match(await card.innerText(), /要查询哪一个网格/);
  assert.match(await card.innerText(), /格式为/);
  assert.ok((await card.locator(".follow-up-option").count()) >= 1);
  const cardBox = await card.boundingBox();
  const footerBox = await card.locator(".follow-up-footer").boundingBox();
  assert.ok(cardBox && footerBox);
  assert.ok(footerBox.y >= cardBox.y);
  assert.ok(footerBox.y + footerBox.height <= cardBox.y + cardBox.height + 1);
  assert.ok(await card.getByRole("button", { name: /自行输入回复/ }).isVisible());
  assert.equal(await page.getByLabel("输入问题").getAttribute("readonly"), "");

  await card.locator(".follow-up-option").first().click();
  await page.waitForFunction(() => {
    const turns = JSON.parse(localStorage.cpwHistory || "[]");
    return turns.length >= 2 && turns.at(-1)?.request?.includes("补充条件：");
  });
  await page.locator(".inlineReport").waitFor();
  assert.ok((await page.locator(".inlineReport tbody tr").count()) >= 1);
  assert.equal(await page.locator(".follow-up-card").count(), 0);
  let saved = await page.evaluate(() => JSON.parse(localStorage.cpwHistory));
  assert.match(saved.at(-1).request, /上海市网格负荷/);
  assert.match(saved.at(-1).request, /\d+_\d+/);
  await page.locator(".feed article").first().locator(".bubble").click();
  assert.equal(await page.locator(".follow-up-card").count(), 0);

  // Repeat the same question in the same thread. Cancelling this new round
  // must leave the previously resolved round unchanged.
  await page.getByLabel("输入问题").fill("上海市网格负荷");
  await page.getByLabel("输入问题").press("Enter");
  const sameThreadCancel = page.locator(".follow-up-card");
  await sameThreadCancel.waitFor();
  await sameThreadCancel.getByRole("button", { name: "取消本轮追问" }).click();
  await sameThreadCancel.waitFor({ state: "detached" });
  saved = await page.evaluate(() => JSON.parse(localStorage.cpwHistory));
  const sameThreadClarifications = saved.filter(
    (turn) => turn.status === "clarify" && turn.thread === saved[0].thread,
  );
  assert.ok(
    sameThreadClarifications.some(
      (turn) => turn.clarificationState === "resolved",
    ),
  );
  assert.ok(
    sameThreadClarifications.some(
      (turn) => turn.clarificationState === "cancelled",
    ),
  );

  await page.getByRole("button", { name: "新建对话" }).click();
  await page.getByLabel("输入问题").fill("上海市网格负荷");
  await page.getByLabel("输入问题").press("Enter");
  const customCard = page.locator(".follow-up-card");
  await customCard.waitFor();
  await customCard.getByRole("button", { name: /自行输入回复/ }).click();
  const editor = customCard.getByLabel("追问回复");
  const editorBox = await editor.boundingBox();
  assert.ok(editorBox && editorBox.y + editorBox.height <= (await page.evaluate(() => innerHeight)));
  await editor.fill("100_119");
  assert.equal(await page.getByLabel("输入问题").getAttribute("readonly"), "");
  await customCard.getByRole("button", { name: "发送", exact: true }).click();
  await page.locator(".inlineReport").waitFor();
  assert.ok((await page.locator(".inlineReport tbody tr").count()) >= 1);
  saved = await page.evaluate(() => JSON.parse(localStorage.cpwHistory));
  const followUp = saved.at(-1);
  assert.match(followUp.request, /上海市网格负荷/);
  assert.match(followUp.request, /100_119/);
  await page.locator(".feed article").first().locator(".bubble").click();
  assert.equal(await page.locator(".follow-up-card").count(), 0);

  await page.getByRole("button", { name: "新建对话" }).click();
  await page.getByLabel("输入问题").fill("上海市网格负荷");
  await page.getByLabel("输入问题").press("Enter");
  const second = page.locator(".follow-up-card");
  await second.waitFor();
  await second.getByRole("button", { name: "取消本轮追问" }).click();
  await second.waitFor({ state: "detached" });
  assert.equal(await page.locator(".follow-up-card").count(), 0);
  saved = await page.evaluate(() => JSON.parse(localStorage.cpwHistory));
  const clarificationTurns = saved.filter((turn) => turn.status === "clarify");
  assert.ok(clarificationTurns.some((turn) => turn.clarificationState === "resolved"));
  assert.ok(clarificationTurns.some((turn) => turn.clarificationState === "cancelled"));
  await page.reload();
  assert.equal(await page.locator(".follow-up-card").count(), 0);
  await page.evaluate(() => {
    localStorage.cpwHistory = JSON.stringify([
      {
        turnId: "legacy-parent",
        thread: "legacy-thread",
        q: "上海市网格负荷",
        status: "clarify",
        clarificationCancelled: true,
        clarification: { question: "要查询哪一个网格？", options: [] },
        created: 1,
      },
      {
        turnId: "legacy-child",
        thread: "legacy-thread",
        q: "补充条件：100_119",
        request: "上海市网格负荷，补充条件：100_119",
        status: "ok",
        conclusion: "已返回",
        rows: [],
        created: 2,
      },
    ]);
    sessionStorage.cpwActiveTurn = "legacy-parent";
  });
  await page.reload();
  assert.equal(await page.locator(".follow-up-card").count(), 0);
  assert.match(await page.locator(".activeTurn").innerText(), /追问已完成/);
  console.log("structured follow-up card, in-card input, context preservation and cancel passed");
} finally {
  await browser.close();
}
