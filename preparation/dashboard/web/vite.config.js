import vue from "@vitejs/plugin-vue";
import { defineConfig, loadEnv } from "vite";
export default defineConfig(({ mode }) => {
  const env = { ...loadEnv(mode, process.cwd(), ""), ...process.env };
  const api = env.CPW_API || "http://127.0.0.1:8318";
  const agent =
    env.CPW_AGENT && (!env.CPW_AGENT.endsWith(":8318") || env.CPW_PREVIEW === "1")
      ? env.CPW_AGENT
      : "http://127.0.0.1:8319";
  return {
    plugins: [vue()],
    build: {
      rollupOptions: {
        output: {
          manualChunks(id) {
            if (id.includes("/zrender/")) return "renderer";
            if (id.includes("/echarts/")) return "charts";
          },
        },
      },
    },
    server: {
      host: "127.0.0.1",
      port: 8196,
      strictPort: true,
      proxy: {
        "/api/v1/chat": agent,
        "/api/v1/agent": agent,
        "/api/v1/forecast": env.CPW_MODEL || api,
        "/api/v1/realtime": env.CPW_STREAM || api,
        "/api/v1/rules": env.CPW_STREAM || api,
        "/api/v1/alerts": env.CPW_STREAM || api,
        "/api": api,
      },
    },
  };
});
