// Installed only in the isolated engine, three levels below the web directory.
import {Agent} from "node:http";
import base from "../../../vite.config.js";

export default (env) => {
  const config = base(env);
  const pool = new Agent({keepAlive:true, maxSockets:8, maxFreeSockets:4, timeout:15000});
  const proxy = {};
  let total = 0, reused = 0, errors = 0;
  for (const [route, target] of Object.entries(config.server.proxy)) {
    if (!["http://127.0.0.1:18770","http://127.0.0.1:18771"].includes(target)) {
      throw Error("Expected isolated upstream for "+route);
    }
    proxy[route] = {
      target, agent: pool, headers: {connection:"keep-alive"},
      configure(server) {
        server.on("proxyReq", req => {
          total++;
          if (req.reusedSocket) reused++;
          if (total % 50 === 0) console.log("LAB_POOL", Date.now(), total, reused, errors);
        });
        server.on("error", () => { errors++; });
      }
    };
  }
  config.server.proxy = proxy;
  return config;
};
