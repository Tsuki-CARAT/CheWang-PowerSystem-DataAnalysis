"""Read-only coarse samples; counters combine all users of the shared services."""
from lab import LAB, engine
from datetime import datetime
import json
import sys
import subprocess
import re
import time

STATUS = ("Innodb_data_fsyncs","Innodb_log_waits","Innodb_buffer_pool_wait_free",
          "Innodb_row_lock_waits","Innodb_row_lock_time","Innodb_data_written",
          "Threads_running","Innodb_os_log_written")

def sample():
    engine()
    import producer
    item={"time":datetime.now().astimezone().isoformat(timespec="seconds")}
    with producer.connect() as db,db.cursor() as cur:
        cur.execute("SELECT DATABASE()")
        if cur.fetchone()[0]!="cpw_s5lab":
            raise ValueError("lab only")
        cur.execute("SHOW GLOBAL STATUS WHERE Variable_name IN ("+",".join(["%s"]*len(STATUS))+")",STATUS)
        item["mysql"]={k:int(v) for k,v in cur.fetchall() if k in STATUS}
    raw=subprocess.check_output(["docker","stats","--no-stream","--format",
        "{{.Name}} {{.CPUPerc}} {{.BlockIO}}","cpw-kafka","cpw-mysql","cpw-speed90","cpw-s5lab"],
        encoding="utf8",timeout=20)
    item["docker"]={r[0]:dict(cpu_pct=float(r[1].strip("%")),read=r[2],write=r[4])
                      for r in (line.split() for line in raw.splitlines())}
    return item

if __name__=="__main__":
    name=sys.argv[1]
    if not re.fullmatch(r"[a-z0-9_-]+",name):
        raise ValueError(name)
    directory=LAB/name
    with (directory/"resources.jsonl").open("x",encoding="utf8") as out:
        for n in range(31):
            if (directory/"timers.txt").exists() or not (LAB/"active.json").exists():
                break
            try:
                row=sample()
            except Exception as ex:
                row={"error":type(ex).__name__}
            print(json.dumps(row),file=out,flush=True)
            if n==0:
                print(row,flush=True)
            for _ in range(12):
                if (directory/"timers.txt").exists() or not (LAB/"active.json").exists():
                    break
                time.sleep(5)
