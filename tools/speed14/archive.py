"""Export only defined measurements. No runtime credentials, service logs or browser profiles."""
from pathlib import Path
import hashlib
import json
import re
import shutil
import sys

from analyze import audit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LAB = ROOT / "preparation/dashboard/web/.runtime/18.14"
DELIVERY = ROOT / "delivery"


def read(p):
    return json.loads(p.read_text("utf-8-sig"))


def dump(p, data):
    with p.open("x", encoding="utf8", newline="\n") as f:
        print(json.dumps(data, ensure_ascii=False, indent=2),file=f)


def export(name, target):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+",name):
        raise ValueError("Invalid run name")
    source = LAB/name
    if not source.is_dir() or source.resolve() != source or target.resolve() != target:
        raise ValueError("Unexpected path")
    if target.parent != DELIVERY or not target.name.startswith("18.14-验收"):
        raise ValueError("Only the separate 18.14 folder is allowed")
    files = ["wire.json","resources.jsonl","ui.jsonl","jobs.jsonl","grids.json","start.png","end.png"]
    if (source/"startup-checkpoint.txt").is_file():
        files.append("startup-checkpoint.txt")
    if (source/"freeze/freeze.json").is_file():
        files += ["freeze/freeze.json","freeze/running.png","freeze/held.png","freeze/resumed.png"]
    for f in files+["timers.txt"]:
        if not (source/f).is_file() or (source/f).resolve() != source/f:
            raise ValueError(f"Measurement not found: {f}")
    events = [json.loads(s) for s in (source/"ui.jsonl").read_text("utf8").splitlines()]
    start, = [i for i,r in enumerate(events) if r["kind"]=="begin"]
    end, = [i for i,r in enumerate(events) if r["kind"]=="end"]
    seq = [r["seq"] for r in events[start+1:end] if r["kind"]=="draw"]
    # Preserve the full span, including unexpected commits inside any UI gap.
    records = [json.loads(line) for line in (LAB/"commits.jsonl").read_text("utf8").splitlines()
               if line.endswith("}")]
    receipts = [r for r in records if min(seq) <= r["seq"] <= max(seq)]
    logical = {r["logical"] for r in receipts}
    timers = [line for line in (source/"timers.txt").read_text("utf8").splitlines()
              if re.fullmatch(r"LAB_TIMER (\d+ ){3}\d+",line) and int(line.split()[1]) in logical]
    hdr = read(LAB/"ticks.json")["slots"]
    for slot, group in hdr.items():
        for i, entry in enumerate(group):
            payload = LAB/f"tick-{int(slot)}-{i}.bin"
            if hashlib.sha256(payload.read_bytes()).hexdigest() != entry["sha256"]:
                raise ValueError("Tick input changed")
    reference = read(DELIVERY/"18.10-验收/online-grids.json")
    old = read(DELIVERY/"18.12-验收证据/18672/browser.json")["map"]
    target.mkdir(exist_ok=False)
    if (source/"freeze/freeze.json").is_file():
        (target/"freeze").mkdir()
    for f in files:
        shutil.copyfile(source/f,target/f)
    dump(target/"inputs.json", hdr)
    dump(target/"reference.json", reference)
    dump(target/"prior-map.json", old)
    with (target/"commits.jsonl").open("x",encoding="utf8",newline="\n") as f:
        for r in receipts:
            print(json.dumps(r), file=f)
    (target/"timers.txt").write_text("\n".join(timers)+"\n",encoding="utf8",newline="\n")
    phase_rows = [line for line in (source/"phases.txt").read_text("utf8").splitlines()
                  if re.fullmatch(r"LAB_PHASE (\d+ ){3}\d+",line) and int(line.split()[1]) in logical]
    (target/"phases.txt").write_text("\n".join(phase_rows)+"\n",encoding="utf8",newline="\n")
    result = audit(target)
    dump(target/"summary.json",result)
    lo,hi = events[start]["ms"],events[end]["ms"]
    samples = []
    for line in (LAB/"web.log").read_text("utf-8",errors="replace").splitlines():
        if re.fullmatch(r"LAB_POOL (\d+ ){3}\d+",line):
            ms,total,reused,errors = map(int,line.split()[1:])
            if lo <= ms <= hi:
                samples.append(dict(ms=ms,total=total,reused=reused,errors=errors))
    if samples:
        dump(target/"pool.json",samples)
    print("Exported",len(receipts),"receipts and",len(timers),"timers.",result["issues"])
    return result["passed"]


if __name__ == "__main__":
    suffix = "-首轮" if sys.argv[2:] == ["--first"] else ("-复测" if sys.argv[2:] == ["--second"] else "")
    sys.exit(0 if export(sys.argv[1],DELIVERY/("18.14-验收"+suffix)) else 1)
