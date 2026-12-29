// Run from implementation/history-api. Use the existing frontend Playwright installation.
import { createRequire } from "node:module";
import { resolve } from "node:path";
import { writeFileSync, mkdirSync } from "node:fs";
import assert from "node:assert/strict";
const { chromium } = createRequire(resolve("../../../CPW-Frontend-Integration/preparation/dashboard/web/package.json"))("playwright-core");
const browser = await chromium.launch({ channel:"msedge",headless:true });
const page = await browser.newPage({viewport:{width:1920,height:1080}});
const errors=[], frames=[], polls=[];
page.on("pageerror", e=>errors.push(e.message));
page.on("response", async r=>{
  if(r.status()>=400) console.log("HTTP",r.status(),r.url());
  const u=new URL(r.url());
  if(u.pathname.endsWith("/realtime/current")) polls.push(Date.now());
  if(u.searchParams.get("source")==="realtime") frames.push([Date.now(),u.searchParams.get("slot"),r.status()]);
});
const base="http://127.0.0.1:8197/realtime";
const rt=page.locator(".realtime:not(.mini)");
const shot=async name=>page.screenshot({path:"evidence/"+name+".png"});
const state=async()=>[(await rt.locator("em").innerText()),await rt.locator(".rtline").innerText(),await rt.locator(".rtgrid").innerText()];
const get=async path=>(await (await page.request.get("http://127.0.0.1:8197/api/v1/"+path)).json()).data;
page.setDefaultTimeout(14000);
try {
 mkdirSync("evidence",{recursive:true});
 await page.goto(base);
 await page.locator('[data-count="5000"]').waitFor();
 await rt.locator(".rule input").nth(2).waitFor();
 assert.match(await rt.innerText(),/ODS 派生回放/);
 assert.equal(await rt.locator(".rule input:disabled").count(),1);
 console.log("OPEN",await state(),frames);
 if(process.argv[2]==="watch"){
   const slot=Number(process.argv[3]);
   const stamp=(s)=>String(Math.floor((s-1)/4)).padStart(2,"0")+":"+String(((s-1)%4)*15).padStart(2,"0")+":00";
   const timeout=360000;
   await rt.locator("em.ok").waitFor({timeout});
   console.log("ACTIVE",await state());
   await rt.locator(".rtline").filter({hasText:stamp(slot)+" –"}).waitFor({timeout});
   await page.waitForFunction(s=>performance.getEntriesByType("resource").some(e=>e.name.includes("source=realtime")&&e.name.includes("slot="+s+"&")&&e.responseEnd>0),slot,{timeout:15000});
   await page.waitForTimeout(650);
   await page.locator('[data-count="5000"]').waitFor();
   const active=await state();
   console.log("CLOSED",active,frames.slice(-2));
   assert.equal(active[0],"实时运行中");
   await shot("p3-running-"+slot);
   await page.locator(".realtime.stale").waitFor({timeout:30000});
   const stale=await state();
   assert.deepEqual(stale.slice(1),active.slice(1));
   await shot("p3-stale-"+slot);
   console.log("STALE",stale, "max poll gap",Math.max(...polls.slice(1).map((v,i)=>v-polls[i])));
   writeFileSync("evidence/p3-"+slot+".json", JSON.stringify({active,stale,polls,frames,errors},null,2));
 } else if(process.argv[2]==="interact") {
   const before=await get("realtime/current");
   const original=Object.fromEntries((await get("rules")).rules.map(r=>[r.id,r.threshold]));
   const observations={slot:before.slot,original,changes:[]};
   const count=async()=>await rt.locator(".tablebody .compare").count();
   const n=await count();
   assert.equal(n,before.alerts.length);
   assert.equal(original["R-MISSING"],.05);
   assert.equal(original["R-CITY-PEAK"],230000);
   for (const [id,trial,expected] of [["R-MISSING",1,n-1],["R-CITY-PEAK",180000,n+1]]) {
     const rule=rt.locator(".rule").filter({hasText:id});
     const change=async(value,number)=>{
       const input=rule.locator("input");
       await input.fill(String(value));
       const [resp]=await Promise.all([
         page.waitForResponse(r=>r.url().endsWith("/rules/"+id)&&r.request().method()==="PATCH"),
         rule.locator("button").click()
       ]);
       assert.equal(resp.status(),200);
       await page.waitForFunction(n=>document.querySelectorAll(".realtime:not(.mini) .tablebody .compare").length===n, number);
       observations.changes.push({id,value,alerts:await count()});
       console.log(id,value,await count());
     };
     try {
       await change(trial,expected);
     } finally {
       if((await get("rules")).rules.find(r=>r.id===id).threshold===trial){
         try {await change(original[id],n)}
         finally {
           if((await get("rules")).rules.find(r=>r.id===id).threshold===trial){
             const response=await page.request.patch("http://127.0.0.1:8197/api/v1/rules/"+id,{data:{threshold:original[id]}});
             assert.equal(response.status(),200);
           }
         }
       }
     }
   }
   const first=before.alerts.find(a=>a.grid_id && !a.ack_at);
   const row=rt.locator(".tablebody .compare").filter({hasText:first.grid_id}).first();
   const btn=row.locator("button");
   const [ack]=await Promise.all([page.waitForResponse(r=>r.url().endsWith("/ack")),btn.click()]);
   assert.equal(ack.status(),200);
   await page.reload();
   await row.getByText("已读").waitFor();
   const saved=(await get("realtime/current")).alerts.find(a=>a.alert_id===first.alert_id);
   assert.equal(saved.ack_by,"dashboard");
   observations.ack=saved;
   console.log("persisted",saved);
   await page.locator('[data-count="5000"]').waitFor();
   await shot("p3-ack");
   await row.click();
   await page.locator(".detail .link").waitFor();
   const url=new URL(page.url());
   assert.equal(url.searchParams.get("slot"),String(first.slot));
   assert.equal(url.searchParams.get("grid"),first.grid_id);
   observations.location=page.url();
   console.log("located",page.url());
   await page.waitForTimeout(750);
   await shot("p3-located");
   writeFileSync("evidence/p3-interact.json",JSON.stringify(observations,null,2));
 } else {
   console.log("rules",await rt.locator(".rule").allTextContents(),"first rows",await rt.locator(".tablebody .compare").first().innerText());
   console.log("compare", (await rt.innerText()).slice(0,420));
   await shot("p3-check");
 }
 assert.deepEqual(errors,[]);
} finally {await browser.close()}
