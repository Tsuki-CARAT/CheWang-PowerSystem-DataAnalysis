"""Windows startup controller for this worktree's existing speed90 + P4 installation."""
import argparse
import ctypes
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import time
from contextlib import contextmanager

# Restrict Docker operations, including those performed by the existing helpers, to local Desktop.
os.environ.pop("DOCKER_CONTEXT", None)
os.environ["DOCKER_HOST"] = "npipe:////./pipe/dockerDesktopLinuxEngine"
os.environ["NO_PROXY"] = "localhost,127.0.0.1"
import host
import producer

ig, cluster, ROOT = host.ig, host.cluster, host.ROOT
BASE = ig.WEB / ".runtime"
LOG = BASE / "18.11"
PREVIEW = BASE / "p4-preview"
LOCKS = {18572: host.RUN / "host.lock", 18672: PREVIEW / "preview.lock"}
URL = "http://127.0.0.1:18672/realtime"
GROUPS = (("mysql", "zk", "kafka", "namenode"),
          ("datanode", "metastore", "resourcemanager"),
          ("hiveserver2", "nodemanager", "hmaster"),
          ("region", "flink-jm", "flink-tm", "spark"), ("hbase-rest",))
JOB = "CPW-SPEED90-15min"


class Blocked(RuntimeError):
    pass


def check(ok, message):
    if not ok:
        raise Blocked(message)


def say(*message):
    print(*message, flush=True)


@contextmanager
def exclusive(path):
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("a+b") as file:
        if file.tell() == 0:
            file.write(b"1")
            file.flush()
        file.seek(0)
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise Blocked(f"{path.name} 正在使用，请等待原操作完成。") from None
        yield


def held(path):
    if not path.exists():
        return False
    with path.open("r+b") as f:
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return True
        return False


def docker(*args, timeout=18):
    try:
        result = sp.run(["docker", *args], capture_output=True, timeout=timeout,
                        encoding="utf8", errors="replace", creationflags=sp.CREATE_NO_WINDOW)
    except (sp.TimeoutExpired, OSError):
        raise Blocked("本机 Docker 无响应，请打开 Docker Desktop 并确认使用 Linux 容器。") from None
    check(not result.returncode, f"Docker {args[0]} 失败，请检查本机 Docker Desktop 和课设容器。")
    return result.stdout.strip()


def platform(start):
    try:
        docker("version", "--format", "{{.Server.Version}}", timeout=8)
    except Blocked:
        if not start or not shutil.which("docker"):
            raise
        say("等待本机 Docker Desktop 启动…")
        docker("desktop", "start", "--timeout", "120", timeout=130)
    names = ["cpw-" + n for group in GROUPS for n in group]
    fmt = ('{{.Name}} {{index .Config.Labels "com.docker.compose.project"}} '
           '{{.HostConfig.NetworkMode}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}')
    rows = docker("inspect", "-f", fmt, *names).splitlines()
    check(len(rows) == len(names), "缺少课设容器，请按数据平台部署说明检查，未创建新库。")
    pending = set()
    for name, row in zip(names, rows):
        parts = row.split()
        check(parts[:3] == ["/"+name, "cpw-data-platform", "cpw-network"] and len(parts) == 5,
              f"{name} 归属不符，未接管。")
        if parts[3:] != ["running", "healthy"]:
            pending.add(name)
    if not start:
        check(not pending, "容器尚未就绪 " + " ".join(sorted(pending)))
    for name, row in zip(names, rows):
        if name not in pending:
            continue
        if row.split()[3] in ("created", "exited"):
            say("启动已有容器", name)
            docker("start", name, timeout=60)
        until = time.monotonic() + 120
        while docker("inspect", "-f", fmt, name).split()[3:] != ["running", "healthy"]:
            check(time.monotonic() < until, f"{name} 健康检查超时，请检查容器日志。")
            time.sleep(2)
    check(all(ig.busy(p) for p in (13306, 19092, 18081)), "MySQL、Kafka 或 Flink 本机端口未就绪。")
    until = time.monotonic() + (45 if start else 0)
    while cluster.base.get("http://127.0.0.1:18081/overview")["taskmanagers"] < 1:
        check(time.monotonic() < until, "共享 Flink 尚无 TaskManager，请等待后重试。")
        time.sleep(2)
    say(f"Docker 和 {len(names)} 个课设容器健康，MySQL、Kafka、Flink 就绪。")


