"""Summarize the P3 dual-gateway soak. Read-only inputs; no writes to live stores."""
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import statistics
from math import ceil

def read_jsonl(path):
    return [json.loads(line) for line in path.read_text("utf8").splitlines() if line.endswith("}")]

def distribution(xs):
    ordered=sorted(x for x in xs if x is not None)
    return dict(min=ordered[0],max=ordered[-1],mean=round(statistics.fmean(ordered),3),
                p95=ordered[ceil(len(ordered)*.95)-1])

def analyze(path):
    samples=read_jsonl(path/"monitor.jsonl")
    machine=[x for x in samples if "kafka" in x and "checkpoints" in x]
    ports=["18572","18672"]
    events=[i[p] for i in samples for p in ports if p in i]
    first,last=events[0]["seq"],events[-1]["seq"]
    # An archived capture should remain reproducible after the live logs rotate.
    commits=path/"receipts.jsonl"
    if not commits.is_file():
        import host
        commits=host.RUN/"commits.jsonl"
    receipts=[r for r in read_jsonl(commits) if first<=r["seq"]<=last]
    times=[datetime.fromisoformat(r["commit"]) for r in receipts]
    gaps=[round((b-a).total_seconds(),3) for a,b in zip(times,times[1:])]
    reference={r["seq"]:r for r in receipts}
    lag=[float(next(v for k,v in r["kafka"].items() if k.endswith("records-lag-max"))) for r in machine]
    pending=[int(r["kafka"]["pendingRecords"]) for r in machine]
    obs={port:len({x[port]["seq"] for x in samples if port in x}) for port in ports}
    errors=Counter(x["error"] for x in samples if x.get("error"))
    batch_errors=sum(not (r["ticks"]==90 and r["data_batches"]==270 and r["watermarks"]==3
        and r["expected"]==r["received"] and r["received"]>0) for r in receipts)
    skips=sum(b["logical"]!=a["logical"]+900000 or b["seq"]!=a["seq"]+1 or b["slot"]!=69+(a["slot"]-68)%5
              for a,b in zip(receipts,receipts[1:]))
    stale=sum(x["state"]!="running" for x in events)
    deltas=sum(x["delta"]!={"charge_load":0,"veh":0,"chg_veh":0} for x in events)
    paired=[x for x in samples if all(p in x for p in ports)]
    crossed=sum(x[ports[0]]["seq"]!=x[ports[1]]["seq"] for x in paired)
    mismatch=sum(x["18572"]!=x["18672"] for x in paired if x["18572"]["seq"]==x["18672"]["seq"])
    bad_seq=sum(x["seq"] not in reference or x["ticks"]!=90 or x["slot"]!=reference[x["seq"]]["slot"] for x in events)
    stats=dict(start=samples[0]["time"],end=samples[-1]["time"],seconds=samples[-1]["seconds"],
        poll_rounds=len(samples),responses=len(events),poll_errors=dict(errors),
        longest_poll_gap=round(max(b["seconds"]-a["seconds"] for a,b in zip(samples,samples[1:])),3),
        first_seq=first,last_seq=last,windows=len(receipts),observed=obs,interval_s=distribution(gaps),
        at_least_10s=sum(g>=10 for g in gaps),sequence_errors=skips,invalid_samples=bad_seq,
        invalid_commits=batch_errors,ack_uncertain=sum(r["ack_uncertain"] for r in receipts),
        different_poll_windows=crossed,disagreement_same_window=mismatch,non_running=stale,
        nonzero_delta=deltas,resources=len(machine),flink_states=dict(Counter(x["flink"] for x in machine)),
        checkpoints_start=machine[0]["checkpoints"],checkpoints_end=machine[-1]["checkpoints"],
        pending_records=distribution(pending),consumer_lag_max=distribution(lag),
        cpu_pct=distribution([r["machine"]["cpu"] for r in machine]),
        memory_pct=distribution([r["machine"]["ram_pct"] for r in machine]),
        available_mib=distribution([r["machine"]["available_mib"] for r in machine]),
        min_free_gib={d:min(r["machine"]["free_gib"][d] for r in machine) for d in ["C","E"]})
    stats["meets_window_target"]=all([stats["seconds"]>=1800,stats["longest_poll_gap"]<5,not errors,not mismatch,not bad_seq,not batch_errors,
        not skips,not stale,not deltas,min(gaps)>0,max(gaps)<10,
        len(receipts)==last-first+1,all(n==len(receipts) for n in obs.values()),
        set(stats["flink_states"])=={"RUNNING"},
        stats["checkpoints_start"]["failed"]==stats["checkpoints_end"]["failed"]])
    return stats,receipts

if __name__=="__main__":
    import sys
    if len(sys.argv)>1:
        path=Path(sys.argv[1]).resolve()
    else:
        import host
        path=host.ig.WEB/".runtime/18.10"
    stats,receipts=analyze(path)
    print(json.dumps(stats,indent=2))
    if (path/"receipts.jsonl").is_file():
        if (path/"stability.json").is_file() and json.loads((path/"stability.json").read_text("utf8"))!=stats:
            raise SystemExit("Archived statistics differ from the supplied capture")
    elif stats["seconds"]>=1800:
        (path/"stability.json").write_text(json.dumps(stats,indent=2),encoding="utf8")
        (path/"receipts.jsonl").write_text("".join(json.dumps(r)+"\n" for r in receipts),encoding="utf8")
