import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
const require=createRequire(new URL('../preparation/dashboard/web/package.json',import.meta.url));
const {chromium}=require('playwright-core');
const OUT=new URL('../delivery/requirements-audit/',import.meta.url);
const base='http://127.0.0.1:8197';
const browser=await chromium.launch({channel:'msedge',headless:true});
const page=await browser.newPage({viewport:{width:1920,height:1080}});
page.setDefaultTimeout(15000);
const results=[],errors=[],requests=[];
page.on('pageerror',e=>errors.push(e.message));
page.on('request',r=>{if(r.url().includes('/api/')) requests.push({url:r.url(),method:r.method()});});
async function check(name,fn){const t=Date.now();try{const detail=await fn();results.push({name,status:'passed',ms:Date.now()-t,detail});console.log('PASS',name);}catch(e){results.push({name,status:'failed',ms:Date.now()-t,error:String(e)});console.log('FAIL',name,String(e));}}
const count=n=>page.locator(`[data-count="${n}"]`).waitFor();
const param=k=>new URL(page.url()).searchParams.get(k);
try {
 await check('P1 initial actual API, six KPI, 16 districts, ten streets',async()=>{
  const start=Date.now();await page.goto(base);await count(28110);await page.locator('.forecast .scores').waitFor();
  assert.equal(await page.locator('.kpis>div').count(),6);assert.equal(await page.locator('.rank .rankrow').count(),16);assert.equal(await page.locator('.ranks .rankrow').count(),10);
  const text=await page.locator('.kpis').innerText();for(const value of ['28,110','5,000','56,708','54,987','7,176,144','6,972,965','2,465,487','1.43%','2.85%','3.12%','17.53%'])assert.ok(text.includes(value),value);
  return {load_ms:Date.now()-start,kpi:text};
 });
 for(const [width,height] of [[1920,1080],[1366,768],[2560,1440]]) await check(`P1 size ${width}x${height}`,async()=>{
  await page.setViewportSize({width,height});await page.waitForTimeout(500);
  const dimensions=await page.evaluate(()=>{const s=document.querySelector('.stage'),r=s.getBoundingClientRect();return {scrollHeight:document.documentElement.scrollHeight,innerHeight,innerWidth,rect:{x:r.x,y:r.y,width:r.width,height:r.height},canvases:[...document.querySelectorAll('canvas')].map(x=>({width:x.width,height:x.height}))};});
  const scale=Math.min(width/1920,height/1080);assert.ok(Math.abs(dimensions.rect.width-1920*scale)<1);assert.ok(Math.abs(dimensions.rect.height-1080*scale)<1);assert.ok(dimensions.scrollHeight<=height+2);assert.ok(dimensions.rect.x>=-1&&dimensions.rect.y>=-1);assert.ok(dimensions.canvases.every(c=>c.width>0&&c.height>0));
  await page.screenshot({path:fileURLToPath(new URL(`p1-${width}.png`,OUT))});return dimensions;
 });
 await page.setViewportSize({width:1920,height:1080});
 await check('KPI formulas and provenance tooltips',async()=>{
  const tips=[];for(let i=0;i<6;i++){await page.locator('.kpis .help').nth(i).click();tips.push(await page.locator('.kpis .tip').innerText());await page.locator('.kpis .help').nth(i).click();}assert.ok(tips.every(Boolean));return tips;
 });
 await check('district and street drill-down',async()=>{
  await page.locator('.rank .rankrow').first().click();await page.waitForFunction(()=>document.querySelector('.curve h2').textContent.includes('杨浦区'));await page.waitForFunction(()=>document.querySelector('.ranks .rankrow')?.textContent.includes('长海路'));
  await page.locator('.ranks .rankrow').first().click();assert.equal(param('street'),'长海路街道');return {focus:param('focus'),street:param('street')};
 });
 await check('supply row grid detail with eight metrics',async()=>{
  await page.locator('.supply .tablebody button').first().click();await page.locator('.detail .link').waitFor();assert.equal(await page.locator('.detail>div').count(),8);return {grid:param('grid'),detail:await page.locator('.detail').innerText()};
 });
 await page.goto(base);await count(28110);
 await check('grid/district mode, metric switch, zoom and Canvas retained',async()=>{
  await page.locator('[title="放大"]').click();const zoom=await page.locator('[data-map]').getAttribute('data-zoom');await page.evaluate(()=>window.__auditCanvas=document.querySelector('[data-map]'));
  await page.locator('.maphead .seg button').last().click();await count(16);await page.locator('.maphead .seg button').first().click();await count(28110);
  await page.locator('.map select').selectOption('capacity_kw');await page.waitForTimeout(600);assert.equal(await page.locator('[data-map]').getAttribute('data-zoom'),zoom);assert.ok(await page.evaluate(()=>window.__auditCanvas===document.querySelector('[data-map]')));return {zoom};
 });
 await check('fault-window link, slot frame, controlled playback',async()=>{
  await page.locator('.outage').click();await count(5000);assert.equal(param('slot'),'69');await page.locator('.play').click();await page.waitForTimeout(2200);await page.locator('.play').click();const slot=Number(param('slot'));assert.ok(slot>=70&&slot<=72);return {slot};
 });
 await check('P1/P2 return retains selected district, street, slot and metric',async()=>{
  await page.goto(base+'/?focus=杨浦区&street=长海路街道&slot=72&metric=veh');await count(5000);await page.locator('nav button').last().click();await page.locator('.chat').waitFor();await page.locator('.chat header button').first().click();await count(5000);const actual=Object.fromEntries(new URL(page.url()).searchParams);assert.equal(actual.focus,'杨浦区');assert.equal(actual.street,'长海路街道');assert.equal(actual.slot,'72');assert.equal(actual.metric,'veh');return actual;
 });
 for(const route of ['/history','/forecast','/realtime','/chat']) await check(`direct and reload ${route}`,async()=>{
  await page.goto(base+route);await page.waitForSelector(route==='/chat'?'.chat':'.stage');
  if(route==='/forecast')await page.locator('.scores').waitFor();else if(route!='/chat')await page.locator('[data-map]').waitFor();
  await page.reload();if(route==='/forecast')await page.locator('.scores').waitFor();else if(route==='/chat')await page.locator('.chat').waitFor();else await page.locator('[data-map]').waitFor();
  await page.screenshot({path:fileURLToPath(new URL(`${route.slice(1)}.png`,OUT))});return {url:page.url()};
 });
 await check('history seven dates and street filter',async()=>{
  await page.goto(base+'/history');await count(28110);await page.locator('.historyfilter select').last().selectOption({label:'长海路街道'});assert.equal(param('focus'),'杨浦区');assert.equal(param('street'),'长海路街道');assert.equal(await page.locator('.week>div button').count(),7);return {filter:page.url()};
 });
 await check('forecast actual release, four cards, trial threshold GET',async()=>{
  await page.goto(base+'/forecast?slot=72');await page.locator('.scores').waitFor();await page.waitForFunction(()=>document.querySelectorAll('.windows button').length===4);await page.waitForTimeout(1800);
  const before=await page.locator('.forecast').innerText();assert.ok(before.includes('Swin-MoE v5'));assert.ok(!before.includes('占位预测'));await page.locator('.forecast h3 button').click();assert.ok(await page.locator('.rule input').first().isDisabled());
  const response=page.waitForResponse(r=>r.url().includes('forecast/alerts')&&r.url().includes('queue=0.95'));
  await page.locator('.rule input').last().fill('95');await page.locator('.rule input').last().press('Tab');const r=await response;const payload=await r.json();assert.equal(r.status(),200);assert.equal(payload.data.thresholds.mode,'trial');assert.equal(payload.data.thresholds.queue,.95);return {text:before,trialTotal:payload.data.total};
 });
 await check('forecast unavailable clears previous curve and metrics',async()=>{
  await page.locator('header select').selectOption('2026-09-01');await page.getByText('预测数据不可用',{exact:true}).first().waitFor();assert.equal(await page.locator('.scores').count(),0);return {text:await page.locator('.forecast').innerText()};
 });
 await check('API failure remains readable',async()=>{
  await page.route('**/api/v1/kpi*',r=>r.fulfill({status:503,json:{detail:'audit unavailable'}}));await page.goto(base+'/history');await page.waitForTimeout(1500);const text=await page.locator('.stage').innerText();assert.ok(/不可用|失败|离线/.test(text));await page.unroute('**/api/v1/kpi*');return {excerpt:text.slice(0,450)};
 });
 await check('console pageerror empty',async()=>{assert.deepEqual(errors,[]);return errors;});
} finally {
 fs.writeFileSync(new URL('browser-checks.json',OUT),JSON.stringify({checked_at:new Date().toISOString(),base,browser:browser.version(),scope:'Read-only API plus local browser state, no PATCH or service stops',results,errors,requests},null,2));await browser.close();
}
