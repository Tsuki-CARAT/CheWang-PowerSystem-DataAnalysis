import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const browser = await chromium.launch({ channel: "msedge", headless: true });
try {
  const page = await browser.newPage({
    viewport: { width: 1440, height: 900 },
  });
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const card = page.locator(".follow-up-card");
  async function turn(action, missing) {
    const response = page.waitForResponse((r) => r.url().endsWith("/ask"));
    await action();
    const r = await (await response).json();
    console.log(r.status, r.answer, r.trace.requests.length, r.sql || "");
    if (missing) {
      assert.equal(r.status, "clarify");
      assert.deepEqual(r.clarification.missing, [missing]);
      assert.deepEqual(r.trace.requests, []);
      assert.ok(!r.sql && !r.rows.length);
      await card
        .getByRole("heading", { name: r.answer, exact: true })
        .waitFor();
    } else {
      assert.equal(r.status, "ok");
      assert.equal(r.trace.requests.length, 1);
      assert.equal(r.meta.placeholder, false);
      assert.equal(r.trace.read_only, true);
      await card.waitFor({ state: "detached" });
      await page.locator(".activeTurn .replyLead").waitFor();
      assert.ok(
        (await page.locator(".activeTurn .replyLead").innerText()).includes(
          r.answer,
        ),
      );
    }
    return r;
  }
  const ask = (q, field) =>
    turn(
      () => page.goto("http://127.0.0.1:8197/chat?q=" + encodeURIComponent(q)),
      field,
    );
  const choose = (label, field) =>
    turn(
      () =>
        card
          .locator(".follow-up-option")
          .filter({ hasText: label })
          .first()
          .click(),
      field,
    );
  async function write(value, field) {
    await card.locator(".follow-up-write").click();
    const editor = card.getByLabel("追问回复");
    await editor.fill(value);
    return turn(() => editor.press("Enter"), field);
  }
  function check(r, first, last, extreme = Math.max) {
    const dates = Array.from(
      { length: last - first + 1 },
      (_, i) => "2026-09-0" + (first + i),
    );
    assert.deepEqual(
      r.rows.map((row) => row.dt),
      dates,
    );
    assert.deepEqual(r.scope.date_range, [dates[0], dates.at(-1)]);
    assert.deepEqual(
      r.trace.partitions,
      dates.map((d) => d.replaceAll("-", "")),
    );
    assert.ok(
      r.sql.includes(
        "BETWEEN '2026090" + first + "' AND '2026090" + last + "'",
      ),
    );
    const best = extreme(...r.rows.map((row) => row.kWh));
    assert.equal(r.link.dt, r.rows.find((row) => row.kWh === best).dt);
    assert.ok(r.answer.includes(r.link.dt));
  }
  const q = "哪一天的电量最高";
  await ask(q, "date_range");
  const pending = await write("2026年9月1号到9月5号", "location");
  assert.deepEqual(pending.scope.date_range, ["2026-09-01", "2026-09-05"]);
  assert.ok(!pending.scope.dt && !pending.scope.district);
  assert.match(
    await page.locator(".chatDate").innerText(),
    /2026-09-01 至 2026-09-05/,
  );
  await page.reload();
  await card.waitFor();
  check(await choose("全市"), 1, 5);
  await ask(q, "date_range");
  await choose("课程7天", "location");
  check(await choose("全市"), 1, 7);
  await ask("哪天最高", "date_range");
  await write("2026-09-03至2026-09-05", "location");
  await choose("全市", "metric");
  check(await choose("日充电量"), 3, 5);
  await ask("哪一天电量最低", "date_range");
  await write("9月5日到9月1日", "date_range");
  await write("9月1日到5日", "location");
  await write("2026-09-06", "range_conflict");
  await choose("保留原范围", "location");
  const area = await choose("杨浦区");
  check(area, 1, 5, Math.min);
  assert.ok(area.sql.includes("杨浦区") && area.answer.includes("最低"));
  assert.deepEqual(errors, []);
  console.log("PASS date range clarifications via 8197");
} finally {
  await browser.close();
}
