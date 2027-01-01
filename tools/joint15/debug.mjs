import {createRequire} from "node:module";
import {fileURLToPath} from "node:url";
import fs from "node:fs";
import assert from "node:assert/strict";
process.chdir(fileURLToPath(new URL("../../preparation/dashboard/web/",import.meta.url)));
const {chromium}=createRequire(process.cwd()+"/package.json")("playwright-core");
const out=".runtime/18.15/debug2/";
fs.mkdirSync(out,{recursive:true});
const b=await chromium.launch({channel:"msedge",headless:true});
const p=await b.newPage({viewport:{width:1920,height:1080}});
const errors=[];
p.on("response",r=>{if(r.status()>=400)errors.push({url:r.url(),status:r.status()})});
try{
 await p.goto("http://127.0.0.1:18772/history");
 await p.locator(".week").waitFor();
 await p.waitForTimeout(1000);
 await p.goto("http://127.0.0.1:18772/realtime");
 await p.locator(".demoProgress").filter({hasText:"每窗 90 次采样"}).waitFor();
 await p.waitForTimeout(5500);
 console.log(errors);
 fs.writeFileSync(out+"errors.json",JSON.stringify(errors,null,2));
}catch(e){console.log(e.message,errors);process.exitCode=1}finally{await b.close()}
