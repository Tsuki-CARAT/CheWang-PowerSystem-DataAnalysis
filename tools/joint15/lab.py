"""Independent joint deployment built from the accepted step 18.14 pipeline."""
from pathlib import Path
import importlib.util
import os
import sys
import shutil

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BASE = HERE.parent/"speed14"
sys.path.insert(1,str(BASE))
spec=importlib.util.spec_from_file_location("accepted14",BASE/"lab.py")
base=importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
LAB = base.WEB/".runtime/18.15"
GEN = LAB/"engine"
sys.path.remove(str(base.GEN))
sys.path.insert(0,str(GEN))
base.LAB=LAB
base.GEN=GEN
adapt=base.isolate
base.isolate=lambda s:adapt(s).replace("18.14","18.15")
once=base.once


def engine():
    h=base.engine()
    if h.RUN!=LAB or h.MARKER!=LAB/"active.json":
        raise RuntimeError("Wrong deployment")
    return h


def prepare():
    import integrated as ig
    if any(ig.busy(p) for p in (18770,18771,18772,18781)):
        raise RuntimeError("请先停止原隔离测试，未强制切换。")
    base.build_files()
    source=base.read(GEN/"host.py")
    source=once(source,'    env.update(CPW_LOCAL_VERIFY="1", VITE_P4_MANAGED="1")',
        '''    env.pop("CPW_LOCAL_VERIFY",None)
    env.update(CPW_P4_PROFILE="demo",VITE_P4_MANAGED="1")''')
    # Use the real API modules; isolate only their data adapters and the policy store.
    start=source.index('    with (target/"gateway.py").open("a"')
    end=source.index('    return target',start)
    source=source[:start]+'''    policy=(ig.API/"forecast_policy.py").read_text("utf-8-sig")
    if "18672" not in policy or "18670" not in policy:
        raise RuntimeError("Check policy origins")
    policy=policy.replace("18672","18772").replace("18670","18770")
    (target/"forecast_policy.py").write_text(policy,encoding="utf8")
    with (target/"gateway.py").open("a",encoding="utf8") as f:
        f.write("""
import forecast_policy
if forecast_policy.DB.resolve()!=Path(__file__).resolve().parent/".runtime/p4-demo.sqlite3":
    raise RuntimeError("Wrong policy store")
@app.get("/api/v1/joint-health")
def identity():
    return dict(service="joint15", realtime="cpw_s5lab", policy="isolated")
""")
'''+source[end:]
    source=once(source,"        log=RUN/",'''        child_env=env.copy()
        if name=="agent" and env.get("CPW_JOINT_OFFLINE")=="1":
            child_env["CPW_LOCAL_VERIFY"]="1"
            child_env.pop("DEEPSEEK_API_KEY",None)
        log=RUN/''')
    source=once(source,"env=env,cwd=cwd","env=child_env,cwd=cwd")
    source=source.replace("在集成目录使用同一 Python 执行 tools/speed14/lab.py stop","双击停止联合验收版.cmd")
    compile(source,"host.py","exec")
    (GEN/"host.py").write_text(source,encoding="utf8")
    vite=base.read(GEN/"vite-build.mjs").replace("18.14","18.15").replace("隔离加速回放","联合验收回放")
    (GEN/"vite-build.mjs").write_text(vite,encoding="utf8")
    h=engine()
    if h.cluster.worker_id():
        raise RuntimeError("旧测试实例仍在运行")
    h.prepare(h.config())


def serve():
    import ctypes
    h=engine()
    if any(h.ig.busy(p) for p in (18770,18771,18772,18781)) or h.cluster.worker_id():
        raise RuntimeError("检测到已有隔离实例，未强制切换")
    wake=ctypes.windll.kernel32.SetThreadExecutionState
    wake.argtypes=[ctypes.c_uint32]
    wake.restype=ctypes.c_uint32
    if not wake(0x80000001):
        raise RuntimeError("Cannot request temporary wakefulness")
    try:
        h.cluster.start_worker()
        cid=h.cluster.worker_id()
        try:
            h.serve(ready=True)
        finally:
            if cid and h.cluster.worker_id()==cid:
                h.cluster.stop_worker()
    finally:
        wake(0x80000000)
