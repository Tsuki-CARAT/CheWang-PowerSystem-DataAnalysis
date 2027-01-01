"""Read-only P3 deployment soak. Monitor the current job without starting or stopping services."""
import ctypes
import json
import shutil
import time
import subprocess
from datetime import datetime
from threading import Thread
import host

import sys
from pathlib import Path
OUT=Path(sys.argv[1]).resolve() if __name__=="__main__" and len(sys.argv)>1 else host.ig.WEB/".runtime/18.10"
DURATION=1800
def stamp():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")

def resources():
    class Memory(ctypes.Structure):
        _fields_=[("length",ctypes.c_ulong),("percent",ctypes.c_ulong)]+[(k,ctypes.c_uint64) for k in
                ("total","available","page","free","virtual","remaining","extended")]
    mem=Memory()
    mem.length=ctypes.sizeof(mem)
    assert ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem))
    ticks=[ctypes.c_uint64() for _ in range(3)]
    assert ctypes.windll.kernel32.GetSystemTimes(*(ctypes.byref(k) for k in ticks))
    idle,kernel,user=[i.value for i in ticks]
    prev=getattr(resources,"last",None)
    resources.last=idle,kernel+user
    cpu=round(100*(1-(idle-prev[0])/max(1,kernel+user-prev[1])),2) if prev else None
    return dict(cpu=cpu,ram_pct=mem.percent,available_mib=mem.available//1048576,
                free_gib={drive:round(shutil.disk_usage(drive+":/").free/(2**30),2) for drive in ("C","E")})

def containers(end):
    while time.monotonic()<=end:
        try:
            info=subprocess.check_output(["docker","stats","--no-stream","--format","{{.Name}} {{.CPUPerc}} {{.MemUsage}}",
                                          "cpw-speed90","cpw-kafka","cpw-mysql"],timeout=18,encoding="utf8").splitlines()
            with (OUT/"containers.jsonl").open("a",encoding="utf8") as log:
                print(json.dumps(dict(time=stamp(),info=info)),file=log)
        except Exception:
            pass
        time.sleep(57)

def main():
    OUT.mkdir(parents=True,exist_ok=True)
    job,=host.cluster.status()
    assert job["name"]=="CPW-SPEED90-15min" and job["state"]=="RUNNING"
    rest=host.cluster.base.get
    url="http://127.0.0.1:18581/jobs/"+job["jid"]
    source=next(v["id"] for v in rest(url)["vertices"] if v["name"].startswith("Source: Kafka"))
    metrics=url+"/vertices/"+source+"/subtasks/0/metrics"
    keys=[m["id"] for m in rest(metrics) if m["id"].endswith(("pendingRecords","records-lag-max",".currentOffset"))]
    assert len(keys)>=4
    begin=time.monotonic()
    end=begin+DURATION
    with (OUT/"monitor.jsonl").open("x",encoding="utf8") as output:
        Thread(target=containers,args=(end,),daemon=True).start()
        i=0
        while True:
            now=time.monotonic()
            sample=dict(time=stamp(),seconds=round(now-begin,3))
            try:
                for port in (18572,18672):
                    r=host.ig.request(port,"realtime/current")
                    data=r["data"]
                    sample[str(port)]=dict(seq=data["demo"]["sequence_no"],slot=data["slot"],state=r["meta"]["status"],
                        update=data["window_updated_at"],kw=data["realtime"]["charge_load"],delta=data["delta"],
                        ticks=900/data["demo"]["ingest"]["sample_interval"])
                if i%5==0 or now>=end:
                    sample["machine"]=resources()
                    sample["flink"]=rest(url)["state"]
                    sample["kafka"]={k["id"].split("inputs.")[-1]:k["value"] for k in rest(metrics+"?get="+",".join(keys))}
                    chk=rest(url+"/checkpoints")["counts"]
                    sample["checkpoints"]={k:chk[k] for k in ("completed","failed")}
            except Exception as exc:
                sample["error"]=type(exc).__name__
            print(json.dumps(sample),file=output,flush=True)
            if now>=end:break
            i+=1
            time.sleep(max(.05,2-(time.monotonic()-now)))
    print("Monitoring finished",stamp(),flush=True)

if __name__=="__main__":
    # Keep Windows awake only for this capture. Do not change the power plan.
    keep_awake=ctypes.windll.kernel32.SetThreadExecutionState
    keep_awake.argtypes=[ctypes.c_uint32]
    keep_awake.restype=ctypes.c_uint32
    if not keep_awake(0x80000001):
        raise RuntimeError("Cannot request temporary wakefulness")
    try:
        main()
    finally:
        keep_awake(0x80000000)