def worker():
    cid = cluster.worker_id()
    if not cid:
        check(not ig.busy(18581) and not docker("ps", "-a", "--filter", "name=^/cpw-speed90$", "-q"),
              "18581 或 cpw-speed90 已被其他服务使用，未接管。")
        return ""
    info = docker("inspect", "-f", '{{.HostConfig.NetworkMode}} {{.State.Status}} {{(index (index .NetworkSettings.Ports "8081/tcp") 0).HostIp}} {{(index (index .NetworkSettings.Ports "8081/tcp") 0).HostPort}}', cid)
    check(info == "cpw-network running 127.0.0.1 18581", "独立容器绑定不符，请核对 cpw-speed90。")
    jobs = cluster.status()
    check(len(jobs) == 1 and (jobs[0]["name"], jobs[0]["state"]) == (JOB, "RUNNING"),
          "独立 Flink 作业归属或状态异常，请查看 http://127.0.0.1:18581/ 。")
    return cid


def source(reply):
    meta = reply["meta"]
    tables = {item.get("table") for item in meta.get("provenance", [])}
    check(meta.get("source_mode") == "continuous_demo" and "cpw_speed90.rt_window" in tables,
          "实时数据未指向 cpw_speed90，禁止接管。")
    return reply["data"]


def current(port):
    return ig.request(port, "realtime/current")


def port_group(port):
    ports = [port-2, port-1, port]
    used = [p for p in ports if ig.busy(p)]
    if not used:
        check(not held(LOCKS[port]), f"{port} 正在启动或退出，请稍后重试。")
        return False
    check(used == ports and held(LOCKS[port]),
          f"端口 {used} 已占用或服务不完整，未终止任何占用进程。请先用原启动入口检查。")
    return True


def owned(port):
    if not port_group(port):
        return False
    for p, route in ((port-2, "runtime"), (port-1, "agent/tools"), (port, "runtime"), (port, "agent/tools")):
        info = ig.request(p, route)
        check(Path(info["source_root"]).resolve() == ROOT, f"{p} 指向其他工作树，未接管。")
    source(current(port))
    if port == 18672:
        check("revision" in ig.request(port, "forecast/audit")["data"], "18672 不是预警管理版。")
    return True


def marker(cid):
    check(cid and host.MARKER.is_file() and json.loads(host.MARKER.read_text("utf8"))["container"] == cid,
          "加速服务与独立容器登记不一致，未接管。")


def inputs():
    host.config()
    check(shutil.which("node") and (ig.WEB/"node_modules/vite/bin/vite.js").is_file(),
          "缺少 Node.js 或大屏 Vite 依赖。")
    check(cluster.PASSWORD.is_file(), "缺少已部署的 speed90 配置，请按原部署说明准备隔离环境。")
    with producer.connect() as db, db.cursor() as cur:
        cur.execute("SELECT owner, IS_FREE_LOCK('cpw_speed90_writer') FROM owner_check")
        rows = cur.fetchall()
        check(len(rows) == 1 and rows[0][0] == "isolated-speed90", "隔离库标记异常。")
        frames = producer.frames(cur)
        check(set(frames) == set(range(69, 74)) and all(len(f)==3 and n>0 for f,n in frames.values()),
              "采样帧不完整，请核对 18.6-speed/ticks.json。")
    topics = cluster.AdminClient({"bootstrap.servers":"127.0.0.1:19092"}).list_topics(timeout=8).topics
    check(all(t in topics and len(topics[t].partitions)==1 for t in cluster.TOPICS), "隔离 Kafka 主题未就绪。")
    check(all(f.is_file() for f in (host.RUN/"speed90.jar", *cluster.jars(), host.RUN/"dist/index.html")),
          "缺少加速版构建文件，请先使用原 90 次加速演示脚本完成本机部署。")
    say("隔离库、五个时段的采样帧、Kafka 主题及本机构建已核对。")
    return rows[0][1] == 1


