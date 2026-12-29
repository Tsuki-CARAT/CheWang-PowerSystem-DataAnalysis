"""Load 21 original CPW CSVs into HDFS once and compare counts using Hive on Tez."""
import csv
import hashlib
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from datetime import datetime,timezone

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SRC = ROOT / '01-数据' / 'ods'
SPECS = dict(vehicle=('vehicle_15min.csv',8),pile=('charge_15min.csv',55),power=('power_15min.csv',9))
DAYS = [f'2026090{i}' for i in range(1,8)]
DB = 'cpw_ods'
BASE = '/cpw/ods'
NN = 'cpw-namenode'
HS = 'cpw-hiveserver2'


def proc(args, data=None, timeout=600):
    r = subprocess.run(args, input=data, capture_output=True, timeout=timeout)
    if r.returncode:
        raise RuntimeError((r.stdout[-650:]+r.stderr[-1800:]).decode('utf8','replace'))
    return r.stdout.decode('utf8','replace').strip()


def sql(query):
    return proc(['docker','exec',HS,'/opt/hive/bin/beeline','-u',
                 'jdbc:hive2://localhost:10000/default','-n','hive','--silent=true',
                 '--showHeader=false','--outputformat=tsv2','-e',query],timeout=1200)


def inspect_csv(args):
    side,day,p = args
    with p.open('rb') as f:
        head = f.readline()
        cols = next(csv.reader([head.decode('utf-8-sig').strip()]))
        if len(cols)!=SPECS[side][1] or len(set(cols))!=len(cols) or not all(
            re.fullmatch('[A-Za-z_][A-Za-z_0-9]*',c) and c.lower()!='dt' for c in cols):
            raise ValueError((p,cols))
        h = hashlib.sha256(head)
        lines = 0
        last = b''
        quotes = False
        while True:
            block = f.read(4*1024*1024)
            if not block:
                break
            lines += block.count(b'\n')
            last = block[-1:]
            h.update(block)
            quotes = quotes or b'"' in block
        lines += int(last not in (b'', b'\n'))
        if lines==0:
            raise ValueError(f'Empty partition: {p}')
    return dict(side=side,dt=day,source=p.relative_to(ROOT).as_posix(),columns=cols,
                rows=lines,size=p.stat().st_size,sha256=h.hexdigest(),quoted=quotes,
                hdfs=f'{BASE}/{side}/dt={day}/{p.name}')


def inventory():
    parts=[]
    for side,(name,_) in SPECS.items():
        for day in DAYS:
            hits=list((SRC/side/('dt='+day)).rglob(name))
            if len(hits)!=1:
                raise ValueError((side,day,hits))
            parts.append((side,day,hits[0]))
    with ThreadPoolExecutor(3) as pool:
        items=list(pool.map(inspect_csv,parts))
    for s in SPECS:
        group=[a for a in items if a['side']==s]
        if not all(a['columns']==group[0]['columns'] for a in group):
            raise ValueError('Schema drift: '+s)
        print(s,group[0]['columns'],sum(a['rows'] for a in group),flush=True)
    return items


def table(s):
    return DB+'.ods_'+s+'_15min'


def statements(items):
    ddl=[f"CREATE DATABASE IF NOT EXISTS {DB} LOCATION 'hdfs://namenode:8020{BASE}'"]
    checks=[]
    for side in SPECS:
        group=[a for a in items if a['side']==side]
        cols=',\n  '.join(f'`{c}` STRING' for c in group[0]['columns'])
        loc=f'hdfs://namenode:8020{BASE}/{side}'
        serde = ("ROW FORMAT SERDE 'org.apache.hadoop.hive.serde2.OpenCSVSerde'"
                 if any(a['quoted'] for a in group) else "ROW FORMAT DELIMITED FIELDS TERMINATED BY ','")
        ddl.append(f"""CREATE EXTERNAL TABLE IF NOT EXISTS {table(side)} (
  {cols}
) PARTITIONED BY (dt STRING)
{serde}
STORED AS TEXTFILE
LOCATION '{loc}'
TBLPROPERTIES ('skip.header.line.count'='1','external.table.purge'='false')""")
        ddl.append(f"ALTER TABLE {table(side)} ADD IF NOT EXISTS\n"+'\n'.join(
            f"  PARTITION (dt='{day}') LOCATION '{loc}/dt={day}'" for day in DAYS))
        checks.append(f"SELECT 'CPW_{side}',dt,COUNT(*),COUNT(`grid_id`) FROM {table(side)} GROUP BY dt")
    return ';\n\n'.join(ddl)+';', ';\n'.join(checks)+';'


