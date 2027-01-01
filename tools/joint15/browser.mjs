import {createRequire} from "node:module";
import {fileURLToPath} from "node:url";
import fs from "node:fs";
import assert from "node:assert/strict";
process.chdir(fileURLToPath(new URL("../../preparation/dashboard/web/",import.meta.url)));
const {chromium}=createRequire(process.cwd()+"/package.json")("playwright-core");
const base="http://127.0.0.1:18772";
const name=process.argv[2];
assert.match(name,/^[a-z0-9_-]+$/i);
const folder=".runtime/18.15/"+name+"/";
const out=folder+"browser/";
fs.mkdirSync(out,{recursive:true});
const b=await chromium.launch({channel:"msedge",headless:true});
const p=await b.newPage({viewport:{width:1920,height:1080}});
p.setDefaultTimeout(16000);
const errors=[];
p.on("pageerror",e=>errors.push(e.name));
p.on("response",r=>{if(r.url().startsWith(base+"/api/")&&r.status()>=400) errors.push([new URL(r.url()).pathname,r.status()])});
const L=s=>p.locator(s);
const get=async path=>(await(await p.request.get(base+"/api/v1/"+path)).json());
const ask=async q=>{
 const f=p.getByLabel("输入问题");
 await f.fill(q);
 const next=p.waitForResponse(r=>r.url().endsWith("/ask"));
 await f.press("Enter");
 const a=await(await next).json();assert.equal(a.status,"ok",a.answer);
 return a;
};
const record=x=>fs.appendFileSync(out+"visits.jsonl",JSON.stringify(x)+"\n");
const snap=async label=>{await p.waitForTimeout(400);await p.screenshot({path:out+label+".png"})};
try{
 assert.equal((await get("joint-health")).service,"joint15");
 const t0=Date.now();
 for(let n=0;n<20;n++){
  if(fs.existsSync(folder+"timers.txt"))break;
  const row={ms:Date.now(),n};
  await p.goto(base+"/history");
  await L(".week").filter({hasText:"七日充电量"}).waitFor();
  await L('.historyfilter select[aria-label="行政区筛选"] option').nth(16).waitFor({state:"attached"});
  row.areas=await L('.historyfilter select[aria-label="行政区筛选"] option').count()-1;
  assert.equal(row.areas,16);
  if(!n)await snap("history");
  for(const [m,val,total] of [["full82","22.64",700],["v5","24.42",934]]){
    await p.goto(base+"/forecast?slot=72&grid=100_119");
    await L(".forecast-pick").selectOption(m);
    await L(".trajectory").filter({hasText:val}).waitFor();
    await L(".forecast:not(.mini) h3").filter({hasText:total+" 条预警"}).waitFor();
    if(!n)await snap(m);
    await L("nav button").last().click();
    const a=await ask("2026-09-07 网格100_119 slot72下一时段预测负荷");
    assert.equal(a.trace.forecast_model,m);
    assert.equal(a.rows[0].kW.toFixed(2),val);
    await L(".answer-origin").filter({hasText:a.trace.release_id}).last().waitFor();
    row[m]={kw:a.rows[0].kW.toFixed(2),release:a.trace.release_id,alerts:total};
    if(!n)await snap("chat-"+m);
  }
  await p.goto(base+"/realtime");
  await L(".demoProgress").filter({hasText:"每窗 90 次采样"}).waitFor();
  await L(".realtime h2").filter({hasText:"实时运行中"}).waitFor();
  const current=async()=> (await get("realtime/current")).data;
  const seq=(await current()).demo.sequence_no;
  await p.waitForFunction(s=>Number((document.querySelector('.demoProgress')?.textContent.match(/完成序号\s*([\d,]+)/)?.[1]||"0").replaceAll(",",""))>s,seq);
  const x=await current();
  await L("nav button").last().click();
  const r=await ask("全市最新完整窗口实时充电负荷是多少？");
  const y=await current();
  assert.ok(JSON.stringify(r.trace.requests).includes("cpw_s5lab.rt_window"));
  assert.equal(x.demo.sequence_no,y.demo.sequence_no);
  assert.equal(y.realtime.charge_load,r.rows[0]["窗口负荷(kW)"]);
  assert.equal(y.slot,r.link.slot);
  row.live={seq:y.demo.sequence_no,slot:y.slot,kw:y.realtime.charge_load};
  if(!n)await snap("chat-live");
  assert.deepEqual(errors,[]);
  row.done=Date.now();record(row);
  console.log("Browser",n,row.live.seq,row.full82.kw,row.v5.kw);
  if(process.argv.includes("--once"))break;
  while(Date.now()<t0+(n+1)*92000 && !fs.existsSync(folder+"timers.txt"))await p.waitForTimeout(2000);
 }
}catch(e){
 console.log("failure",errors,e.message.slice(0,290), (await L("body").innerText()).slice(0,420));
 await snap("diagnostic");
 record({error:e.name,ms:Date.now(),errors});process.exitCode=1;
}finally{await b.close()}
