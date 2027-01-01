"""Isolated worker and schema. Neither existing Flink job is managed here."""
import io
import json
import secrets
import subprocess
import tarfile
import time
from build import RUN,ROOT,LIB
import realtime_demo as base
from confluent_kafka.admin import AdminClient, NewTopic

PASSWORD=ROOT/"implementation/data-platform/secrets/speed90.txt"
NAME="cpw-speed90"
LABEL="cpw.speed90=isolated-v1"
TOPICS=[NAME+"-"+x for x in ("power","vehicle","pile","alert","window-agg")]


def provision():
    existing=base.admin("SELECT 1 FROM information_schema.schemata WHERE schema_name='cpw_speed90'").strip()
    account=base.admin("SELECT 1 FROM mysql.user WHERE user='cpw_speed90_user'").strip()
    if existing:
        if base.admin("SELECT owner FROM cpw_speed90.owner_check").strip()!="isolated-speed90":
            raise RuntimeError("独立数据库归属不明")
    elif account:
        raise RuntimeError("发现同名账户，未更改权限")
    else:
        base.admin("CREATE DATABASE cpw_speed90 CHARACTER SET utf8mb4; CREATE TABLE cpw_speed90.owner_check(owner varchar(40)); INSERT INTO cpw_speed90.owner_check VALUES('isolated-speed90')")
    if not account:
        PASSWORD.parent.mkdir(exist_ok=True)
        if not PASSWORD.exists():
            with PASSWORD.open("x",encoding="ascii") as f:
                f.write(secrets.token_hex(24))
        secret=PASSWORD.read_text(encoding="ascii").strip()
        if len(secret)!=48 or not all(x in "0123456789abcdef" for x in secret):
            raise RuntimeError("独立连接配置异常")
        try:
            base.admin("CREATE USER 'cpw_speed90_user'@'%' IDENTIFIED BY '"+secret+"' REQUIRE SSL WITH MAX_USER_CONNECTIONS 10;")
        except RuntimeError:
            raise RuntimeError("无法创建独立演示账号") from None
    if not PASSWORD.is_file():
        raise RuntimeError("缺少本地专用凭据，未重设")
    tables="rt_grid_15min rt_window rt_alert rt_progress rt_rule_config demo_state demo_ingest".split()
    sql="USE cpw_speed90;\n"
    sql+="\n".join(f"CREATE TABLE IF NOT EXISTS {n} LIKE cpw_demo.{n};" for n in tables)
    sql+="""
    INSERT IGNORE INTO rt_rule_config SELECT * FROM cpw_demo.rt_rule_config;
    INSERT IGNORE INTO rt_progress(id) VALUES(1);
    INSERT IGNORE INTO demo_state(id) VALUES(1);
    INSERT IGNORE INTO demo_ingest(id) VALUES(1);
    CREATE OR REPLACE SQL SECURITY INVOKER VIEW ads_grid_15min AS SELECT * FROM cpw_app.ads_grid_15min;
    CREATE OR REPLACE SQL SECURITY INVOKER VIEW rt_active_alert AS SELECT * FROM rt_alert WHERE active=1;
    CREATE OR REPLACE SQL SECURITY INVOKER VIEW rt_status AS SELECT last_update,event_ts,source_mode,late_events,
      CASE WHEN last_update IS NULL THEN 'waiting' WHEN TIMESTAMPDIFF(MICROSECOND,last_update,CURRENT_TIMESTAMP(3))<=8000000 THEN 'running' ELSE 'stale' END AS freshness FROM rt_progress WHERE id=1;
    GRANT SELECT ON cpw_speed90.* TO 'cpw_speed90_user'@'%';
    GRANT SELECT ON cpw_app.ads_grid_15min TO 'cpw_speed90_user'@'%';
    GRANT SELECT ON cpw_app.ads_grid_heatmap TO 'cpw_speed90_user'@'%';
    """
    for table in tables:
        if table!="rt_rule_config":
            sql+=f"GRANT INSERT,UPDATE,DELETE ON cpw_speed90.{table} TO 'cpw_speed90_user'@'%';\n"
    sql+="""
    CREATE OR REPLACE SQL SECURITY INVOKER VIEW rt_p1_eval AS SELECT
    CONCAT(r.rule_id,'|',DATE_FORMAT(w.window_start,'%Y%m%d%H%i'),'|CITY') AS alert_id,
    r.rule_id,w.window_start,w.window_end,IF(r.rule_id='R-MISSING',w.missing_ratio,w.charge_load) AS metric_value,
    r.threshold,w.source_mode FROM rt_window w JOIN rt_rule_config r ON r.priority='p1';
    GRANT UPDATE ON cpw_speed90.rt_rule_config TO 'cpw_speed90_user'@'%';
    """
    base.admin(sql)
    rules=(ROOT/"implementation/data-platform/flink/rules.sql").read_text(encoding="utf8")
    base.admin("USE cpw_speed90;\n"+rules.split("CREATE OR REPLACE VIEW rt_active_alert")[0]+
               "\nGRANT EXECUTE ON PROCEDURE cpw_speed90.cpw_set_p1 TO 'cpw_speed90_user'@'%';")
    admin=AdminClient({"bootstrap.servers":"127.0.0.1:19092"})
    inventory=admin.list_topics(timeout=10).topics
    for topic in TOPICS:
        if topic in inventory and len(inventory[topic].partitions)!=1:
            raise RuntimeError("Unexpected topic shape")
    missing=[NewTopic(t,1,1,config={"retention.ms":"180000","retention.bytes":"268435456","segment.bytes":"16777216","segment.ms":"60000"}) for t in TOPICS if t not in inventory]
    if missing:
        for f in admin.create_topics(missing).values():
            f.result(timeout=20)


