import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
process.chdir(fileURLToPath(new URL("../../preparation/dashboard/web/", import.meta.url)));
const {chromium}=createRequire(process.cwd()+"/package.json")("playwright-core");
import assert from 'node:assert/strict';
import fs from 'node:fs';
const b=await chromium.launch({channel:'msedge',headless:true});
const page=await b.newPage({viewport:{width:1600,height:900}});
const port=process.argv[2] || '18572';
assert.ok(['18572','18672'].includes(port));
const path=process.argv[2] ? '.runtime/18.10/'+port+'/' : '.runtime/18.9/';
fs.mkdirSync(path,{recursive:true});
const events=[],map=[],errors=[];
page.on('pageerror',e=>errors.push(e.name));
page.on('response',async res=>{
 if(res.url().includes('realtime/current') && res.ok()){
  const x=await res.json().catch(()=>null);if(!x)return;
  const d=x.data;
  events.push({ms:Math.round(performance.now()),seq:d.demo.sequence_no,slot:d.slot,kw:d.realtime.charge_load,delta:d.delta,state:x.meta.status});
 }
 if(res.url().includes('heatmap?') && res.url().includes('source=realtime') && res.ok()){
  const x=await res.json().catch(()=>null);if(!x)return;
  const d=x.data, rows=d.points;
  map.push({ms:Math.round(performance.now()),slot:d.slot,rows:rows.length,kw:Math.round(rows.reduce((a,v)=>a+(v.value??0),0)*10)/10,missing:rows.filter(x=>x.missing).length});
 }
});
try{
 await page.goto('http://127.0.0.1:'+port+'/realtime');
 await page.locator(".realtime h2").filter({hasText:"实时运行中"}).waitFor();
 await page.locator(".demoProgress").filter({hasText:"每窗 90 次采样"}).waitFor();
 await page.evaluate(()=>{
   window.frames90=[];
   const scan=()=>{
     const p=document.querySelector('.demoProgress').textContent;
     const seq=Number(p.match(/完成序号\s*([\d,]+)/)[1].replaceAll(",",""));
     if(seq!==window.frames90.at(-1)?.seq)window.frames90.push({seq,ms:Math.round(performance.now()),label:document.querySelector('.rtline').innerText,summary:document.querySelector('.rtcontent').innerText.slice(0,410)});
   };
   scan();new MutationObserver(scan).observe(document.querySelector(".rtcontent"),{subtree:true,characterData:true,childList:true});
 });
 await page.waitForFunction(()=>window.frames90.length>=8,null,{timeout:95000});
 await page.waitForTimeout(850);
 const frames=await page.evaluate(()=>window.frames90);
 const intervals=frames.slice(2).map((f,i)=>f.ms-frames[i+1].ms);
 const polls=events.slice(1).map((e,i)=>e.ms-events[i].ms);
 console.log(intervals,Math.max(...polls),events.length,map.length,errors);
 await page.screenshot({path:path+'live.png'});
 fs.writeFileSync(path+'browser.json',JSON.stringify({frames,intervals,events,polls,map,errors},null,2));
 assert.ok(frames.slice(1).every((f,i)=>f.seq===frames[i].seq+1));
 assert.ok(intervals.every(n=>n>0&&n<10000));assert.ok(Math.max(...polls)<5000);
 assert.ok(events.every(e=>e.state==='running'&&Object.values(e.delta).every(v=>v===0)));
 assert.ok(map.length>=7 && map.every(m=>m.rows===5000&&events.some(e=>e.slot===m.slot&&e.kw===m.kw)));
 assert.deepEqual(errors,[]);
}finally{await b.close()}