def retire_idle(cid):
    """Caller holds host.lock. Never append to an abandoned partial Flink window."""
    check(not host.MARKER.exists() and not any(ig.busy(p) for p in (18570,18571,18572)),
          "仍有已登记的服务或加速端口占用，取消恢复。")
    local = hashlib.sha256((host.RUN / "speed90.jar").read_bytes()).hexdigest()
    check(worker() == cid and docker("exec", cid, "sha256sum", "/tmp/speed90.jar").split()[0] == local,
          "独立作业与本地加速包不匹配，拒绝重启。")
    with producer.connect() as db, db.cursor() as cur:
        cur.execute("SELECT GET_LOCK('cpw_speed90_writer',0)")
        check(cur.fetchone()[0] == 1, "仍有生产者在写入，取消恢复。")
        cur.execute("SELECT owner FROM owner_check")
        check(cur.fetchone() == ("isolated-speed90",) and cluster.worker_id() == cid,
              "隔离作业归属变化，取消恢复。")
        say("回收没有生产者的本机独立作业，保留最后完整窗口。")
        docker("stop", "--time", "12", cid, timeout=40)
    until = time.monotonic()+20
    while cluster.worker_id() or ig.busy(18581):
        check(time.monotonic() < until, "独立作业尚未退出。")
        time.sleep(.5)


def speed_service(expected):
    with exclusive(LOCKS[18572]):
        check(not any(ig.busy(p) for p in (18570,18571,18572)), "加速端口已被占用。")
        check(inputs() and worker() == expected, "独立服务在检查期间发生变化。")
        if expected:
            retire_idle(expected)
        check(not host.MARKER.exists(), "遗留登记文件，请检查原服务是否退出。")
        # Prevent automatic sleep only while this controller's replay process is alive.
        wake = ctypes.windll.kernel32.SetThreadExecutionState
        wake.argtypes = [ctypes.c_uint32]
        wake.restype = ctypes.c_uint32
        if not wake(0x80000001):
            say("未能请求临时保持唤醒，演示期间请保持电脑唤醒。")
        try:
            cluster.start_worker()
            host.serve(ready=True)
        finally:
            wake(0x80000000)


def launch(port, cid=""):
    args = ([Path(__file__), "_speed", cid or "-"] if port == 18572
            else [host.HERE / "p4_preview.py"])
    logfile = LOG / f"{port}.log"
    with logfile.open("ab") as log:
        child = sp.Popen([sys.executable, "-B", "-X", "utf8", "-u", *args],
                         cwd=ROOT, stdin=sp.DEVNULL, stdout=log, stderr=sp.STDOUT,
                         creationflags=sp.CREATE_NO_WINDOW)
    until = time.monotonic()+180
    notice = 0
    while time.monotonic() < until:
        check(child.poll() is None, f"{port} 启动进程已退出，请检查 {logfile}")
        if ig.busy(port) and (port != 18572 or host.MARKER.exists()):
            if owned(port):
                return
        if time.monotonic() >= notice:
            say("正在启动", port, "，后台日志", logfile.name)
            notice = time.monotonic()+12
        time.sleep(.5)
    raise Blocked(f"{port} 启动超时，保留已有进程。请先查看 {logfile}")


def snapshot(port):
    r = current(port)
    data = source(r)
    demo = data["demo"]
    ingest = demo.get("ingest") or {}
    return (demo["sequence_no"], data["slot"], data["realtime"]["charge_load"],
            r["meta"]["status"] == "running" and ingest.get("sample_interval") == 10
            and data["delta"] == {"charge_load":0, "veh":0, "chg_veh":0})


def verify_flow(seconds=45):
    first = max(snapshot(p)[0] for p in LOCKS)
    say("正在等候新的 90 次采样完整窗口，起始序号", first)
    until = time.monotonic()+seconds
    while time.monotonic() < until:
        a, b = (snapshot(p) for p in LOCKS)
        if a == b and a[3] and a[0] > first:
            say(f"双端实时对账通过，完成序号 {first} → {a[0]}，slot{a[1]}，充电负荷 {a[2]:,.1f} kW。")
            return a
        time.sleep(.7)
    raise Blocked("未观察到两端一致的新窗口，请核查加速版 producer.log、18581 作业和断流提示。")


def check_features():
    health = ig.request(18672,"health")
    check(health.get("source") == "mysql" and health.get("days") == 7, "历史数据未覆盖七天。")
    agent = ig.request(18672,"agent/tools")
    check(agent.get("gateway") == "cpw-readonly" and agent.get("sql_ready"), "智能问数 SQL 网关未就绪。")
    for name, version in (("v5","cpw-swin-v5"), ("full82","cpw-swin-full82-v1")):
        r = ig.request(18672,"forecast/metrics?model="+name)
        check(r["meta"]["model_version"] == version, name+" 预测接口版本不符。")
    say("七天历史、智能问数 SQL、V5 和 Full82 预测接口正常。DeepSeek",
        "已配置（未发起付费请求）。" if agent.get("deepseek_configured") else "未配置，请检查 Agent .env。")


