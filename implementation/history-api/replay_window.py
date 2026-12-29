"""Local replay, one new window at a time. --outage briefly stops the project broker."""
from pathlib import Path
import argparse, time, subprocess, json, datetime
import httpx

base = Path(__file__).resolve().parent
kpython = base.parent/"data-platform/kafka/.venv/Scripts/python.exe"
client = httpx.Client(base_url="http://127.0.0.1:8197/api/v1/",trust_env=False,timeout=10)
history = []
def now():
    return datetime.datetime.now().astimezone().isoformat()

def read():
    r = client.get("realtime/current")
    r.raise_for_status()
    result = r.json()
    assert result["meta"]["source_mode"]=="ods_replay" and not result["meta"]["placeholder"]
    data=result["data"]
    return dict(checked=now(),state=result["meta"]["status"], **{k:data[k] for k in
                ["slot","last_update","realtime","delta","window_start","late_events"]})

def record(name, s):
    print(name,s,flush=True)
    history.append(dict(phase=name,**s))
    (base/f"evidence/replay-{args.slot}.json").write_text(json.dumps(history,indent=2),encoding="utf8")

def healthy():
    return subprocess.check_output(["docker","inspect","--format={{.State.Health.Status}}","cpw-kafka"],
                                  text=True,timeout=10).strip()=="healthy"

def job():
    return [j for j in client.get("http://127.0.0.1:18081/jobs/overview").json()["jobs"]
            if j["name"]=="CPW-P3-15min" and j["state"]=="RUNNING"]

def replay():
    slot=args.slot
    previous=read()
    if previous["slot"]!=slot-1 or previous["state"]!="stale" or len(job())!=1 or not healthy():
        raise RuntimeError("Only the next window of the idle, healthy local installation may be sent")
    record("before",previous)
    watch=subprocess.Popen(["node","verify_live.mjs","watch",str(slot)],cwd=base)
    time.sleep(5)
    if watch.poll() is not None:
        raise RuntimeError("Browser stopped")
    subprocess.run([kpython,"-X","utf8","-u",base.parents[1]/"realtime/gen_10s_stream.py",
                    "--dt","20260907","--slots",str(slot),"--only","all","--interval","10",
                    "--pile-include-zero","--rate","0"],check=True)
    subprocess.run([kpython,base.parent/"data-platform/flink/control.py",str(slot)],check=True)
    deadline=time.monotonic()+360
    while time.monotonic()<deadline:
        s=read()
        if s["slot"]==slot:
            break
        time.sleep(.65)
    else:
        raise TimeoutError("Window not closed")
    record("closed",s)
    assert s["late_events"]==previous["late_events"] and not any(x!=0 for x in s["delta"].values())
    if args.outage:
        try:
            subprocess.run(["docker","stop","-t","15","cpw-kafka"],check=True,timeout=40)
            assert subprocess.check_output(["docker","inspect","--format={{.State.Running}}","cpw-kafka"],text=True).strip()=="false"
            record("broker_stopped",read())
            time.sleep(10)
            after=read()
            record("stopped_10s",after)
            assert after["state"]=="stale" and all(after[k]==s[k] for k in ["slot","realtime","last_update"])
        finally:
            subprocess.run(["docker","start","cpw-kafka"],check=True,timeout=45)
        until=time.monotonic()+120
        while not healthy():
            if time.monotonic()>until:
                raise TimeoutError("Kafka health")
            time.sleep(2)
        record("broker_healthy",read())
    assert watch.wait(timeout=45)==0
    assert len(job())==1 and healthy()
    record("done",read())

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("slot",type=int,choices=range(1,97))
    cli.add_argument("--outage",action="store_true")
    args=cli.parse_args()
    replay()

