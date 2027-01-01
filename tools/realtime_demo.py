"""Manage isolated ODS -> Kafka -> Flink -> MySQL -> Vue continuous replay.

Business tables in cpw_app are never written by this tool or its demo account.
Run `start`, `pause`, `resume`, `stop`, or `status`. `stop` retains the demo UI
so the eight-second stale state remains visible. `shutdown` also closes its UI.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess as sp
import sys
import time
import urllib.request
import msvcrt
from datetime import datetime

from prepare_demo_sources import prepare, OUT, ROOT

RUNTIME = ROOT / "implementation/history-api/.runtime/demo"
STATE = RUNTIME / "state.json"
PASSWORD = Path(os.environ.get("CPW_REALTIME_PASSWORD_FILE") or ROOT / "implementation/data-platform/secrets/demo.txt")
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))
ENV = {**os.environ, "PYTHONUTF8": "1", "NO_PROXY": "127.0.0.1,localhost"}
ENV.update(CPW_REALTIME_DB="cpw_demo", CPW_REALTIME_DB_USER="cpw_demo_user",
           CPW_REALTIME_PASSWORD_FILE=str(PASSWORD))


def run(*args, input=None, timeout=120):
    result = sp.run([str(a) for a in args], input=input, capture_output=True,
                    text=True, encoding="utf-8", errors="replace", timeout=timeout, env=ENV)
    if result.returncode:
        # Never include SQL/passwords in exceptions.
        raise RuntimeError(f"Command failed ({args[0]}). " + result.stderr[-1800:])
    return result.stdout


def admin(sql):
    return run("docker", "exec", "-i", "cpw-mysql", "sh", "-ec",
               'export MYSQL_PWD="$(cat /run/secrets/cpw_root_password)"; '
               'exec mysql --protocol=socket -uroot --batch --raw --skip-column-names', input=sql)


def get(url):
    with HTTP.open(url, timeout=15) as response:
        return json.load(response)


def write_state(s):
    RUNTIME.mkdir(parents=True, exist_ok=True)
    temp = STATE.with_suffix(".tmp")
    temp.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(STATE)


def load_state():
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}


def alive(p):
    if not p:
        return False
    result = run("powershell.exe", "-NoProfile", "-Command",
                 f"$p=Get-Process -Id {int(p['pid'])} -ErrorAction SilentlyContinue; if($p){{$p.StartTime.ToUniversalTime().Ticks}}; exit 0")
    return result.strip() == str(p["start_ticks"])


def spawn(name, args, cwd, **env):
    log = RUNTIME / f"{name}.log"
    with log.open("ab") as f:
        proc = sp.Popen([str(a) for a in args], cwd=cwd, env={**ENV, **env}, stdin=sp.DEVNULL,
                        stdout=f, stderr=sp.STDOUT, creationflags=sp.CREATE_NO_WINDOW)
    ticks = run("powershell.exe", "-NoProfile", "-Command",
                f"(Get-Process -Id {proc.pid}).StartTime.ToUniversalTime().Ticks").strip()
    if not ticks.isdigit():
        raise RuntimeError(f"{name} exited. Check {log}")
    return dict(pid=proc.pid, start_ticks=ticks, log=str(log))


def stop_process(record):
    if alive(record):
        # Windows venv launchers may spawn a base-python child. Restrict termination
        # to this recorded PID tree after checking the original creation time.
        run("taskkill.exe", "/PID", str(record["pid"]), "/T", "/F")


def formal_digest():
    sql = """SELECT 'windows',COUNT(*),COALESCE(BIT_XOR(CRC32(CONCAT_WS('|',window_start,window_end,charge_load,veh,chg_veh,online_piles,missing_grids,missing_ratio,source_mode,last_update))),0) FROM cpw_app.rt_window;
    SELECT 'grids',COUNT(*),COALESCE(BIT_XOR(CRC32(CONCAT_WS('|',grid_id,window_start,charge_load,veh,chg_veh,last_update))),0) FROM cpw_app.rt_grid_15min;
    SELECT 'alerts',COUNT(*),COALESCE(BIT_XOR(CRC32(CONCAT_WS('|',alert_id,active,threshold,ack_by,ack_at,last_update))),0) FROM cpw_app.rt_alert;
    SELECT 'progress',id,last_update,event_ts,source_mode,late_events FROM cpw_app.rt_progress;
    SELECT 'rules',rule_id,priority,threshold,updated_at FROM cpw_app.rt_rule_config ORDER BY rule_id;"""
    rows = admin(sql).strip()
    return dict(sha256=hashlib.sha256(rows.encode()).hexdigest(), rows=rows)


def provision():
    existing = admin("SELECT SCHEMA_NAME FROM information_schema.schemata WHERE SCHEMA_NAME='cpw_demo';").strip()
    if existing:
        marker = admin("SELECT owner FROM cpw_demo.demo_meta WHERE id=1;").strip()
        if marker != "cpw-local-continuous-demo-v1":
            raise RuntimeError("Existing cpw_demo has a different owner. Nothing was replaced.")
    else:
        admin("CREATE DATABASE cpw_demo CHARACTER SET utf8mb4; CREATE TABLE cpw_demo.demo_meta(id INT PRIMARY KEY,owner VARCHAR(80)); INSERT INTO cpw_demo.demo_meta VALUES(1,'cpw-local-continuous-demo-v1');")
    account = admin("SELECT 1 FROM mysql.user WHERE User='cpw_demo_user';").strip()
    if account and not PASSWORD.exists():
        raise RuntimeError("Existing demo account has no local credential. Refusing password reset.")
    if not account:
        password = PASSWORD.read_text().strip() if PASSWORD.exists() else secrets.token_hex(24)
        PASSWORD.write_text(password, encoding="utf-8")
        admin(f"CREATE USER 'cpw_demo_user'@'%' IDENTIFIED BY '{password}' REQUIRE SSL WITH MAX_USER_CONNECTIONS 8;")
    admin("GRANT SELECT,INSERT,UPDATE,DELETE,EXECUTE ON cpw_demo.* TO 'cpw_demo_user'@'%'; GRANT SELECT ON cpw_app.ads_grid_15min TO 'cpw_demo_user'@'%'; GRANT SELECT ON cpw_app.ads_grid_heatmap TO 'cpw_demo_user'@'%';")
    tables = ('rt_grid_15min', 'rt_window', 'rt_alert', 'rt_progress', 'rt_rule_config')
    sql = '\n'.join(f"CREATE TABLE IF NOT EXISTS cpw_demo.{t} LIKE cpw_app.{t};" for t in tables)
    sql += """
    INSERT IGNORE INTO cpw_demo.rt_rule_config SELECT * FROM cpw_app.rt_rule_config;
    INSERT IGNORE INTO cpw_demo.rt_progress(id) VALUES(1);
    CREATE TABLE IF NOT EXISTS cpw_demo.demo_state(id INT PRIMARY KEY,sequence_no BIGINT NOT NULL DEFAULT 0,logical_window BIGINT,source_window DATETIME,cycle BIGINT);
    INSERT IGNORE INTO cpw_demo.demo_state(id) VALUES(1);
    CREATE TABLE IF NOT EXISTS cpw_demo.demo_ingest(id INT PRIMARY KEY,logical_window BIGINT,source_slot INT,
      expected_records BIGINT DEFAULT 0,received_records BIGINT DEFAULT 0,started_at DATETIME(3),
      last_consumed_at DATETIME(3),completed_at DATETIME(3),phase VARCHAR(24) DEFAULT 'waiting',
      sample_interval INT DEFAULT 10,target_seconds DOUBLE DEFAULT 0);
    INSERT IGNORE INTO cpw_demo.demo_ingest(id) VALUES(1);
    CREATE OR REPLACE SQL SECURITY INVOKER VIEW cpw_demo.ads_grid_15min AS SELECT * FROM cpw_app.ads_grid_15min;
    CREATE OR REPLACE VIEW cpw_demo.rt_active_alert AS SELECT * FROM cpw_demo.rt_alert WHERE active=1;
    CREATE OR REPLACE VIEW cpw_demo.rt_status AS SELECT last_update,event_ts,source_mode,late_events,CASE WHEN last_update IS NULL THEN 'waiting' WHEN TIMESTAMPDIFF(MICROSECOND,last_update,CURRENT_TIMESTAMP(3))<=8000000 THEN 'running' ELSE 'stale' END AS freshness FROM cpw_demo.rt_progress WHERE id=1;
    CREATE OR REPLACE VIEW cpw_demo.rt_p1_eval AS SELECT CONCAT(r.rule_id,'|',DATE_FORMAT(w.window_start,'%Y%m%d%H%i'),'|CITY') AS alert_id,r.rule_id,w.window_start,w.window_end,IF(r.rule_id='R-MISSING',w.missing_ratio,w.charge_load) AS metric_value,r.threshold,w.source_mode FROM cpw_demo.rt_window w JOIN cpw_demo.rt_rule_config r ON r.priority='p1';
    """
    admin(sql)
    rules = (ROOT / "implementation/data-platform/flink/rules.sql").read_text(encoding="utf-8")
    rules = rules[:rules.index("CREATE OR REPLACE VIEW rt_active_alert")]
    admin("USE cpw_demo;\n" + rules)


def jobs():
    return get("http://127.0.0.1:18081/jobs/overview")["jobs"]


def demo_jobs():
    return [j for j in jobs() if j["name"] == "CPW-DEMO-15min" and j["state"] not in {"CANCELED", "FAILED", "FINISHED"}]


def cancel_demo_job(s):
    for j in demo_jobs():
        if s.get("job_id") != j["jid"]:
            raise RuntimeError("Unrecorded demo job found. Refusing to cancel it.")
        run("docker", "exec", "cpw-flink-jm", "/opt/flink/bin/flink", "cancel", j["jid"])
    for _ in range(30):
        if not demo_jobs():
            return
        time.sleep(1)
    raise RuntimeError("Demo cancellation is still pending.")


def build():
    prepare()
    libs = OUT / "lib"
    libs.mkdir(exist_ok=True)
    if not (libs / "flink-dist-1.20.2.jar").exists():
        run("docker", "cp", "cpw-flink-jm:/opt/flink/lib/.", str(libs))
    classes = OUT / "classes"
    classes.mkdir(exist_ok=True)
    run("javac", "-encoding", "UTF-8", "--release", "17", "-proc:none", "-cp", str(libs / "*"),
        "-d", str(classes), str(OUT / "CpwDemoJob.java"))
    run("jar", "--create", "--file", str(OUT / "cpw-demo.jar"), "--main-class", "CpwDemoJob", "-C", str(classes), ".")
    for container in ("cpw-flink-jm", "cpw-flink-tm"):
        run("docker", "cp", str(PASSWORD), container + ":/tmp/cpw-demo-password")
        run("docker", "exec", "-u", "0", container, "sh", "-ec", "chown flink:flink /tmp/cpw-demo-password; chmod 600 /tmp/cpw-demo-password")
    run("docker", "cp", str(OUT / "cpw-demo.jar"), "cpw-flink-jm:/tmp/cpw-demo.jar")


def start_producer(s):
    if alive(s.get("producer")):
        print("Demo producer already running", flush=True)
        return
    event = admin("SELECT COALESCE(MAX(event_ts),0) FROM cpw_demo.rt_progress;").strip()
    # Slot 69 starts at this epoch. Shift by complete five-slot cycles on restart.
    base = 1788771600000
    shift = max(0, ((int(event or 0) - base) // 4500000 + 1) * 4500000)
    s["producer"] = spawn("producer", [sys.executable, "-u", OUT / "demo_generator.py", "--data", ROOT / "01-数据",
        "--dt", "20260907", "--slots", "69-73", "--only", "all", "--pile-include-zero",
        "--interval", str(s["interval"]), "--rate", str(s["rate"]), "--logical-shift", str(shift),
        "--window-seconds", str(s.get("window_seconds",0)),
        "--topic-power", "cpw-demo-power", "--topic-vehicle", "cpw-demo-vehicle", "--topic-pile", "cpw-demo-pile"], ROOT)
    s["phase"] = "running"
    write_state(s)


def start(args):
    s = load_state()
    if demo_jobs():
        if alive(s.get("producer")):
            print("Already running at http://127.0.0.1:8198/realtime", flush=True)
            return
        raise RuntimeError("Demo job still active. Use resume or stop before starting again.")
    RUNTIME.mkdir(parents=True, exist_ok=True)
    print("Checking formal realtime baseline and isolated database...", flush=True)
    s.update(interval=args.interval, rate=args.rate, window_seconds=args.window_seconds,
             baseline=formal_digest(), phase="preparing")
    write_state(s)
    if getattr(args, "stream_only", False):
        if not PASSWORD.is_file() or admin("SELECT owner FROM cpw_demo.demo_meta WHERE id=1;").strip() != "cpw-local-continuous-demo-v1":
            raise RuntimeError("联动版仅使用已初始化的隔离演示库")
    else:
        provision()
    s["start_sequence"] = int(admin("SELECT sequence_no FROM cpw_demo.demo_state WHERE id=1;").strip())
    write_state(s)
    build()
    print("Creating or checking five isolated Kafka topics...", flush=True)
    names = ("power","vehicle","pile","alert","window-agg")
    existing_topics = set(run("docker","exec","cpw-kafka","/opt/kafka/bin/kafka-topics.sh",
                              "--bootstrap-server","kafka:9092","--list").splitlines())
    for name in names:
        if "cpw-demo-"+name in existing_topics:
            continue
        run("docker", "exec", "cpw-kafka", "/opt/kafka/bin/kafka-topics.sh", "--bootstrap-server", "kafka:9092",
            "--create", "--if-not-exists", "--topic", "cpw-demo-" + name, "--partitions", "1", "--replication-factor", "1",
            "--config", "retention.ms=3600000", "--config", "retention.bytes=134217728", "--config", "segment.bytes=33554432")
    run_id = "cpw-demo-" + str(time.time_ns())
    output = run("docker", "exec", "cpw-flink-jm", "/opt/flink/bin/flink", "run", "-d", "-c", "CpwDemoJob", "/tmp/cpw-demo.jar", run_id)
    match = re.search(r"JobID\s+([0-9a-f]{32})", output)
    if not match:
        raise RuntimeError("Cannot identify submitted demo job. Inspect Flink before retrying.")
    s.update(job_id=match[1], group_id=run_id)
    write_state(s)
    print("Waiting for isolated Flink job " + s["job_id"], flush=True)
    for _ in range(60):
        job = next((j for j in jobs() if j["jid"] == s["job_id"]), {})
        if job.get("state") == "RUNNING":
            break
        if job.get("state") in {"FAILED", "CANCELED"}:
            raise RuntimeError("Demo Flink job failed. Check Flink 18081.")
        time.sleep(1)
    else:
        raise RuntimeError("Demo Flink did not become RUNNING.")
    # Give Kafka split discovery time to initialize latest offsets before publishing.
    time.sleep(3)
    if getattr(args, "stream_only", False):
        start_producer(s)
        return
    if not alive(s.get("api")):
        assert_port_free(8322)
        s["api"] = spawn("api", [sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", "8322"], ROOT / "implementation/history-api")
        write_state(s)
    if not alive(s.get("web")):
        assert_port_free(8198)
        s["web"] = spawn("web", [shutil.which("node"), "node_modules/vite/bin/vite.js", "--host", "127.0.0.1", "--port", "8198", "--strictPort"], ROOT / "preparation/dashboard/web",
            CPW_API="http://127.0.0.1:8322", CPW_STREAM="http://127.0.0.1:8322", CPW_MODEL="http://127.0.0.1:8320", CPW_AGENT="http://127.0.0.1:8319")
        write_state(s)
    start_producer(s)
    print("Continuous isolated demo started: http://127.0.0.1:8198/realtime", flush=True)
    print("First window appears after ODS loading and aggregation. Use status to inspect progress.", flush=True)


def assert_port_free(port):
    with socket.socket() as sock:
        if sock.connect_ex(("127.0.0.1", port)) == 0:
            raise RuntimeError(f"Port {port} belongs to an unrecorded process. Refusing replacement.")


def stop(s, shutdown=False):
    stop_process(s.get("producer"))
    cancel_demo_job(s)
    s["phase"] = "stopped"
    s["after_stop"] = formal_digest()
    s["formal_unchanged"] = s.get("baseline", {}).get("sha256") == s["after_stop"]["sha256"]
    if shutdown:
        for name in ("web", "api"):
            stop_process(s.get(name))
    write_state(s)
    print(json.dumps({"phase":s["phase"], "formal_unchanged":s["formal_unchanged"], "ui_kept":not shutdown}, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "pause", "resume", "stop", "shutdown", "status", "reload-api"))
    parser.add_argument("--interval", type=int, default=10)
    parser.add_argument("--rate", type=float, default=30000)
    parser.add_argument("--fast", action="store_true", help="One equivalent sample and target five-second windows")
    parser.add_argument("--window-seconds", type=float, default=0)
    parser.add_argument("--stream-only", action="store_true")
    parser.add_argument("--owner-job")
    args = parser.parse_args()
    if args.fast:
        args.interval, args.window_seconds = 900, 5
    if args.interval <= 0 or 900 % args.interval or not 0 <= args.rate <= 100000:
        parser.error("Invalid interval or rate")
    if not 0 <= args.window_seconds <= 60 or (args.window_seconds and args.interval != 900):
        parser.error("Window pacing requires one equivalent sample per source window")
    RUNTIME.mkdir(parents=True, exist_ok=True)
    lock = (RUNTIME / "manager.lock").open("a+b")
    lock.seek(0)
    if not lock.read(1):
        lock.write(b"0")
        lock.flush()
    lock.seek(0)
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        raise SystemExit("Another demo management operation is active. Please wait for it to finish.")
    s = load_state()
    if args.owner_job and args.owner_job != s.get("job_id"):
        raise SystemExit("Job identity changed. No job was stopped.")
    if args.action == "start":
        if args.stream_only and (demo_jobs() or alive(s.get("producer"))):
            raise SystemExit("Another producer or demo job is running. No job was stopped.")
        try:
            start(args)
        except BaseException:
            # Cleanup only resources recorded during this launch. Formal jobs remain running.
            try:
                stop(load_state())
            except Exception:
                pass
            raise
    elif args.action in {"stop", "shutdown"}:
        stop(s, shutdown=args.action == "shutdown")
    elif args.action == "pause":
        stop_process(s.get("producer"))
        # Cancel the isolated consumer too. A partially sampled window must never
        # be emitted after a logical clock jump on resume.
        cancel_demo_job(s)
        s["phase"] = "paused"
        write_state(s)
        print("Demo producer and isolated consumer paused. The real 8-second stale detector applies.")
    elif args.action == "resume":
        if demo_jobs():
            stop_process(s.get("producer"))
            cancel_demo_job(s)
        args.interval, args.rate = s.get("interval", 10), s.get("rate", 30000)
        args.window_seconds = s.get("window_seconds",0)
        start(args)
    elif args.action == "reload-api":
        stop_process(s.get("api"))
        assert_port_free(8322)
        s["api"] = spawn("api", [sys.executable,"-m","uvicorn","app:app","--host","127.0.0.1","--port","8322"], ROOT / "implementation/history-api")
        write_state(s)
        print("Isolated API reloaded. Producer and Flink were not restarted.")
    else:
        print(json.dumps({"phase":s.get("phase","not_started"), "producer_alive":alive(s.get("producer")),
                          "jobs":demo_jobs(), "demo":admin("SELECT * FROM cpw_demo.demo_state; SELECT * FROM cpw_demo.rt_status;"),
                          "formal":formal_digest()}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