def start(open_page):
    # Reject port conflicts first. Existing APIs may depend on a stopped MySQL.
    for port in LOCKS:
        port_group(port)
    platform(True)
    speed, preview = (owned(p) for p in LOCKS)
    idle = inputs()
    cid = worker()
    if speed:
        marker(cid)
        check(not idle, "加速服务仍在，但生产者未持有写入锁。请先诊断。")
        say("复用已运行的 18572。")
    else:
        check(idle and not host.MARKER.exists(), "已有生产者或未清理的登记，拒绝重复启动。")
        if cid:
            say("检测到独立作业遗留，将复核容器、作业包和写入锁后恢复。")
        launch(18572,cid)
        marker(worker())
    if preview:
        say("复用已运行的预警管理版 18672。")
    else:
        launch(18672)
    check_features()
    verify_flow()
    say("答辩系统已就绪，可关闭本窗口。",URL)
    if open_page:
        try:
            os.startfile(URL)
        except OSError:
            say("无法自动打开浏览器，请手动访问上方地址。")


def stop():
    speed, preview = (owned(p) for p in LOCKS)
    if speed:
        marker(worker())
    if preview:
        say("正在关闭本工作树的预警管理版…")
        sp.run([sys.executable, "-B", host.HERE/"p4_preview.py", "stop"], cwd=ROOT,
               check=True, timeout=55)
        check(not any(ig.busy(p) for p in (18670,18671,18672)), "管理版尚未退出。")
    if speed:
        say("等待当前采样窗口提交后停止独立回放…")
        marker(worker())
        host.stop()
        check(not any(ig.busy(p) for p in (18570,18571,18572,18581)) and not cluster.worker_id(),
              "加速服务尚未完全退出，请运行诊断。")
    elif ig.busy(18581):
        say("18581 仍有未登记的作业，未停止。请用一键启动复核归属。")
    say("两个大屏入口均已关闭。共享容器、正式回放和其他项目保持原状。")


def reason(exc):
    if isinstance(exc, Blocked):
        return str(exc)
    if isinstance(exc, (KeyError, FileNotFoundError, ValueError)):
        return "缺少文件、配置或接口字段，请核对本机部署和工作树。"
    return f"{type(exc).__name__}，请检查 Docker、端口和本机依赖。"


def diagnose():
    failures = []
    def probe(name, fn):
        try:
            return fn()
        except Exception as exc:
            say("检查未通过", name, reason(exc))
            failures.append(name)
    probe("课设平台", lambda: platform(False))
    idle = probe("采样和数据库", inputs)
    cid = probe("独立 Flink",worker)
    say("独立 Flink", "运行中" if cid else "未就绪")
    states = {}
    for port in LOCKS:
        states[port] = probe(str(port),lambda: owned(port))
        if states[port]:
            snap = probe("实时窗口",lambda: snapshot(port))
            if snap:
                say(port,"序号",snap[0],"slot",snap[1],"实时对账正常" if snap[3] else "停更或数据需核对")
        else:
            say(port,"未运行或无法核实归属")
    if states[18672]:
        probe("管理版接口",check_features)
    if states[18572]:
        probe("作业登记",lambda: marker(cid))
    if all(states.values()):
        probe("实时更新",lambda: verify_flow(18))
    if cid and idle:
        say("独立 Flink 仍在，生产者已离线。可运行一键启动核对并恢复。")
    check(not failures and all(states.values()) and cid and idle is False,
          "系统未完全就绪。请按上面的提示检查或双击一键启动。")
    say("全部检查通过。",URL)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action",choices=("start","stop","status"))
    parser.add_argument("--no-browser",action="store_true")
    args = parser.parse_args()
    if args.action == "status":
        diagnose()
        return
    with exclusive(LOG/"control.lock"):
        if args.action == "start":
            start(not args.no_browser)
        else:
            stop()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "_speed":
        speed_service("" if sys.argv[2] == "-" else sys.argv[2])
    else:
        try:
            main()
        except KeyboardInterrupt:
            raise SystemExit("操作中断。如已启动后台服务，请双击诊断检查。")
        except Exception as exc:
            say("操作未完成。",reason(exc))
            say("日志目录",LOG,"及",host.RUN,"和",PREVIEW)
            raise SystemExit(1)
