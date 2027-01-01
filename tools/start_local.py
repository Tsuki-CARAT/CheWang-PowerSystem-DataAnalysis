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
    if busy and name in {"api", "agent", "web"}:
        try:
            if name == "api":
                runtime = get(f"http://127.0.0.1:{port}/api/v1/runtime")
            else:
                runtime = get(f"http://127.0.0.1:{port}/api/v1/agent/tools")
            if Path(runtime.get("source_root", "")).resolve() != root:
                raise ValueError("different worktree")
        except Exception:
            raise SystemExit(f"Port {port} is serving another version or is unverified. No process was stopped.")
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
    parser.add_argument("--no-model", action="store_true", help="skip existing local model worker")
    parser.add_argument("--preview", action="store_true", help="also run legacy test UI on 8196")
    options = parser.parse_args()
    logs.mkdir(exist_ok=True)
    os.environ.update(DOCKER_HOST="npipe:////./pipe/dockerDesktopLinuxEngine",
                      PYTHONUTF8="1", NO_PROXY="localhost,127.0.0.1")
    # Start only previously provisioned CPW containers, in dependency order.
    # Never run compose up here, create missing storage, or touch other projects.
    groups = [("cpw-mysql", "cpw-zk", "cpw-kafka", "cpw-namenode"),
              ("cpw-datanode", "cpw-metastore", "cpw-resourcemanager"),
              ("cpw-hiveserver2", "cpw-nodemanager", "cpw-hmaster"),
              ("cpw-region", "cpw-flink-jm", "cpw-flink-tm", "cpw-spark"),
              ("cpw-hbase-rest",)]
    inventory = sp.run(["docker", "inspect", *(name for group in groups for name in group)], capture_output=True)
    if inventory.returncode:
        raise SystemExit("Some existing CPW containers are missing or Docker Desktop is unavailable. Nothing was initialized.")
    initial = {item["Name"].lstrip("/"): item["State"] for item in json.loads(inventory.stdout)}
    for group in groups:
        for name in group:
            if not initial[name]["Running"]:
                sp.run(["docker", "start", name], check=True)
        for name in group:
            if initial[name]["Running"] and initial[name].get("Health", {}).get("Status", "healthy") == "healthy":
                continue
            for _ in range(120):
                health = sp.check_output(["docker", "inspect", "-f", "{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Running}}{{end}}", name]).strip()
                if health in {b"healthy", b"true"}:
                    break
                time.sleep(1)
            else:
                raise SystemExit(f"{name} is not healthy. Check its Docker logs.")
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
    serve("api", api, root / "preparation/agent/.venv/Scripts/python.exe",
          "-m uvicorn app:app --host 127.0.0.1 --port 8320", 8320,
          lambda: get(base + "/api/v1/health").get("days") == 7
          and get(base + "/api/v1/runtime").get("source_root") == str(root))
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
        model_python = next((p for parent in (root, *root.parents) for p in
                             (parent / ".venv-cpw-model/python.exe", parent / ".venv-cpw-model/Scripts/python.exe")
                             if p.exists()), None)
        if model_python is None:
            raise SystemExit("No existing model environment found. GPU environment was not changed.")
        serve("dws-worker", root, model_python,
              "-m uvicorn dws_api:app --app-dir preparation/model --host 127.0.0.1 --port 8014", 8014,
              lambda: get("http://127.0.0.1:8014/health", 120)["release_id"] == "cpw-dws-v5-20260907-63dc369943ed",
              OMP_NUM_THREADS="3", MKL_NUM_THREADS="3")
    print("CPW dashboard  http://127.0.0.1:8197/  |  Read-only Agent 8319")


if __name__ == "__main__":
    main()
