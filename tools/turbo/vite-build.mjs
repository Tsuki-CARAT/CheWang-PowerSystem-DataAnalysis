import {build} from "vite";
const update = {
  name:"speed90-only",
  enforce:"pre",
  transform(code,id){
    if (id.endsWith("/src/App.vue")){
      const old='window.location.port === "8198" ? 1000 : 4000';
      if(!code.includes(old)) throw Error("请核对原定时器");
      return code.replace(old,"1000");
    }
    if(id.endsWith("/src/Realtime.vue")){
      return code.replace("完整采样回放 · 每窗 ","加速回放 · 每窗 ");
    }
  }
};
await build({plugins:[update],build:{outDir:".runtime/18.6-speed/dist",emptyOutDir:false}});
