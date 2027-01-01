"""Offline verification for the full isolated joint run."""
from pathlib import Path
from collections import Counter
import json
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"tools/speed14"))
from review import verify


def assess(folder):
    def read(name):
        return (folder/name).read_text(encoding="utf8")
    def rows(name):
        return [json.loads(s)for s in read(name).splitlines()if s.strip()]
    def load(name):
        return json.loads(read(name))
    timing=verify(folder)
    ui=rows("ui.jsonl")
    lo,=[x["ms"]for x in ui if x["kind"]=="begin"]
    hi,=[x["ms"]for x in ui if x["kind"]=="end"]
    frames={x["seq"]:x for x in ui if x["kind"]=="draw"and lo<=x["epoch"]<=hi}
    grids=load("grids.json")
    loops=rows("joint.jsonl")
    periodic=rows("browser/visits.jsonl")
    smoke=[rows("browser-smoke/run"+str(n)+"/visits.jsonl")for n in range(1,6)]
    restart=load("restart.json")
    before=load("before-restart.json")
    base=load("first-stop.json")
    protect=load("protection.json")
    failures=Counter()
    def check(condition,label):
        if not condition:failures[label]+=1
    check(timing["passed"],"core stream acceptance")
    check(len(loops)==180 and all("error"not in x for x in loops),"180 joint rounds")
    check(not timing["run"]["issues"],"browser interval/data")
    check(len(periodic)==5 and sum("error"not in x for x in periodic)==4,"periodic browser retained one failure")
    check(len(smoke)==5 and all(len(v)==1 and "error"not in v[0]for v in smoke),"five browser smoke runs")
    check(all(not x.get("errors") for v in smoke for x in v),"browser JavaScript errors")
    check(not any(x["kind"] in {"failure","http","error"}for x in ui),"runtime HTTP errors")
    check(protect["file_matches"] and protect["formal_matches"] and protect["policy_matches"],"protected files and live demo policy")
    check(protect["demo_db_hash_unchanged"] and protect["test_db_hash_unchanged"],"original policy databases")
    check(protect["worker_active"] and protect["joint_endpoint"] and protect["p4_clone_isolated"],"isolated joint deployment")
    check(base["policy"]==load("protection.json")["baseline"]["policy"],"pretest policy snapshot")
    check(before["audit"]["official_queue"]==.95 and restart["policy"]==before["audit"],
          "saved threshold survives restart")
    check(restart["saved"]=={"v5":[571,1],"full82":[402,0]},"model-specific confirmation")
    check(restart["restored"]["official_queue"]==.8
          and [x["action"]for x in restart["restored"]["items"][:4]]==
              ["threshold","reopen","confirm","threshold"],"policy rollback")
    for i,row in enumerate(loops):
        check(row["round"]==i and lo<=row["ms"]<hi,"joint time scope")
        if "error"in row:continue
        source=grids[str(row["slot"])]
        check(row["kw"]==row["agent_kw"]==source["kw"]
              and row["alerts"]==row["agent_alerts"]==source["alerts"]
              and row["live_source"]=="cpw_s5lab.rt_window","real-time and agent same data")
        f=frames.get(row["seq"])
        if f:check(f["slot"]==row["slot"] and f["kw"]==row["kw"],"dashboard and agent same window")
        else:check(row["seq"] in {min(frames)-1,max(frames)+1},"UI snapshot")
        check(row["history_kwh"]==2465487.45 and row["rule_count"]==3
              and row["policy_revision"]==restart["restored"]["revision"],"history and alert rules")
        for model,kw,total in [("v5",24.42,934),("full82",22.64,700)]:
            obj=row[model]
            check(obj["release"]==protect["baseline"]["policy"][model]["release"]
                  and obj["alerts"]==total and float(obj["pred_kw"])==kw,"forecast "+model)
    for group in smoke:
        for obj in group:
            check(obj["areas"]==16,"16 administrative areas")
            check(obj["live"]["kw"]==grids[str(obj["live"]["slot"])]["kw"],"UI smoke real data")
            for model,kw,total in [("v5",24.42,934),("full82",22.64,700)]:
                m=obj[model]
                check(m["release"]==protect["baseline"]["policy"][model]["release"]
                      and float(m["kw"])==kw and m["alerts"]==total,"UI model and source")
    return dict(passed=not failures,failures=dict(failures),timing=timing["browser"],
                rounds=len(loops),round_errors=sum("error"in x for x in loops),
                window_boundary_retries=sum(x.get("boundary_retries",0)for x in loops),
                UI_errors=[x for x in periodic if "error"in x],
                periodic_browser_success=sum("error"not in x for x in periodic),
                periodic_browser_total=len(periodic),additional_browser_success=sum(
                    "error"not in v[0]for v in smoke),history_regions=16,
                model_releases={m:protect["baseline"]["policy"][m]["release"]for m in ("v5","full82")},
                freeze=load("freeze/freeze.json"),resources=timing["resources"],
                failed_checkpoints=timing["run"]["health"]["new_failures"])


if __name__=="__main__":
    result=assess(Path(sys.argv[1]))
    print(json.dumps(result,ensure_ascii=False,indent=2))
    sys.exit(0 if result["passed"]else 1)
