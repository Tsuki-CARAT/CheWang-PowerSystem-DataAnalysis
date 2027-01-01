"""Read-only local version, source readiness and delivery-count report."""
import json
import subprocess
from pathlib import Path
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "preparation/agent"))
from sql_engine import reader
from sql_schema import ALLOWED


def get(url):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=30) as response:
        return json.load(response)


def main():
    manifest = json.loads((ROOT / "delivery/results-20261230.json").read_text(encoding="utf-8"))
    with reader() as cur:
        counts = {}
        for table in sorted(ALLOWED):
            cur.execute(f"SELECT COUNT(*) AS n FROM `{table}`")
            counts[table] = cur.fetchone()["n"]
        cur.execute("SELECT window_start,window_end,charge_load,veh,chg_veh FROM rt_window ORDER BY window_start DESC LIMIT 1")
        latest = cur.fetchone()
    assert counts == manifest["tables"], "Existing database counts differ from the supplied latest manifest"
    tools = get("http://127.0.0.1:8197/api/v1/agent/tools")
    worker = get("http://127.0.0.1:8014/health")
    report = dict(branch="local/cpw-agent30", upstream="release/shanghai-cpw-agent-complete-20261230",
                  upstream_commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
                  local_modifications_uncommitted=True, counts=counts, latest=latest,
                  matches_latest_manifest=True,
                  agent=tools, model=worker, api_runtime=get("http://127.0.0.1:8320/api/v1/runtime"),
                  snapshot_sha256="d24e4fe36ab2138d0a0ef8f7dff5079eda4fcf29c4395a287283ab73d4f442a1",
                  note="Existing local database verified in place. No snapshot restored. DeepSeek request not tested. Configured flag only checks locally loaded configuration.")
    out = ROOT / "delivery/local-integration"
    out.mkdir(exist_ok=True)
    (out / "alignment.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    print(json.dumps(dict(counts=counts,latest=latest,deepseek_configured=tools["deepseek_configured"],
                          sql_ready=tools["sql_ready"],gpu=worker.get("device")),ensure_ascii=False,indent=2,default=str))


if __name__ == "__main__":
    main()
