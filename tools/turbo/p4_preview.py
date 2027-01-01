"""Local P4 preview using the running speed90 data source. No Kafka job management."""
from contextlib import contextmanager
import shutil
import subprocess
import time
import host


@contextmanager
def serve(test=False, build=True):
    ig = host.ig
    host.API, host.AGENT, host.WEB = 18670, 18671, 18672
    if any(ig.busy(port) for port in (host.API, host.AGENT, host.WEB)):
        raise RuntimeError("18670–18672 已占用，未停止任何服务。请检查现有预警管理版。")
    host.RUN = ig.WEB / ".runtime" / "p4-preview"
    host.RUN.mkdir(parents=True, exist_ok=True)
    env = host.config()
    env.update(CPW_P4_PROFILE="test" if test else "demo", VITE_P4_MANAGED="1")
    if build:
        code = (host.HERE / "vite-build.mjs").read_text("utf8")
        code = code.replace(".runtime/18.6-speed/dist", ".runtime/p4-preview/dist")
        if ".runtime/p4-preview/dist" not in code:
            raise RuntimeError("请核对独立构建目录")
        subprocess.run([shutil.which("node"), "--input-type=module", "-"],
                       input=code.encode("utf8"), env=env, cwd=ig.WEB, check=True)
    with host.dashboard(env) as (_, children):
        ig.request(host.WEB, "forecast/audit")
        yield children


if __name__ == "__main__":
    import msvcrt
    import sys

    directory = host.ig.WEB / ".runtime" / "p4-preview"
    directory.mkdir(exist_ok=True, parents=True)
    stop = directory / "stop.request"
    if "stop" in sys.argv:
        if not host.ig.busy(18672):
            print("预警管理版当前未运行。")
            raise SystemExit
        stop.touch()
        for _ in range(120):
            if not any(host.ig.busy(p) for p in (18670,18671,18672)):
                print("预警管理版已停止。")
                raise SystemExit
            time.sleep(.25)
        raise RuntimeError("未确认预警管理版已停止，没有强行关闭其他程序。")
    with (directory / "preview.lock").open("a+b") as lock:
        if not lock.tell():
            lock.write(b"1")
            lock.flush()
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            print("预警管理版已启动或正在启动 http://127.0.0.1:18672/forecast")
            raise SystemExit
        previous = stop.stat().st_mtime_ns if stop.exists() else None
        with serve() as children:
            print("预警管理版 http://127.0.0.1:18672/forecast?slot=72&grid=100_119", flush=True)
            print("保持本窗口打开。双击停止预警管理版.cmd 退出，保留原加速服务。", flush=True)
            while all(p.poll() is None for p in children):
                if stop.exists() and stop.stat().st_mtime_ns != previous:
                    break
                time.sleep(.25)
