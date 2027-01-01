"""Generate an isolated 90-tick test deployment. No changes to turbo or the live dashboards."""
from pathlib import Path
import os
import tune
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TURBO = HERE.parent / "turbo"
WEB = ROOT / "preparation/dashboard/web"
LAB = WEB / ".runtime/18.14"
GEN = LAB / "engine"
BASE = WEB / ".runtime/18.6-speed"
os.environ.pop("DOCKER_CONTEXT", None)
os.environ["DOCKER_HOST"] = "npipe:////./pipe/dockerDesktopLinuxEngine"
os.environ["NO_PROXY"] = "localhost,127.0.0.1"
os.environ["PYTHONUTF8"] = "1"
sys.path[:0] = [str(GEN), str(TURBO), str(HERE.parent)]


def once(s, old, new):
    if s.count(old) != 1:
        raise RuntimeError("Upstream source changed: "+old[:50])
    return s.replace(old, new)


def read(path):
    return path.read_text("utf-8-sig")


def isolate(s):
    return (s.replace("18.6-speed", "18.14").replace("speed90", "s5lab")
             .replace("SPEED90", "S5LAB").replace("1857", "1877").replace("18581", "18781"))


def build_files():
    import integrated as ig
    if any(ig.busy(p) for p in [18770,18771,18772,18781]):
        raise RuntimeError("Lab ports are busy")
    GEN.mkdir(exist_ok=True,parents=True)
    def store(name, code):
        compile(code, str(GEN/name), "exec")
        (GEN/name).write_text(code, encoding="utf8")

    # Compile the reviewed aggregator from source with only the lab namespace and timing hooks.
    b = isolate(read(TURBO/"build.py"))
    b = once(b,"HERE=Path(__file__).resolve().parent",f"HERE=Path({str(TURBO)!r})")
    # The source generator emits cpw-demo- names, so the normal build's output replacements apply.
    b = once(b,'    (RUN/"Speed90.java").write_text', '''    s=s.replace("String start=fmt(sourceTime(ctx.getCurrentKey()))","long timerMs=System.currentTimeMillis();String start=fmt(sourceTime(ctx.getCurrentKey()))")
    s=s.replace('cfg.setProperty("linger.ms","10");','cfg.setProperty("linger.ms","10");cfg.setProperty("compression.type","lz4");')
    s=s.replace("db.commit();", 'long commitMs=System.currentTimeMillis();db.commit();System.out.println("LAB_TIMER "+ctx.getCurrentKey()+" "+timerMs+" "+commitMs+" "+System.currentTimeMillis());')
    if s.count("LAB_TIMER")!=1 or ("cpw_"+"speed90" in s or "cpw-"+"speed90" in s) or "cpw_s5lab?" not in s:
        raise RuntimeError("Incorrect deployment scope")
    (RUN/"Speed90.java").write_text''')
    b=once(b, '    (RUN/"Speed90.java").write_text', '    import tune\n    s=tune.java(s)\n    (RUN/"Speed90.java").write_text')
    store("build.py",b)
    c = isolate(read(TURBO/"cluster.py"))
    c = once(c, 'ROOT/"implementation/data-platform/secrets/s5lab.txt"', 'RUN/"s5lab.txt"')
    c=once(c,'PASSWORD=RUN/"s5lab.txt"', 'PASSWORD=RUN.parent/"18.13/s5lab.txt"')
    store("cluster.py",tune.cluster(c))
    p = isolate(read(TURBO/"producer.py"))
    p = once(p, "pace=6.0", "pace=1.80")
    p = once(p, '"linger.ms":2', '"linger.ms":2,"compression.type":"lz4"')
    # Reserve time for Flink and commit without increasing sustained load.
    p = once(p, '            if (RUN/"stop.request").is_file():',
             '            time.sleep(max(0,began+2.85-time.monotonic()))\n            if (RUN/"stop.request").is_file():')
    p = once(p, "began=time.monotonic()", "began=time.monotonic(); sent_at=time.time_ns()//1000000")
    p = once(p, "pending=producer.flush(25)", "end_send=time.time_ns()//1000000; pending=producer.flush(25); acked=time.time_ns()//1000000")
    p = once(p, "result=dict(slot=", "result=dict(sent_at=sent_at,end_send=end_send,acked=acked,seen_at=time.time_ns()//1000000,slot=")
    store("producer.py",tune.producer(p))
    h = isolate(read(TURBO/"host.py"))
    h = once(h, 'from build import RUN,ROOT,HERE,build','from build import RUN,ROOT,build\nHERE=Path(__file__).resolve().parent')
    h = once(h,'    pack.prepare()', '''    # Reuse only validated per-tick ODS inputs. No window outputs are copied.
    base=ig.WEB/".runtime/18.6-speed"
    meta=json.loads((base/"ticks.json").read_text("utf8"))
    if sorted(meta["slots"])!=["69","70","71","72","73"] or len(meta["ids"])!=5000:
        raise RuntimeError("Unexpected ODS layout")
    for slot, headers in meta["slots"].items():
        if len(headers)!=3:raise RuntimeError("Incomplete input")
        for i,entry in enumerate(headers):
            file=base/f"tick-{slot}-{i}.bin"
            if __import__("hashlib").sha256(file.read_bytes()).hexdigest()!=entry["sha256"]:
                raise RuntimeError("Input checksum failed")
            shutil.copyfile(file,RUN/file.name)
    shutil.copyfile(base/"ticks.json",RUN/"ticks.json")''')
    h = once(h, '    return env', '''    env.update(CPW_LOCAL_VERIFY="1", VITE_P4_MANAGED="1")
    return env''')
    h = once(h, '    return target', '''    with (target/"gateway.py").open("a",encoding="utf8") as f:
        f.write("""
from fastapi.responses import JSONResponse
@app.middleware("http")
async def lab_only(request,call_next):
    if request.method not in {"GET","HEAD","OPTIONS"}:
        return JSONResponse({"detail":"Test instance is read only"},status_code=405)
    return await call_next(request)
""")
    return target''')
    h = once(h, "使用停止90次加速演示.cmd 安全退出", "在集成目录使用同一 Python 执行 tools/speed14/lab.py stop 安全退出本测试")
    h = once(h, '"preview","--host"', '"preview","--config",HERE/"vite.config.mjs","--host"')
    h = once(h, '"--host","127.0.0.1","--port",p]', '"--host","127.0.0.1","--port",p,"--timeout-keep-alive","30"]')
    (GEN/"vite.config.mjs").write_text(read(HERE/"vite.config.mjs"),encoding="utf8")
    store("host.py",h)
    (GEN/"vite-build.mjs").write_text(read(HERE/"vite-build.mjs"),encoding="utf8")
    for f in ["host.py","build.py","producer.py","cluster.py"]:
        txt=read(GEN/f)
        if any(name in txt for name in ("cpw_speed90", "cpw-speed90", "18581", "18572")):
            raise RuntimeError("Lab isolation check failed "+f)


