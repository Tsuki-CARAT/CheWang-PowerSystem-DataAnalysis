import { chromium } from "playwright-core";
import { mkdir } from "node:fs/promises";
const browser = await chromium.launch({
  channel: process.env.BROWSER || "msedge",
  headless: true,
});
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
page.on("pageerror", (e) => console.log(e.message));
page.on("console", (m) => {
  if (["warning", "error"].includes(m.type()))
    console.log(m.text().slice(0, 350));
});
page.on("response", (r) => {
  if (!r.ok() && r.status() != 304) console.log(r.status(), r.url());
});
await mkdir(".cache/shots", { recursive: true });
async function shot(name) {
  await page.waitForTimeout(650);
  console.log(
    name,
    await page.evaluate(() =>
      [...document.querySelectorAll("section,aside,header,footer,div")]
        .filter(
          (e) =>
            e.clientWidth &&
            e.scrollHeight > e.clientHeight + 2 &&
            !e.closest(".tablebody,.feed,.track"),
        )
        .map((e) => [e.className, e.scrollHeight - e.clientHeight])
        .slice(0, 10),
    ),
  );
  await page.screenshot({ path: ".cache/shots/" + name + ".png" });
}
try {
  await page.goto("http://127.0.0.1:8196/?edition=classic", {
    waitUntil: "networkidle",
  });
  await shot("classic");
  await page.goto("http://127.0.0.1:8196/", { waitUntil: "networkidle" });
  await shot("home");
  await page.locator(".tourStart").click();
  await page.locator(".theater").waitFor({ timeout: 5000 });
  await page.locator('[title="暂停巡演"]').click();
  await page.locator(".peakbox").waitFor();
  await shot("night");
  await page.locator(".theater .sceneList button").last().click();
  await page.locator(".peakbox").waitFor();
  await page.waitForTimeout(950);
  await shot("tour");
  await page.keyboard.press("Escape");
  await page.locator(".timeline input").fill("17");
  await page.setViewportSize({ width: 3104, height: 1816 });
  await shot("high");
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.locator("footer .tool").click();
  await page.locator(".maphead .seg button:last-child").click();
  await shot("district");
  await page.locator(".maphead .seg button:first-child").click();
  await page.locator(".timeline input").fill("17");
  await page.mouse.move(1, 1);
  await page.locator(".kpis>div").nth(2).click({ timeout: 3000 });
  await shot("capacity");
  await page.getByTitle("展开地图").click();
  await shot("map");
  await page.getByTitle("返回大屏").click();
  for (const [i, n] of [
    [3, "forecast"],
    [2, "realtime"],
    [1, "history"],
    [4, "chat"],
  ]) {
    await page.locator("nav button").nth(i).click();
    if (i === 4) await page.locator(".examples button").first().click();
    await page.waitForLoadState("networkidle");
    await shot(n);
  }
} finally {
  await browser.close();
}
