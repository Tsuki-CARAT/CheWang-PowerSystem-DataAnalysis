import {createRequire} from "node:module";
import {fileURLToPath} from "node:url";
process.chdir(fileURLToPath(new URL("../../preparation/dashboard/web/", import.meta.url)));
const {chromium}=createRequire(process.cwd()+"/package.json")("playwright-core");
import assert from "node:assert/strict";
import fs from "node:fs";
const p=".runtime/18.6-speed/";
const browser=await chromium.launch({channel:"msedge",headless:true});
const page=await browser.newPage({viewport:{width:1920,height:1080}});
const err=[];page.on('pageerror',e=>err.push(e.message));
const base="http://127.0.0.1:18572";
const L=s=>page.locator(s);
const ask=async q=>{
 const f=L('[aria-label="输入问题"]');
 await f.fill(q);
 const res=page.waitForResponse(r=>r.url().endsWith("/ask"));
 await f.press("Enter");
 const a=await (await res).json();assert.equal(a.status,"ok",a.answer);
 return a;
};
try{
 await page.goto(base+"/realtime");
 await L(".demoProgress").filter({hasText:"每窗 90 次采样"}).waitFor();
 await L(".realtime h2").filter({hasText:"实时运行中"}).waitFor();
 await page.evaluate(()=>{
    window.frames90=[];
    const scan=()=>{
      const progress=document.querySelector('.demoProgress').textContent;
      const seq=Number(progress.match(/完成序号\s*([\d,]+)/)[1].replaceAll(",",""));
      if(seq!==window.frames90.at(-1)?.seq)
        window.frames90.push({seq,ms:performance.now(),label:document.querySelector(".rtline").innerText,
                              kpi:document.querySelector(".rtcontent").innerText.slice(0,300)});
    };
    scan();new MutationObserver(scan).observe(document.querySelector(".rtcontent"),{subtree:true,characterData:true,childList:true});
 });
 await page.waitForFunction(()=>window.frames90.length>=9,null,{timeout:100000});
 const values=await page.evaluate(()=>window.frames90);
 const deltas=values.slice(2).map((r,i)=>Math.round(r.ms-values[i+1].ms));
 console.log(deltas);
 fs.writeFileSync(p+"ui.json",JSON.stringify({values,deltas,err},null,2));
 assert.ok(deltas.every(ms=>ms>0&&ms<10000));
 assert.ok(values.slice(1).every((v,i)=>v.seq===values[i].seq+1));
 await page.screenshot({path:p+"live.png"});
 const current=async()=> (await (await page.request.get(base+"/api/v1/realtime/current")).json()).data;
 const x=await current();
 await L("nav button").last().click();
 let r=await ask("全市最新完整窗口实时充电负荷是多少？");
 const y=await current();
 assert.equal(x.demo.sequence_no,y.demo.sequence_no);
 assert.equal(r.trace.realtime_source,"continuous_demo");
 assert.ok(JSON.stringify(r.trace.requests).includes("cpw_speed90."));
 assert.equal(y.realtime.charge_load,r.rows[0]["窗口负荷(kW)"]);
 assert.equal(y.slot,r.link.slot);
 console.log(r.answer);
 await page.waitForTimeout(600);
 await page.screenshot({path:p+"chat.png"});
 await page.goto(base+"/forecast?slot=72&grid=100_119");
 await L(".trajectory").filter({hasText:"24.42"}).waitFor();
 await L(".forecast-pick").selectOption("full82");
 await L(".trajectory").filter({hasText:"22.64"}).waitFor();
 await L("nav button").last().click();
 let f=await ask("2026-09-07 网格100_119 slot72下一时段预测负荷");
 assert.equal(f.trace.model_version,"cpw-swin-full82-v1");
 assert.equal(f.rows[0].kW.toFixed(2),"22.64");
 console.log(f.answer);
 assert.deepEqual(err,[]);
 fs.writeFileSync(p+"ui.json",JSON.stringify({values,deltas,err,answer:r.answer,forecast:f.answer},null,2));
}finally{await browser.close()}