def engine():
    import importlib
    importlib.invalidate_caches()
    for part in ("host", "producer", "build", "cluster"):
        if not (GEN/(part+".py")).is_file():
            raise SystemExit("Missing isolated engine. Run prepare first.")
    import host
    if (Path(host.__file__).resolve().parent != GEN or
            Path(host.cluster.__file__).resolve().parent != GEN or
            (host.API,host.AGENT,host.WEB)!=(18770,18771,18772) or
            host.STOP != LAB/"stop.request" or host.cluster.LABEL!="cpw.s5lab=isolated-v1"):
        raise RuntimeError("Lab identity mismatch")
    if host.RUN!=LAB or host.WEB!=18772 or host.cluster.NAME!="cpw-s5lab" or host.cluster.PASSWORD!=LAB.parent/"18.13/s5lab.txt":
        raise RuntimeError("Wrong instance")
    return host


if __name__ == "__main__":
    mode=sys.argv[1]
    if mode=="generate":
        build_files()
    elif mode=="prepare":
        build_files()
        h=engine()
        if h.cluster.worker_id():
            raise SystemExit("Test worker already exists")
        h.prepare(h.config())
    elif mode=="run":
        h=engine()
        if any(h.ig.busy(p) for p in [18770,18771,18772,18781]) or h.cluster.worker_id():
            raise SystemExit("Test instance already running")
        if not (LAB/"dist/index.html").exists():
            raise SystemExit("Please run prepare first")
        import ctypes
        wake=ctypes.windll.kernel32.SetThreadExecutionState
        wake.argtypes=[ctypes.c_uint32]
        wake.restype=ctypes.c_uint32
        if not wake(0x80000001):
            raise RuntimeError("Could not request temporary wakefulness")
        try:
            h.cluster.start_worker()
            h.serve(ready=True)
        finally:
            wake(0x80000000)
    elif mode=="stop":
        h=engine()
        h.stop()
    else:
        raise SystemExit("generate | prepare | run | stop")
