"""Coordinate only this workspace's isolated cpw_demo producer and Flink job."""
import json
import shutil
import subprocess as sp
import sys
from pathlib import Path

import realtime_demo as demo

ROOT = demo.ROOT
LEGACY = ROOT.parent / "agent30"
STATE = Path("implementation/history-api/.runtime/demo/state.json")
MODES = {"fast":(900,5), "complete":(10,0)}
NAMES = {"fast":"五秒演示","complete":"完整采样"}


class Cancelled(Exception):
    """User declined, no resources changed."""


def find_owner():
    jobs = demo.demo_jobs()
    if len(jobs)>1:
        raise RuntimeError("演示作业不唯一，请人工核对。")
    matches = []
    for root in (ROOT, LEGACY):
        path = root / STATE
        if not path.exists():
            continue
        record = json.loads(path.read_text(encoding="utf-8-sig"))
        if jobs and jobs[0]["jid"]==record.get("job_id"):
            matches.append((root,record))
        elif record.get("producer") and demo.alive(record["producer"]):
            raise RuntimeError("发现未配对的演示生产者，未接管。")
    if not jobs:
        return None
    if len(matches)!=1 or jobs[0]["state"]!="RUNNING":
        raise RuntimeError("演示作业归属不明或仍在切换，未接管。")
    root,record = matches[0]
    p=record.get("producer")
    if p and Path(p["log"]).resolve() != (root/STATE).parent/"producer.log":
        raise RuntimeError("生产者目录不匹配，未停止。")
    return root,record


def preflight(config):
    for tool in ("docker","javac","jar"):
        if not shutil.which(tool):
            raise RuntimeError("缺少工具 "+tool)
    if not (config/"implementation/data-platform/secrets/demo.txt").is_file():
        raise RuntimeError("缺少演示数据库配置。")
    if demo.admin("SELECT owner FROM cpw_demo.demo_meta WHERE id=1;").strip()!="cpw-local-continuous-demo-v1":
        raise RuntimeError("隔离库归属不一致。")
    if not (ROOT/"01-数据/ods").is_dir():
        raise RuntimeError("缺少本地 ODS。")


def stop_verified(root,record):
    # Lock the source manager before checking the job ID and Windows creation time again.
    import msvcrt
    path=root/STATE
    with (path.parent/"manager.lock").open("r+b") as lock:
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        live=json.loads(path.read_text(encoding="utf-8-sig"))
        jobs=demo.demo_jobs()
        if (live.get("producer")!=record.get("producer") or live["job_id"]!=record["job_id"]
                or [j["jid"] for j in jobs]!=[record["job_id"]]):
            raise RuntimeError("演示作业已变化，请重新选择。")
        demo.stop_process(live.get("producer"))
        demo.cancel_demo_job(live)
        live.update(phase="stopped",after_stop=demo.formal_digest())
        live["formal_unchanged"]=live["after_stop"]["sha256"]==live.get("baseline",{}).get("sha256")
        temp=path.with_suffix(".switch.tmp")
        temp.write_text(json.dumps(live,ensure_ascii=False,indent=2),encoding="utf-8")
        temp.replace(path)


def start_new(mode, env):
    interval,seconds=MODES[mode]
    cmd=[sys.executable,"-B",str(ROOT/"tools/realtime_demo.py"),"start","--stream-only",
         "--interval",str(interval),"--window-seconds",str(seconds)]
    sp.run(cmd,env=env,cwd=ROOT,check=True)
    state=demo.load_state()
    if (state.get("interval"),state.get("window_seconds"))!=MODES[mode]:
        raise RuntimeError("启动后模式与预期不一致。")
    return state["job_id"]


def switch(mode, config, env, confirm=input):
    import integrated as ig
    if mode not in MODES:
        raise ValueError(mode)
    owner=find_owner()
    if ig.busy(8322):
        runtime=ig.request(8322,"runtime")
        if Path(runtime.get("source_root","")).resolve() not in (ROOT,LEGACY):
            raise RuntimeError("8322 不属于本项目，拒绝接管。")
    previous=None
    if owner:
        root,state=owner
        previous=next((k for k,v in MODES.items() if v==(state.get("interval"),state.get("window_seconds"))),None)
        if not previous:
            raise RuntimeError("未知演示速度，保留原任务。")
        if mode==previous and demo.alive(state.get("producer")):
            print("接入现有"+NAMES[mode]+"，保留原任务。",flush=True)
            return None
        if confirm("当前为"+NAMES[previous]+"，是否仅重启隔离演示并切到"+NAMES[mode]+"？[y/N] ").strip().lower() not in ("y","yes","是","确认"):
            raise Cancelled("已取消，原回放保持不变。")
    preflight(config)
    if owner:
        print("正在停止已核验的隔离演示，保留正式作业和原网关。",flush=True)
        stop_verified(root,state)
    try:
        return start_new(mode,env)
    except (sp.CalledProcessError,RuntimeError):
        if previous and previous!=mode and not demo.demo_jobs():
            print("新模式未能启动，正在恢复原演示速度。",flush=True)
            start_new(previous,env)
        raise
