"""Package only evidence and scripts for the authorized isolated joint test."""
from pathlib import Path
import hashlib
import json
import re
import shutil
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"speed14"))
from analyze import audit

ROOT=Path(__file__).resolve().parents[2]
DELIVERY=ROOT/"delivery"
LAB=ROOT/"preparation/dashboard/web/.runtime/18.15"


def dump(folder,name,obj):
    (folder/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2)+"\n",encoding="utf8")


def export(run):
    if not re.fullmatch("[a-z0-9_-]+",run):
        raise ValueError(run)
    src=LAB/run
    target=DELIVERY/"18.15-验收"
    if target.exists():
        raise RuntimeError("Destination exists")
    required=[
      "ui.jsonl","jobs.jsonl","grids.json","wire.json","resources.jsonl","joint.jsonl",
      "timers.txt","phases.txt","start.png","end.png",
      "freeze/freeze.json","freeze/running.png","freeze/held.png","freeze/resumed.png",
    ]
    for p in required:
        if not (src/p).is_file():
            raise FileNotFoundError(src/p)
    target.mkdir(parents=True)
    for p in required:
        q=target/p
        q.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(src/p,q)
    for p in ["before-restart.json","first-stop.json","restart.json"]:
        shutil.copyfile(LAB/p,target/p)
    for p in ["audit.png","saved.png","trial.png"]:
        (target/"policy").mkdir(exist_ok=True)
        shutil.copyfile(LAB/"policy"/p,target/"policy"/p)
    visits=src/"browser"
    (target/"browser").mkdir()
    for p in ["visits.jsonl","history.png","full82.png","v5.png",
              "chat-full82.png","chat-v5.png","chat-live.png"]:
        shutil.copyfile(visits/p,target/"browser"/p)
    for n in range(1,6):
        source=LAB/("extra"+str(n))/"browser"
        folder=target/"browser-smoke"/("run"+str(n))
        folder.mkdir(parents=True)
        for p in ["visits.jsonl","history.png","full82.png","v5.png",
                  "chat-full82.png","chat-v5.png","chat-live.png"]:
            shutil.copyfile(source/p,folder/p)
        ui=[json.loads(s)for s in (src/"ui.jsonl").read_text("utf8").splitlines()]
    first=next(i for i,r in enumerate(ui)if r["kind"]=="begin")
    last=next(i for i,r in enumerate(ui)if r["kind"]=="end")
    seq={r["seq"] for r in ui[first+1:last] if r["kind"]=="draw"}
    records=[json.loads(s)for s in (LAB/"commits.jsonl").read_text("utf8").splitlines()if s.strip()]
    selected=[r for r in records if r["seq"] in seq]
    with (target/"commits.jsonl").open("x",encoding="utf8")as out:
        for row in selected:out.write(json.dumps(row)+"\n")
    (target/"inputs.json").write_text(json.dumps(json.loads((LAB/"ticks.json").read_text("utf8") and (LAB/"ticks.json").read_text("utf8")),indent=2)+"\n",encoding="utf8")
    for name,path in [
        ("reference.json",ROOT/"delivery/18.10-验收/online-grids.json"),
        ("prior-map.json",ROOT/"delivery/18.12-验收证据/18672/browser.json")]:
        data=json.loads(path.read_text("utf-8-sig"))
        if name=="prior-map.json":data=data["map"]
        (target/name).write_text(json.dumps(data,indent=2)+"\n",encoding="utf8")
    dump(target,"summary.json",audit(target))
    from datetime import datetime
    print("Archived",len(selected),len(seq),"windows",datetime.now().astimezone().isoformat())
    return target


if __name__=="__main__":
    export(sys.argv[1])
