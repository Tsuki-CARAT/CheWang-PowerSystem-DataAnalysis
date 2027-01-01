"""Independent dashboard, API and Agent. No process management outside the speed90 instance."""
from pathlib import Path
from contextlib import contextmanager
import json
import os
import shutil
import subprocess as sp
import sys
import time
from build import RUN,ROOT,HERE,build
import integrated as ig
import cluster
import pack

API=18570
AGENT=18571
WEB=18572
STOP=RUN/"stop.request"
MARKER=RUN/"active.json"
URL="http://127.0.0.1:18572/realtime"


def config():
    root=Path(os.getenv("CPW_INTEGRATION_CONFIG",str(ROOT))).resolve()
    if not (root/"implementation/history-api/.runtime/mysql-ca.pem").exists():
        root=ROOT.parent/"agent30"
    env=ig.env_for(root,True)
    env.update(CPW_REALTIME_DB="cpw_speed90",CPW_REALTIME_DB_USER="cpw_speed90_user",
               CPW_REALTIME_PASSWORD_FILE=str(cluster.PASSWORD),CPW_AGENT_STREAM="continuous_demo",
               CPW_GATEWAY_PORT=str(API),CPW_API=f"http://127.0.0.1:{API}",CPW_AGENT=f"http://127.0.0.1:{AGENT}",
               CPW_MODEL=f"http://127.0.0.1:{API}",CPW_STREAM=f"http://127.0.0.1:{API}",CPW_PREVIEW="0")
    return env


def overlay():
    target=RUN/"api"
    target.mkdir(exist_ok=True)
    for name in ("database.py","realtime.py"):
        original=(ig.API/name).read_text(encoding="utf-8-sig")
        if '"cpw_demo"' not in original:
            raise RuntimeError("隔离数据库配置已更改，请先核对路由")
        text=original.replace("cpw_demo","cpw_speed90").replace("(8198, 8322)",f"({WEB}, {API})")
        (target/name).write_text(text,encoding="utf8")
    # Put only the two isolated adapters first. Keep app, model & data paths unchanged.
    (target/"gateway.py").write_text(
        "import sys\nfrom pathlib import Path\nsys.path.insert(1, "+repr(str(ig.API))+")\n"
        "import database,realtime\nassert realtime.DEMO and Path(database.__file__).parent==Path(__file__).parent\n"
        "from app import app\n",encoding="utf8")
    return target


@contextmanager
def dashboard(env):
    processes=[]
    def launch(name,cmd,cwd,port=None):
        log=RUN/(name+".log")
        with log.open("ab") as f:
            p=sp.Popen([str(arg) for arg in cmd],env=env,cwd=cwd,stdin=sp.DEVNULL,
                       stdout=f,stderr=sp.STDOUT,creationflags=sp.CREATE_NO_WINDOW)
        processes.append(p)
        if port:
            for _ in range(125):
                if p.poll() is not None:break
                if ig.busy(port):return p
                time.sleep(.2)
            raise RuntimeError(f"启动失败，请查看 {log}")
        return p
    try:
        api_dir=overlay()
        for name,cwd,mod,p in (("api",api_dir,"gateway",API),("agent",ig.AGENT,"cpw_agent_api",AGENT)):
            launch(name,[sys.executable,"-B","-m","uvicorn",mod+":app","--host","127.0.0.1","--port",p],cwd,p)
        launch("web",[shutil.which("node"),"node_modules/vite/bin/vite.js","preview","--host","127.0.0.1",
                      "--strictPort","--port",WEB,"--outDir",RUN/"dist"],ig.WEB,WEB)
        if Path(ig.request(WEB,"runtime")["source_root"])!=ROOT:
            raise RuntimeError("工作树不符")
        if "cpw_speed90." not in str(ig.request(WEB,"realtime/current")["meta"]["provenance"]):
            raise RuntimeError("实时来源与独立库不符")
        yield launch,processes
    finally:
        for p in reversed(processes):
            if p.poll() is None:
                sp.run(["taskkill","/PID",str(p.pid),"/T","/F"],capture_output=True,creationflags=sp.CREATE_NO_WINDOW)
                p.wait(timeout=15)


def prepare(env):
    build()
    pack.prepare()
    sp.run([shutil.which("node"),"--input-type=module","-"],input=(HERE/"vite-build.mjs").read_bytes(),
           cwd=ig.WEB,env=env,check=True)
    cluster.provision()


def serve(ready=False):
    RUN.mkdir(exist_ok=True,parents=True)
    if any(ig.busy(p) for p in (API,AGENT,WEB)):
        if ig.busy(WEB) and "cpw_speed90." in str(ig.request(WEB,"realtime/current")["meta"]["provenance"]):
            print("已运行",URL)
            return
        raise RuntimeError("端口占用，未终止任何服务")
    env=config()
    if not ready:
        if ig.busy(18581) or cluster.worker_id():
            raise RuntimeError("独立加速进程仍在运行，未重复启动。")
        prepare(env)
        cluster.start_worker()
    cid=cluster.worker_id()
    if not cid or not any(j["state"]=="RUNNING" and j["name"]=="CPW-SPEED90-15min" for j in cluster.status()):
        raise RuntimeError("独立作业未就绪")
    STOP.unlink(missing_ok=True)
    try:
        with dashboard(env) as (launch,children):
            writer=launch("producer",[sys.executable,"-B","-u",HERE/"producer.py"],ROOT)
            MARKER.write_text(json.dumps({"pid":os.getpid(),"container":cid}),encoding="utf8")
            print("加速版",URL,"等待首窗提交。请保留运行窗口，使用停止90次加速演示.cmd 安全退出。",flush=True)
            while not STOP.exists():
                if any(p.poll() is not None for p in children):
                    raise RuntimeError("加速进程意外退出，请检查各服务日志")
                time.sleep(.6)
            writer.wait(timeout=55)
    finally:
        MARKER.unlink(missing_ok=True)
        if cluster.worker_id()==cid:
            cluster.stop_worker()


def stop():
    if not MARKER.exists():
        print("没有已登记的加速版服务。")
        return
    if json.loads(MARKER.read_text())["container"]!=cluster.worker_id():
        raise RuntimeError("作业归属已变更，未停止")
    STOP.touch()
    for _ in range(90):
        if not ig.busy(WEB) and not ig.busy(18581):
            print("加速演示已停止。原系统继续运行。")
            return
        time.sleep(1)
    raise RuntimeError("请检查加速版日志")


if __name__=="__main__":
    import msvcrt
    RUN.mkdir(exist_ok=True,parents=True)
    if "stop" in sys.argv:
        stop()
    elif "prepare" in sys.argv:
        prepare(config())
    else:
        with (RUN/"host.lock").open("a+b") as lock:
            if lock.tell()==0:
                lock.write(b"0")
                lock.flush()
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:
                print("加速版正在启动或已运行",URL)
                raise SystemExit(0)
            serve("ready" in sys.argv)
