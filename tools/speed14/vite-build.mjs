import { build } from "vite";
const patch = (code, from, to) => {
  if (code.split(from).length !== 2) throw new Error("Unexpected upstream source " + from);
  return code.replace(from,to);
};
const lab = {
  name:"lab-speed5",
  enforce:"pre",
  transform(code,id) {
    if (id.endsWith("/src/App.vue")) {
      code=patch(code,'window.location.port === "8198" ? 1000 : 4000','500');
      code=patch(code, 'if (!cancelled) points.value = rows;', `if (!cancelled) {
        if (rt.value && live.value?.demo) {
          Object.defineProperty(rows, "__lab", {value: {
            seq: live.value.demo.sequence_no, slot: live.value.slot,
            kw: live.value.realtime.charge_load, rows: rows.length,
            source: live.value.window_updated_at, loaded: performance.now()
          }});
        }
        points.value = rows;
      }`);
      return code;
    }
    if (id.endsWith("/src/CityMap.vue")) {
      return patch(code, '} else draw(redraw);', `} else {
        const stamp=p.points.__lab;
        const start=performance.now();
        draw(redraw);
        if (stamp && atlas && w && data.value) {
          const done=performance.now();
          requestAnimationFrame(()=>requestAnimationFrame(()=>{
            if(p.points.__lab===stamp) {
              window.dispatchEvent(new CustomEvent('cpw-painted', {
                detail:{...stamp,start,done,paint:performance.now(),epoch:Date.now()}
              }));
            }
          }));
        }
      }`);
    }
    if (id.endsWith("/src/Realtime.vue")) {
      return code.replace("完整采样回放 · 每窗 ","隔离加速回放 · 每窗 ");
    }
  }
};
await build({plugins:[lab],build:{outDir:".runtime/18.14/dist",emptyOutDir:false}});
