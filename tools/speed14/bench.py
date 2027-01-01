"""Run local Edge on the isolated instance and collect resource and job health in parallel."""
from lab import LAB, HERE, ROOT, engine
from datetime import datetime
from pathlib import Path
import subprocess
import sys
import time
import json
import re
import monitor_speed90 as monitor

def stamp():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")

class LiveStats:
    """Follow the test files in this process. No extra HTTP or Docker queries."""
    def __init__(self, target):
        self.file = target/"ui.jsonl"
        self.pos = 0
        self.start = None
        self.last = None
        self.gaps = []
        self.errors = self.skips = self.stale = 0
        self.next_print = 60000

    def sample(self, state):
        if not self.file.exists():
            return
        with self.file.open("rb") as fp:
            fp.seek(self.pos)
            for line in fp:
                if not line.endswith(b"\n"):
                    break
                self.pos += len(line)
                x = json.loads(line)
                if x["kind"] == "begin":
                    self.start = x["ms"]
                if not self.start:
                    continue
                if x["kind"] == "end":
                    return
                if x["kind"] in ("error","failure","http"):
                    self.errors += 1
                if x["kind"] == "poll" and x["state"] != "running":
                    self.stale += 1
                if x["kind"] == "draw":
                    if self.last:
                        self.gaps.append(x["epoch"]-self.last["epoch"])
                        self.skips += int(x["seq"] != self.last["seq"]+1)
                    self.last = x
                elapsed = x["ms"]-self.start
                if elapsed >= self.next_print and self.gaps:
                    self.next_print += 120000
                    print("Progress",elapsed//1000,len(self.gaps)+1,"draws",round(sum(self.gaps)/len(self.gaps)),
                          "mean ms",max(self.gaps),"max ms",sum(t>5000 for t in self.gaps),"over",
                          self.skips,"skips",self.stale,"stale",self.errors,"errors",
                          state.get("state"),state.get("checkpoints"),flush=True)


def main(name, seconds, auto_grids=False):
    if not re.fullmatch("[a-zA-Z0-9_-]+",name):
        raise ValueError("run name")
    lab=engine()
    target=LAB/name
    c=lab.cluster
    cid=c.worker_id()
    if not cid or not lab.ig.busy(18772):
        raise RuntimeError("Isolated instance is unavailable")
    job,=c.status()
    if job["name"]!="CPW-S5LAB-15min" or job["state"]!="RUNNING":
        raise RuntimeError("Wrong job")
    url="http://127.0.0.1:18781/jobs/"+job["jid"]
    get=c.base.get
    source=next(v["id"] for v in get(url)["vertices"] if v["name"].startswith("Source: Kafka"))
    metrics=url+"/vertices/"+source+"/subtasks/0/metrics"
    keys=[m["id"] for m in get(metrics) if m["id"].endswith(("pendingRecords","records-lag-max",".currentOffset"))]
    if len(keys)<5:
        raise RuntimeError("Source metrics missing")
    target.mkdir(exist_ok=False,parents=True)
    with (target/"jobs.jsonl").open("x",encoding="utf8") as f:
        browser=subprocess.Popen(["node",HERE/"watch.mjs",name,str(seconds)],cwd=ROOT)
        stats = LiveStats(target)
        grid_check = None
        while browser.poll() is None:
            row={"time":stamp()}
            try:
                row["state"]=get(url)["state"]
                row["machine"]=monitor.resources()
                row["kafka"]={m["id"].split("inputs.")[-1]:m["value"] for m in get(metrics+"?get="+",".join(keys))}
                counts=get(url+"/checkpoints")["counts"]
                row["checkpoints"]={k:counts[k] for k in ("completed","failed")}
                # No polling of the management API during timing.
                row["prior_web"]=lab.ig.busy(18672)
            except Exception as e:
                row["error"]=type(e).__name__
            print(json.dumps(row),file=f,flush=True)
            stats.sample(row)
            if auto_grids and grid_check is None and stats.last:
                grid_check = subprocess.Popen([sys.executable,"-B",HERE/"grids.py",name],cwd=ROOT)
            try:
                browser.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
    result=subprocess.run(["docker","logs",cid],capture_output=True,timeout=40,encoding="utf8",errors="replace",check=True)
    lines=[line for line in result.stdout.splitlines() if re.fullmatch(r"LAB_TIMER (\d+ ){3}\d+",line)]
    (target/"timers.txt").write_text("\n".join(lines)+"\n",encoding="utf8")
    phases=[line for line in result.stdout.splitlines() if re.fullmatch(r"LAB_PHASE (\d+ ){3}\d+",line)]
    (target/"phases.txt").write_text("\n".join(phases)+"\n",encoding="utf8")
    print("Test finished",stamp(),browser.returncode,len(lines),flush=True)
    return browser.returncode or (grid_check.wait() if grid_check else 0)

if __name__=="__main__":
    sys.exit(main(sys.argv[1],int(sys.argv[2]),"--grids" in sys.argv[3:]))