def transfer(a):
    path=a['hdfs']
    source=ROOT/a['source']
    # Stage under a hidden name and publish by HDFS rename only on successful write.
    sh="""set -eu
dst="$1"
if hdfs dfs -test -e "$dst"; then
    echo reused
else
    tmp="$(dirname "$dst")/.$(basename "$dst").upload-$$"
    hdfs dfs -put - "$tmp"
    hdfs dfs -mv "$tmp" "$dst"
    echo uploaded
fi
"""
    with source.open('rb') as f:
        r=subprocess.run(['docker','exec','-i',NN,'bash','-c',sh,'cpw',path],
                         stdin=f,capture_output=True,timeout=600)
    if r.returncode:
        raise RuntimeError(path+' '+r.stderr[-900:].decode('utf8','replace'))
    out=proc(['docker','exec',NN,'bash','-o','pipefail','-c',
              'hdfs dfs -cat "$1" | sha256sum','cpw',path])
    if out.split()[0]!=a['sha256']:
        raise RuntimeError('Different HDFS content; original retained: '+path)
    print(r.stdout.decode().strip(),path,'SHA256 OK',flush=True)


def main():
    stamp=datetime.now(timezone.utc).isoformat()
    print(proc(['docker','compose','-f',str(HERE.parent/'docker-compose.yml'),'ps','--format','{{.Name}} {{.Health}}']))
    items=inventory()
    ddl,checks=statements(items)
    (HERE/'ods.sql').write_text(ddl+'\n\n'+checks+'\n',encoding='utf8')
    (HERE/'ods_manifest.json').write_text(json.dumps(items,indent=2,ensure_ascii=False),encoding='utf8')
    if '--plan' in sys.argv:
        return
    # Only create ODS subdirectories. Keep all source files and other layers untouched.
    parents=[a['hdfs'].rsplit('/',1)[0] for a in items]
    proc(['docker','exec',NN,'hdfs','dfs','-mkdir','-p',*parents])
    proc(['docker','exec',NN,'hdfs','dfs','-chown','hive:users',BASE,*[BASE+'/'+s for s in SPECS],*parents])
    if '--verify' not in sys.argv:
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(transfer,items))
    print('Registering external tables and partitions',flush=True)
    sql(ddl)
    print('Scanning Hive partitions',flush=True)
    out=sql('SET hive.compute.query.using.stats=false;\nSET hive.fetch.task.conversion=none;\n'+checks)
    counts={}
    for line in out.splitlines():
        m=re.fullmatch(r'CPW_(vehicle|pile|power)\s+(\d{8})\s+(\d+)\s+(\d+)',line.strip())
        if m:
            s,dt,n,g=m.groups()
            counts[(s,dt)]=int(n),int(g)
    if len(counts)!=21:
        raise RuntimeError(out[-1150:])
    report=[]
    for a in items:
        n,g=counts[a['side'],a['dt']]
        report.append(dict(side=a['side'],dt=a['dt'],source_rows=a['rows'],hive_rows=n,
                           difference=n-a['rows'],grid_id_not_null=g,bytes=a['size'],sha256=a['sha256'],
                           hdfs=a['hdfs'],source=a['source']))
    with (HERE/'ods_audit.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=report[0])
        w.writeheader()
        w.writerows(report)
    if any(r['difference'] for r in report):
        raise RuntimeError([r['difference'] for r in report])
    print(stamp,'Verified partitions',len(report),'total',sum(a['rows'] for a in items),'bytes',sum(a['size'] for a in items))
    for a in report:print(a['side'],a['dt'],a['source_rows'],a['hive_rows'])


if __name__=='__main__':
    main()
