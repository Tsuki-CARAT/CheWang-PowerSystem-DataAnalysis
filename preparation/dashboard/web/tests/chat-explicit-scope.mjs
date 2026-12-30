import assert from "node:assert/strict";
import { chromium } from "playwright-core";
const browser = await chromium.launch({channel:"msedge",headless:true});
try {
  const page = await browser.newPage({viewport:{width:1440,height:900}});
  page.setDefaultTimeout(9000);
  const errors = [];
  page.on("pageerror",e=>errors.push(e.message));
  async function turn(action) {
    const wait=page.waitForResponse(r=>r.url().endsWith("/ask"));
    await action();
    const payload = await (await wait).json();
    console.log(payload.status,payload.answer,payload.scope,payload.trace.requests.length);
    if (payload.status === "clarify") {
      assert.equal(payload.trace.requests.length,0);
      assert.ok(!payload.sql && !payload.rows.length);
      await page.locator(".follow-up-card").waitFor();
    }
    return payload;
  }
  const choose = label=>turn(()=>page.locator(".follow-up-option").filter({hasText:label}).first().click());
  for (const [q,dt,region,count] of [
    ["17:45负荷最高的网格","2026-09-06","杨浦区",1],
    ["日充电量最高的5个街道","2026-09-05","全市",5],
  ]) {
    let a = await turn(()=>page.goto("http://127.0.0.1:8197/chat?q="+encodeURIComponent(q)));
    assert.equal(a.clarification.missing[0],"date");
    assert.ok(!a.scope.dt && !a.scope.district);
    assert.doesNotMatch(await page.locator(".chatDate").innerText(),/2026-09-07|上海市/);
    a=await choose(dt);
    assert.equal(a.clarification.missing[0],"location");
    assert.equal(a.scope.dt,dt);
    a=await choose(region);
    assert.equal(a.status,"ok");
    assert.equal(a.rows.length,count);
    assert.equal(a.scope.dt,dt);
    assert.ok(a.sql.includes(dt.replaceAll("-","")));
    assert.equal(a.trace.requests.length,1);
    if(count===1){assert.equal(a.scope.slot,72);assert.ok(a.sql.includes(region));}
    await page.locator(".follow-up-card").waitFor({state:"detached"});
  }
  assert.deepEqual(errors,[]);
  console.log("PASS explicit dates and locations");
} finally {await browser.close();}

