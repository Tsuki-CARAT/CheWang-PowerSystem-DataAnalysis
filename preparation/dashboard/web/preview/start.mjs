import { spawn, spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { createServer } from "vite";
const py =
  process.platform === "win32"
    ? ".venv/Scripts/python.exe"
    : ".venv/bin/python";
const base = "http://127.0.0.1:8196";
const api = "http://127.0.0.1:8318/api/v1/kpi";
async function available(url) {
  try {
    return (await fetch(url, { signal: AbortSignal.timeout(2000) })).ok;
  } catch {
    return false;
  }
}
if (await available(base + "/api/v1/kpi")) {
  console.log("车桩网已启动 " + base);
} else {
  let service;
  if (!(await available(api))) {
    if (!existsSync(py)) throw Error("请按 README.md 安装预览环境");
    if (
      !existsSync(".cache/cpw.duckdb") &&
      spawnSync(py, ["preview/prepare.py"], { stdio: "inherit" }).status !== 0
    )
      process.exit(1);
    service = spawn(
      py,
      [
        "-m",
        "uvicorn",
        "preview.api:app",
        "--host",
        "127.0.0.1",
        "--port",
        "8318",
        "--no-access-log",
      ],
      { stdio: "inherit" },
    );
    process.on("exit", () => service.kill());
    for (let i = 0; i < 50 && !(await available(api)); i++)
      await new Promise((r) => setTimeout(r, 200));
    if (!(await available(api))) throw Error("预览服务未启动，请检查日志");
  }
  const server = await createServer();
  await server.listen();
  server.printUrls();
}
if (process.platform === "win32")
  spawn("explorer.exe", [base], { windowsHide: true, stdio: "ignore" }).unref();
