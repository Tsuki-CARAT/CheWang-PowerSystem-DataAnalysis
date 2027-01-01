"""Start/stop only the joint test instance. Never switch the original launcher."""
from pathlib import Path
import os, sys, time, subprocess, msvcrt
import lab
import integrated as ig

PORTS=(18770,18771,18772,18781)
URL="http://127.0.0.1:18772/realtime"


def ready():
    if not (lab.LAB/"active.json").is_file() or not all(ig.busy(p) for p in PORTS):
        return False
    try:
        if ig.request(18772,"joint-health").get("service")!="joint15":
            return False
        rt=ig.request(18772,"realtime/current")
        audit=ig.request(18772,"forecast/audit")
        return (rt["meta"]["status"]=="running" and audit["data"]["revision"]>=1 and
                any(x["table"]=="cpw_s5lab.rt_window" for x in rt["meta"]["provenance"]))
    except Exception:
        return False


def start(offline,open_page):
    if ready():
        print("联合验收版已运行，未重复启动。",URL)
    else:
        if any(ig.busy(p) for p in PORTS):
            raise RuntimeError("测试端口已被占用。未终止其他进程。")
        print("正在构建独立联调版，请保留此窗口。",flush=True)
        lab.prepare()
        cfg=dict(os.environ,CPW_JOINT_OFFLINE="1" if offline else "0")
        receipts=lab.LAB/"commits.jsonl"
        size=receipts.stat().st_size if receipts.is_file() else 0
        with (lab.LAB/"joint.log").open("ab") as log:
            child=subprocess.Popen([sys.executable,"-B","-X","utf8","-u",__file__,"serve"],
                cwd=lab.ROOT,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                env=cfg,creationflags=subprocess.CREATE_NO_WINDOW)
        for _ in range(150):
            if child.poll() is not None:
                raise RuntimeError("联合验收版已退出，请检查 .runtime/18.15/joint.log")
            if receipts.exists() and receipts.stat().st_size>size and ready():
                break
            time.sleep(1)
        else:
            if (lab.LAB/"active.json").exists():
                lab.engine().stop()
            raise RuntimeError("启动超时，请检查独立运行日志")
        print("联合验收版新窗口已就绪。",URL)
    if open_page:
        os.startfile(URL)


def main():
    mode=sys.argv[1]
    if mode=="serve":
        lab.serve()
        return
    lab.LAB.mkdir(parents=True,exist_ok=True)
    with (lab.LAB/"control.lock").open("a+b") as f:
        if not f.tell():
            f.write(b"1");f.flush()
        f.seek(0)
        msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        if mode=="start":
            start("--offline" in sys.argv,"--no-browser" not in sys.argv)
        elif mode=="stop":
            if not (lab.LAB/"active.json").exists():
                print("没有已登记的联合验收实例，其他版本保持原样。")
                return
            lab.engine().stop()
            if any(ig.busy(p) for p in PORTS):
                raise RuntimeError("仍有测试端口在使用，未强制关闭")
        elif mode=="status":
            print("running" if ready() else "not ready",URL)
        else:
            raise SystemExit("start | status | stop")


if __name__=="__main__":
    main()
