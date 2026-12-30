"""Start this PC's dashboard and read-only chat service."""
from pathlib import Path
import argparse
import json
import os
import socket
import subprocess as sp
import time
import urllib.request

root = Path(__file__).resolve().parents[1]
api = root / "implementation/history-api"
web = root / "preparation/dashboard/web"
logs = api / ".runtime"
http = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get(url, timeout=15):
    with http.open(url, timeout=timeout) as response:
        return json.load(response)


def serve(name, cwd, exe, args, port, probe, **env):
    with socket.socket() as sock:
        busy = sock.connect_ex(("127.0.0.1", port)) == 0
    process = None
    if not busy:
        with (logs / f"{name}.log").open("ab") as log:
            process = sp.Popen([str(exe), *args.split()], cwd=cwd, env={**os.environ, **env},
                               stdin=sp.DEVNULL, stdout=log, stderr=sp.STDOUT,
                               creationflags=sp.CREATE_NO_WINDOW)
    for _ in range(90):
        if process and process.poll() is not None:
            break
        try:
            if probe():
                print(f"{name} OK  http://127.0.0.1:{port}/", flush=True)
                return
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(1)
    raise SystemExit(f"Check port {port} and {logs / (name + '.log')}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-model", action="store_true", help="skip local CPU worker")
    parser.add_argument("--preview", action="store_true", help="also run legacy test UI on 8196")
    options = parser.parse_args()
    logs.mkdir(exist_ok=True)
    os.environ.update(DOCKER_CONFIG=str(root / ".docker-config"),
                      DOCKER_HOST="npipe:////./pipe/dockerDesktopLinuxEngine",
                      PYTHONUTF8="1", NO_PROXY="localhost,127.0.0.1")
    # Reuse only the existing container. Never reinitialize a missing database.
    if sp.check_output(["docker", "inspect", "-f", "{{.State.Running}}", "cpw-mysql"]).strip() != b"true":
        sp.run(["docker", "start", "cpw-mysql"], check=True)
    for _ in range(90):
        if sp.check_output(["docker", "inspect", "-f", "{{.State.Health.Status}}", "cpw-mysql"]).strip() == b"healthy":
            break
        time.sleep(1)
    else:
        raise SystemExit("cpw-mysql not healthy. Check Docker Desktop.")
    sp.run(["docker", "cp", "cpw-mysql:/var/lib/mysql/ca.pem", str(logs / "mysql-ca.pem")], check=True)
    base = "http://127.0.0.1:8320"
    chat = "http://127.0.0.1:8319"
    agent = root / "preparation/agent"
    serve("api", api, api / ".venv/Scripts/python.exe",
          "-m uvicorn app:app --host 127.0.0.1 --port 8320", 8320,
          lambda: get(base + "/api/v1/health").get("days") == 7)
    serve("agent", agent, agent / ".venv/Scripts/python.exe",
          "-m uvicorn cpw_agent_api:app --host 127.0.0.1 --port 8319", 8319,
          lambda: get(chat + "/api/v1/agent/tools")["gateway"] == "cpw-readonly")
    vite = "node_modules/vite/bin/vite.js --host 127.0.0.1 --strictPort --port "
    serve("web", web, "node.exe", vite + "8197", 8197,
          lambda: get("http://127.0.0.1:8197/api/v1/kpi?dt=2026-09-07")["meta"]["source"] == "mysql"
          and get("http://127.0.0.1:8197/api/v1/agent/tools")["gateway"] == "cpw-readonly",
          CPW_API=base, CPW_AGENT=chat, CPW_MODEL=base, CPW_STREAM=base)
    if options.preview:
        preview = "http://127.0.0.1:8318"
        serve("preview-api", web, web / "preview/.venv/Scripts/python.exe",
              "-m uvicorn preview.api:app --host 127.0.0.1 --port 8318", 8318,
              lambda: "/api/v1/chat/sessions" in get(preview + "/openapi.json")["paths"])
        serve("preview", web, "node.exe", vite + "8196", 8196,
              lambda: get("http://127.0.0.1:8196/api/v1/forecast/series")["meta"]["placeholder"] is True,
              CPW_API=preview, CPW_MODEL=preview, CPW_STREAM=preview, CPW_AGENT=preview, CPW_PREVIEW="1")
    if not options.no_model:
        serve("dws-worker", root, root / ".venv-cpw-model/Scripts/python.exe",
              "-m uvicorn dws_api:app --app-dir preparation/model --host 127.0.0.1 --port 8014", 8014,
              lambda: get("http://127.0.0.1:8014/health", 120)["release_id"] == "cpw-dws-v5-20260907-63dc369943ed",
              CPW_DWS_DEVICE="cpu", OMP_NUM_THREADS="3", MKL_NUM_THREADS="3")
    print("CPW dashboard  http://127.0.0.1:8197/  |  Read-only Agent 8319")


if __name__ == "__main__":
    main()