def status():
    return base.get("http://127.0.0.1:18581/jobs/overview")["jobs"]


def worker_id():
    return base.run("docker","ps","-a","--no-trunc","--filter","name=^/"+NAME+"$","--filter","label="+LABEL,"--format","{{.ID}}").strip()


def stop_worker():
    cid=worker_id()
    if cid:
        base.run("docker","stop","--time","12",cid)


def jars():
    for name in ("cpw-mysql.jar","cpw-kafka.jar"):
        f=ROOT/"work/demo-build/lib"/name
        yield f if f.is_file() else LIB/name


def start_worker():
    if worker_id():
        raise RuntimeError("已有独立加速作业，未启动重复任务")
    image=base.run("docker","inspect","-f","{{.Image}}","cpw-flink-tm").strip()
    args=["docker","create","--rm","--name",NAME,"--label",LABEL,"--network","cpw-network",
          "--memory","2304m","--cpus","2.5","--user","9999:9999","--publish","127.0.0.1:18581:8081",
          "--entrypoint","java",image,"-Xms384m","-Xmx1280m","-XX:ActiveProcessorCount=3",
          "-Dlog4j.configurationFile=file:/opt/flink/conf/log4j-console.properties"]
    for pkg in ("java.lang","java.nio","java.util","java.io","java.util.concurrent","java.time","java.net","java.lang.reflect","sun.nio.ch"):
        args.append("--add-opens=java.base/"+pkg+"=ALL-UNNAMED")
    cid=base.run(*args,"-cp","/opt/flink/lib/*:/tmp/*","Speed90",NAME+"-"+str(time.time_ns())).strip()
    try:
        with subprocess.Popen(["docker","cp","-",cid+":/tmp"],stdin=subprocess.PIPE) as cp:
            with tarfile.open(fileobj=cp.stdin,mode="w|") as tar:
                for f in (RUN/"speed90.jar",*jars(),PASSWORD):
                    meta=tarfile.TarInfo("cpw-speed90-password" if f==PASSWORD else f.name)
                    meta.uid=meta.gid=9999
                    meta.size=f.stat().st_size
                    meta.mode=0o400
                    with f.open("rb") as file:
                        tar.addfile(meta,file)
            cp.stdin.close()
            if cp.wait():
                raise RuntimeError("Failed to stage dedicated worker")
        base.run("docker","start",cid)
        for _ in range(50):
            time.sleep(1)
            if not worker_id():
                break
            try:
                active=status()
            except OSError:
                continue
            if any(j["name"]=="CPW-SPEED90-15min" and j["state"]=="RUNNING" for j in active):
                time.sleep(4)
                print("Independent Flink RUNNING",flush=True)
                return
        raise RuntimeError("独立任务启动失败，请检查 worker.log")
    except BaseException:
        if worker_id()==cid:
            (RUN/"worker.log").write_text(base.run("docker","logs",cid,"--tail","120"),encoding="utf8")
            stop_worker()
        raise


if __name__=="__main__":
    provision()
    start_worker()
