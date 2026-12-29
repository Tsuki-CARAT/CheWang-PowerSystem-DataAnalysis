"""Replay DIM and historical ADS in a fresh Hive namespace. Inputs remain read-only."""
import hashlib, json, re, subprocess, uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ORDER = "grid_15min grid_heatmap street_daily district_supply street_series region_series quality kpi grid_gap pile_structure".split()


def run():
    tag = "qa1710_" + uuid.uuid4().hex[:12]
    directory = ROOT / tag

    path = "hdfs://namenode:8020/tmp/"+tag
    statements = ["SET hive.execution.engine=tez","SET hive.compute.query.using.stats=false",
        "SET hive.exec.reducers.bytes.per.reducer=100000000","SET hive.exec.reducers.max=8",
        "SET hive.vectorized.execution.enabled=false","SET hive.auto.convert.join=false",
        "SET hive.exec.dynamic.partition=true","SET hive.exec.dynamic.partition.mode=nonstrict",
        "SET hive.exec.max.dynamic.partitions.pernode=100","SET hive.exec.max.dynamic.partitions=200",
        f"CREATE DATABASE {tag} LOCATION '{path}'"]
    ins = ["dim_grid_capacity","dim_street"]+["ads_"+s for s in ORDER]
    hashes = {}
    def read(name):
        content=(ROOT/name).read_bytes()
        hashes[name]=hashlib.sha256(content).hexdigest()
        return content.decode("utf-8-sig").replace("\r\n","\n")
    dim = read("dim.sql")
    ddl = dim+"\n"+read("ads_ddl.sql")
    for table in ins:
        layer = table[:3]
        orig = f"cpw_{layer}.{table}"
        q = next(s.strip() for s in ddl.split(";") if s.strip().startswith("CREATE EXTERNAL TABLE IF NOT EXISTS "+orig+" ("))
        q = q.replace("IF NOT EXISTS "+orig,tag+"."+table).replace("hdfs://namenode:8020/cpw/"+layer+"/",path+"/")
        if q.count("LOCATION")!=1 or "LOCATION '"+path+"/"+table+"'" not in q or "/cpw/" in q:
            raise ValueError(table)
        statements.append(q)
    for table in ins:
        if table.startswith("dim_"):
            q=next(s.strip() for s in dim.split(";") if s.strip().startswith("INSERT OVERWRITE TABLE cpw_dim."+table+"\n"))
        else:
            q=read("ads_week_"+table[4:]+".sql").strip().rstrip(";")
        for name in ins:
            q=re.sub(r"cpw_"+name[:3]+r"\."+name+r"\b",tag+"."+name,q)
        if not q.startswith("INSERT OVERWRITE TABLE "+tag+"."+table) or ";" in q or q.count("INSERT")!=1:
            raise ValueError(table)
        statements.extend(["SELECT 'begin_"+table+"'",q,"SELECT 'end_"+table+"'"])
    script=";\n".join(statements)+";\n"
    directory.mkdir()
    (directory/"replay.sql").write_bytes(script.encode())
    def log(status):
        (directory/"hive.json").write_text(json.dumps(dict(tag=tag,path=path,targets=ins,sha256=hashes,
            time=datetime.now(timezone.utc).isoformat(),status=status),indent=2),encoding="utf8")
    log("running")
    print(tag,flush=True)
    tmp="/tmp/"+tag+".sql"
    subprocess.run(["docker","cp",str(directory/"replay.sql"),"cpw-hiveserver2:"+tmp],check=True)
    with (directory/"hive.log").open("wb") as out:
        p=subprocess.run(["docker","exec","cpw-hiveserver2","/opt/hive/bin/beeline","-u",
             "jdbc:hive2://localhost:10000/default","-n","hive","--showHeader=false","--outputformat=tsv2",
             "--force=false","-f",tmp],stdout=out,stderr=subprocess.STDOUT)
    ok=p.returncode==0 and "end_ads_pile_structure" in (directory/"hive.log").read_text(encoding="utf8",errors="replace")
    log("written" if ok else "failed")
    if not ok: raise RuntimeError("see "+tag+"/hive.log")
    print("written",tag)


if __name__=="__main__":
    run()
