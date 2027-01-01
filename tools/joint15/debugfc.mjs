import {createRequire} from "node:module";
import {fileURLToPath} from "node:url";
import fs from "node:fs";
process.chdir(fileURLToPath(new URL("../../preparation/dashboard/web/",import.meta.url)));
const {chromium}=createRequire(process.cwd()+"/package.json")("playwright-core");
const b=await chromium.launch({channel:"msedge",headless:true});
const p=await b.newPage({viewport:{width:1920,height:1080}});
let errors=[];
p.on("response",async r=>{if(r.status()>=400)errors.push({url:r.url(),status:r.status(),body:(await r.text()).slice(0,240)})});
try{
for(let i=0;i<6;i++){
 await p.goto("http://127.0.0.1:18772/forecast?slot=72&grid=100_119");
 await p.locator(".trajectory").filter({hasText:"24.42"}).waitFor();
 await p.locator(".forecast-pick").selectOption("full82");
 await p.locator(".trajectory").filter({hasText:"22.64"}).waitFor();
 await p.locator("nav button").last().click();
 await p.getByLabel("输入问题").fill("2026-09-07 网格100_119 slot72下一时段预测负荷");
 await p.getByLabel("输入问题").press("Enter");
 await p.waitForTimeout(4500);
}
console.log(errors);fs.mkdirSync(".runtime/18.15/debug3",{recursive:true});fs.writeFileSync(".runtime/18.15/debug3/e.json",JSON.stringify(errors,null,2));
}catch(e){console.log(e.message,errors);process.exitCode=1}finally{await b.close()}
