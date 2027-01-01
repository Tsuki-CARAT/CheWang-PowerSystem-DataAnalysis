"""Recompute timing and integrity of the v2 input protocol for the isolated run."""
import json
from pathlib import Path
from collections import Counter
import sys
from analyze import audit, metric
from frames import frames


def verify(folder):
    def read(name):
        return (folder/name).read_text("utf-8-sig")
    def jsonl(name):
        return list(map(json.loads,read(name).splitlines()))
    result=audit(folder)
    rendered=frames(folder)
    commits=jsonl("commits.jsonl")
    inputs=json.loads(read("inputs.json"))
    measured=original=0
    def values(name):
        rows=[s.split() for s in read(name).splitlines()]
        if len({x[1] for x in rows})!=len(rows):
            raise ValueError("duplicate timer")
        return {int(x[1]):list(map(int,x[2:])) for x in rows}
    timers=values("timers.txt")
    phases=values("phases.txt")
    if set(phases)!=set(timers):
        raise ValueError("missing stage timestamps")
    components=[]
    for c in commits:
        size=sum(o["bytes"] for o in inputs[str(c["slot"])])
        if c["delivered"]!=[91,91,91] or c["payload_bytes"]!=size+41*270+24 or c["original_bytes"]!=90*size+8*273:
            raise ValueError(("input size or delivery mismatch",c["seq"]))
        measured+=c["payload_bytes"]
        original+=c["original_bytes"]
        tr,before,done=timers[c["logical"]]
        clear,written,published=phases[c["logical"]]
        if not tr<=clear<=written<=published<=before<=done:
            raise ValueError(("unordered phase",c["seq"]))
        components.append((clear-tr,written-clear,published-written,before-published))
    wire=json.loads(read("wire.json"))
    if len(wire)!=15 or Counter(x["slot"] for x in wire)!=Counter({i:3 for i in range(69,74)}):
        raise ValueError("need five complete wire samples")
    if len({(x["slot"],x["topic"]) for x in wire})!=15:
        raise ValueError("duplicate topic")
    for r in wire:
        i=["power","vehicle","pile"].index(r["topic"].split("-")[-1])
        if (inputs[str(r["slot"])][i]["sha256"]!=r["digest"] or r["last_offset"]-r["first_offset"]!=90
                or r["data"]!=90 or r["controls"]!=1):
            raise ValueError("input mismatch")
    res=jsonl("resources.jsonl")
    ok=[r for r in res if "mysql" in r]
    keys=ok[0]["mysql"]
    mysql={k:ok[-1]["mysql"][k]-keys[k] for k in keys if k!="Threads_running"}
    cpu={k:metric(x["docker"][k]["cpu_pct"] for x in ok if k in x["docker"])for k in ok[0]["docker"]}
    freeze=json.loads(read("freeze/freeze.json"))
    passed=(result["passed"] and not rendered["skips"] and rendered["gap_ms"]["max"]<=5000 and
            max(rendered["left_ms"],rendered["right_ms"])<=5000 and
            freeze["next"]>freeze["seq"] and 8000<=freeze["ageAtStale"]<11000 and freeze["delay"]<5000
            and not freeze["errors"])
    return dict(passed=passed, run=result, browser=rendered, wire_checked=len(wire)*91,
                emitted_bytes=measured, prior_format_bytes=original,
                reduced_percent=round(100*(1-measured/original),4),
                stages_ms=dict(zip(["preparation_and_clear","compute_writes_and_publish","producer_flush","final_updates"],
                                   [metric(column) for column in zip(*components)])),
                resources=dict(samples=len(ok),errors=len(res)-len(ok),start=ok[0]["time"],end=ok[-1]["time"],
                               mysql_global_changes=mysql,container_cpu_percent=cpu),
                freeze=freeze)


if __name__=="__main__":
    result=verify(Path(sys.argv[1]))
    print(json.dumps(result,ensure_ascii=False,indent=2))
    sys.exit(0 if result["passed"] else 1)
