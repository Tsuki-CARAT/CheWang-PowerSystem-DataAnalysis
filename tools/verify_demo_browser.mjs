import assert from "node:assert/strict";
import { createRequire } from "node:module";
import fs from "node:fs";
import { fileURLToPath } from "node:url";
const require = createRequire(new URL("../preparation/dashboard/web/package.json", import.meta.url));
const { chromium } = require("playwright-core");
const browser = await chromium.launch({ channel: "msedge", headless: true });
const mode = process.argv[2] || "running";
const errors = [];
try {
  const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
  page.on("pageerror", e => errors.push(e.message));
  await page.goto("http://127.0.0.1:8198/realtime");
  await page.getByText("隔离循环演示 · ODS 派生数据 · 非当前真实采集", {exact:true}).waitFor();
  const panel = page.locator("section.realtime").filter({has:page.locator(".rtcontent")});
  await panel.locator("h2 em").filter({hasText:mode === "stale" ? "断流" : "实时运行中"}).waitFor({timeout:60000});
  const value = await panel.innerText();
  assert.equal(await page.getByText("隔离循环演示 · 实时数据来自演示库 · 历史、预测、智能问数查询正式数据", {exact:true}).count(),0,"Removed bottom banner must stay absent");
  assert.match(value, /充电负荷/);
  assert.match(value, /在线桩/);
  assert.equal(await panel.getByText("地图数据不可用", {exact:true}).count(),0);
  const samples = [];
  if (mode === "fast") {
    await panel.getByText("5 秒快速演示 · 每窗 1 次等值采样",{exact:true}).waitFor();
    const deadline = Date.now()+30000;
    while(Date.now()<deadline && samples.length<4){
      const progress = await panel.locator(".demoProgress").innerText();
      const sequence = Number(progress.match(/完成序号\s+(\d+)/)?.[1]);
      if(!samples.some(s=>s.sequence===sequence)) samples.push({sequence,at:new Date().toISOString(),progress,value:await panel.locator(".rtgrid").innerText()});
      await page.waitForTimeout(300);
    }
    assert.equal(samples.length,4,"Four actual window changes should be visible within 30 seconds");
    assert.ok(new Set(samples.map(s=>s.value)).size>=3);
  }
  assert.deepEqual(errors, []);
  const dir = new URL("../implementation/history-api/.runtime/demo/", import.meta.url);
  await page.screenshot({path:fileURLToPath(new URL(`browser-${mode}.png`, dir)),fullPage:true});
  fs.writeFileSync(new URL(`browser-${mode}.json`, dir), JSON.stringify({status:"passed",mode,text:value,samples,errors},null,2));
  console.log(`PASS demo browser ${mode}`);
} finally {
  await browser.close();
}
