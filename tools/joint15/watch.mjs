// Local integration test. Telemetry is emitted only by the dedicated instrumented build.
import fs from 'node:fs';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {join} from 'node:path';
const web = fileURLToPath(new URL('../../preparation/dashboard/web/',import.meta.url));
const {chromium}=createRequire(join(web,'package.json'))('playwright-core');
const name=process.argv[2]||'smoke';
const seconds=Number(process.argv[3]||35);
if(!/^[a-z0-9_-]+$/i.test(name)||!Number.isFinite(seconds)||seconds<12) throw Error('name and duration');
const dir=join(web,'.runtime','18.15',name);
fs.mkdirSync(dir,{recursive:true});
const file=fs.openSync(join(dir,'ui.jsonl'),'wx');
const write=(kind,data={})=>fs.writeSync(file,JSON.stringify({kind,ms:Date.now(),...data})+'\n');
const base='http://127.0.0.1:18772';
const browser=await chromium.launch({channel:'msedge',headless:true});
try {
  const page=await browser.newPage({viewport:{width:1920,height:1080}});
  const started=new WeakMap();
  page.on('request',req=>started.set(req,Date.now()));
  page.on('pageerror',e=>write('error',{type:e.name}));
  page.on('crash',()=>write('error',{type:'crash'}));
  page.on('requestfailed',r=>{
    if(r.url().startsWith(base+'/api/v1/'))write('failure',{reason:r.failure()?.errorText,route:new URL(r.url()).pathname});
  });
  page.on('response',async res=>{
    const url=new URL(res.url());
    const api=url.pathname;
    if(!res.url().startsWith(base+'/api/'))return;
    if(!res.ok())return write('http',{api,status:res.status()});
    const map=api.endsWith('/heatmap') && url.searchParams.get('source')==='realtime';
    const live=api.endsWith('/realtime/current');
    if(!map&&!live)return;
    try {
      const {data:d,meta:m}=await res.json();
      const duration=Date.now()-started.get(res.request());
      if(map){
        const rows=d.points;
        write('map',{duration,slot:d.slot??Number(url.searchParams.get('slot')),rows:rows.length,
          kw:Math.round(10*rows.reduce((a,v)=>a+(v.value??0),0))/10,missing:rows.filter(x=>x.missing).length});
      } else {
        const demo=d.demo;
        write('poll',{duration,seq:demo.sequence_no,slot:d.slot,kw:d.realtime.charge_load,
          state:m.status,delta:d.delta,source:d.window_updated_at,alertCount:d.realtime.alert_count,
          missing:d.realtime.missing_grids,ingest:demo.ingest.sample_interval,late:d.late_events,
          lab:m.provenance.some(x=>x.table==='cpw_s5lab.rt_window')});
      }
    } catch(e) {write('error',{type:'response-'+e.name});}
  });
  await page.exposeFunction('pushTiming',data=>write('draw',data));
  await page.addInitScript(()=>{
    let last=-1;
    addEventListener('cpw-painted',({detail})=>{
      if(last===detail.seq)return;
      last=detail.seq;
      const line=document.querySelector('.demoProgress')?.textContent??'';
      const ui=Number((line.match(/完成序号\s*([\d,]+)/)?.[1]||'0').replaceAll(',',''));
      window.pushTiming({...detail,ui,visible:!document.hidden,
         running:document.querySelector('.realtime h2')?.textContent.includes('实时运行中')||false});
    });
  });
  await page.goto(base+'/realtime',{waitUntil:'domcontentloaded',timeout:50000});
  await page.locator('.demoProgress').filter({hasText:'每窗 90 次采样'}).waitFor({timeout:30000});
  await page.waitForTimeout(4000);
  await page.screenshot({path:join(dir,'start.png')});
  write('begin',{seconds,browser:browser.version()});
  console.log('Starting',name,new Date().toISOString());
  const t0=performance.now();
  while(performance.now()-t0<seconds*1000){
    const elapsed=performance.now()-t0;
    await page.waitForTimeout(Math.min(5000,Math.max(1,seconds*1000-elapsed)));
    write('heartbeat',{elapsed:Math.round(performance.now()-t0)});
  }
  write('end',{elapsed:Math.round(performance.now()-t0)});
  await page.screenshot({path:join(dir,'end.png')});
  console.log('Finished',name,new Date().toISOString());
} finally {await browser.close();fs.closeSync(file);}
