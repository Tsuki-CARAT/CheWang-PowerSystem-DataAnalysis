"""CPW DWD. Run from the project root. Only the selected DWD partition is replaced."""
from pathlib import Path
from datetime import datetime, timezone
import json, csv, hashlib, argparse, subprocess, re, sys, time
from load_ods import HERE, ROOT, NN, HS, DAYS, proc

TYPES = 'v2g_30 v2g_60 v2g_120 v2g_inf ac dc_30 dc_60 dc_120 dc_250 dc_480 dc_1k dc_inf'.split()
V = 'num_vehicle num_vehicle_d num_vehicle_p num_vehicle_c avg_soc'.split()
P = [k+'_'+suffix for k in TYPES for suffix in 'tofp']
G = 'charge_load pv_gen station_load'.split()
def numeric(cols):
    return ', '.join(k+' DOUBLE' for k in cols)
def casts(cols):
    return ', '.join('CAST('+k+' AS DOUBLE) AS '+k for k in cols)
def tag(expr):
    return 'CASE WHEN '+expr+' THEN 1 ELSE 0 END'
def full(name):
    return 'cpw_dwd.'+name

VEH='dwd_vehicle_15min'
POW='dwd_power_15min'
WIDE='dwd_pile_15min'
LONG='dwd_pile_long'
TRI='tri_aligned'
QA='dwd_quality_audit'
TMP='vehicle_keyed'
COMMON='grid_id STRING, data_date STRING, p96 STRING, slot INT, time_idx INT'
CARS=COMMON+', start_time_15min STRING, vehicle_type STRING, '+numeric(V)+', duplicate_count BIGINT, dirty INT'
SCHEMA={
 TMP:CARS+', invalid_grid INT',
 VEH:CARS,
 POW:COMMON+', horizon INT, '+numeric(G)+', duplicate_count BIGINT, dirty INT',
 WIDE:COMMON+', horizon INT, '+numeric(P)+', swap_orders DOUBLE, duplicate_count BIGINT, dirty INT',
 LONG:COMMON+', pile_type STRING, pile_total DOUBLE, pile_occupied DOUBLE, pile_free DOUBLE, pile_power DOUBLE, rated_kw DOUBLE, negative_power INT, over_rating INT, imbalance INT, dirty INT',
 TRI:COMMON+', charge_load DOUBLE, pv_gen DOUBLE, station_load DOUBLE, veh DOUBLE, chg_veh DOUBLE, avg_soc DOUBLE, pile_power_kw DOUBLE, delta_kw DOUBLE, missing_power INT, missing_vehicle INT, missing_15min INT, mismatch INT, negative_pile INT, over_rating INT, imbalance INT, dirty INT',
 QA:'grid_id STRING, slot INT, source_side STRING, item STRING, reason STRING, affected_rows BIGINT, raw_value STRING'}
def ddl():
    parts=["CREATE DATABASE IF NOT EXISTS cpw_dwd LOCATION 'hdfs://namenode:8020/cpw/dwd'"]
    for t,fields in SCHEMA.items():
        parts.append(f"""CREATE EXTERNAL TABLE IF NOT EXISTS cpw_dwd.{t} (
  {fields}
) PARTITIONED BY (dt STRING)
STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/dwd/{t}'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false')""")
    return ';\n'.join(parts)+';\n'

def generate(day):
    assert day in DAYS
    date=f'2026-09-{day[-2:]}'
    off=(int(day[-2:])-1)*96
    pred=f"dt='{day}'"
    def src(t):
        return f"(SELECT * FROM cpw_dwd.{t} WHERE {pred})"
    def insert(t,q):
        return f"INSERT OVERWRITE TABLE cpw_dwd.{t} PARTITION ({pred})\n{q};\n"
    vehicle_bad=' OR '.join(k+' < 0 OR '+k+' IS NULL' for k in V[:4])
    vehicle_bad+=' OR avg_soc<0 OR avg_soc>100 OR num_vehicle_d+num_vehicle_p+num_vehicle_c>num_vehicle+0.001'
    vehicle_bad+=f" OR substr(start_time_15min,1,10)<>'{date}' OR slot NOT BETWEEN 1 AND 96 OR substr(start_time_15min,15,2) NOT IN ('00','15','30','45')"
    keys='start_time_15min,grid_id,vehicle_type'
    q=insert(TMP,f"""SELECT v.grid_id,'{date}',substr(start_time_15min,12,5),slot,{off}+slot-1,
  start_time_15min,vehicle_type,{','.join(V)},copies-1,
  {tag(vehicle_bad)}, {tag('g.grid_id IS NULL')}
FROM (
 SELECT {keys}, {casts(V)},
  CAST(substr(start_time_15min,12,2) AS INT)*4+CAST(substr(start_time_15min,15,2) AS INT) DIV 15+1 AS slot,
  count(*) OVER (PARTITION BY {keys}) AS copies,
  row_number() OVER (PARTITION BY {keys} ORDER BY {','.join(V)}) AS rn
 FROM cpw_ods.ods_vehicle_15min WHERE {pred}
) v LEFT JOIN cpw_dim.dim_grid g ON v.grid_id=g.grid_id
WHERE v.rn=1""")
    q+=insert(VEH,f"""SELECT grid_id,data_date,p96,slot,time_idx,start_time_15min,vehicle_type,
 {','.join(V)},duplicate_count,dirty FROM {src(TMP)} v WHERE invalid_grid=0""")
    for t,side,dt,cols,bad in [(POW,'power','data_date',G,'charge_load<0 OR charge_load IS NULL'),
                                (WIDE,'pile','d',P+['swap_orders'],' OR '.join(k+'_p<0 OR '+k+'_p IS NULL OR '+k+'_t<>'+k+'_o+'+k+'_f' for k in TYPES))]:
        bad+=f" OR data_date<>'{date}' OR slot NOT BETWEEN 1 AND 96 OR time_idx<>{off}+slot-1 OR p96<>concat(lpad(cast((slot-1) DIV 4 AS STRING),2,'0'),':',lpad(cast(((slot-1)%4)*15 AS STRING),2,'0'))"
        q+=insert(t,f"""SELECT grid_id,data_date,p96,slot,time_idx,horizon,{','.join(cols)},copies-1,{tag(bad)}
FROM (SELECT grid_id,{dt} AS data_date,p96,CAST(slot AS INT) AS slot,CAST(time_idx AS INT) AS time_idx,
 CAST(horizon AS INT) AS horizon,{casts(cols)},
 count(*) OVER (PARTITION BY grid_id,slot) AS copies,
 row_number() OVER (PARTITION BY grid_id,slot ORDER BY time_idx,p96,{','.join(cols)}) AS rn
 FROM cpw_ods.ods_{side}_15min WHERE {pred}) x WHERE rn=1""")
    tuples=',\n '.join("'"+k+"',"+','.join(k+'_'+c for c in 'tofp') for k in TYPES)
    rating="SELECT pile_type,MAX(CAST(rated_power_kw AS DOUBLE)) AS rated_kw FROM cpw_dim.dim_pile_info GROUP BY pile_type"
    neg='a.kw<0'
    over='a.kw>a.occupied*r.rated_kw+0.5'
    im='a.total<>a.occupied+a.free_cnt'
    q+=insert(LONG,f"""SELECT a.grid_id,a.data_date,a.p96,a.slot,a.time_idx,a.pile_type,a.total,a.occupied,a.free_cnt,a.kw,r.rated_kw,
 {tag(neg)}, {tag(over)}, {tag(im)}, {tag(neg+' OR '+over+' OR '+im+' OR a.kw IS NULL OR a.total IS NULL OR a.occupied IS NULL OR a.free_cnt IS NULL OR r.rated_kw IS NULL')}
FROM (SELECT grid_id,data_date,p96,slot,time_idx,b.* FROM {src(WIDE)} w
 LATERAL VIEW stack(12,{tuples}) b AS pile_type,total,occupied,free_cnt,kw) a
LEFT JOIN ({rating}) r ON a.pile_type=r.pile_type""")
    q+=insert(TRI,f"""SELECT a.grid_id,a.data_date,a.p96,a.slot,a.time_idx,
 p.charge_load,p.pv_gen,p.station_load,v.veh,v.chg_veh,v.avg_soc,a.pile_power_kw,
 ABS(p.charge_load-a.pile_power_kw),
 {tag('p.grid_id IS NULL')}, {tag('v.grid_id IS NULL')}, {tag('p.grid_id IS NULL OR v.grid_id IS NULL')},
 {tag('ABS(p.charge_load-a.pile_power_kw)>0.5')},
 a.negative_pile,a.over_rating,a.imbalance,
 {tag('a.dirty=1 OR p.dirty=1 OR v.dirty=1 OR ABS(p.charge_load-a.pile_power_kw)>0.5')}
FROM (SELECT grid_id,data_date,p96,slot,time_idx,
 CASE WHEN count(pile_power)=12 THEN sum(pile_power) END AS pile_power_kw,
 max(negative_power) AS negative_pile,max(over_rating) AS over_rating,max(imbalance) AS imbalance,max(dirty) AS dirty
 FROM {src(LONG)} l GROUP BY grid_id,data_date,p96,slot,time_idx) a
LEFT JOIN {src(POW)} p ON a.grid_id=p.grid_id AND a.slot=p.slot
LEFT JOIN (SELECT grid_id,slot,sum(num_vehicle) AS veh,sum(num_vehicle_c) AS chg_veh,
 sum(num_vehicle*avg_soc)/nullif(sum(CASE WHEN avg_soc IS NOT NULL THEN num_vehicle END),0) AS avg_soc,
 max(dirty) AS dirty FROM {src(VEH)} u GROUP BY grid_id,slot) v
 ON a.grid_id=v.grid_id AND a.slot=v.slot""")
    parts=[]
    def event(t,side,item,reason,raw,cond,n='1'):
        parts.append(f"SELECT grid_id,slot,'{side}' AS source_side,{item} AS item,'{reason}' AS reason,CAST({n} AS BIGINT) AS affected_rows,CAST({raw} AS STRING) AS raw_value FROM {src(t)} a WHERE {cond}")
    for t,side,item in [(TMP,'vehicle','vehicle_type'),(POW,'power',"'charge_load'"),(WIDE,'pile',"'slot'")]:
        event(t,side,item,'duplicate','duplicate_count','duplicate_count>0','duplicate_count')
    event(TMP,'vehicle','vehicle_type','bad_id','grid_id','invalid_grid=1')
    event(TMP,'vehicle','vehicle_type','invalid_vehicle','num_vehicle','dirty=1')
    event(POW,'power',"'charge_load'",'negative_load','charge_load','charge_load<0')
    event(LONG,'pile','pile_type','negative_power','pile_power','negative_power=1')
    event(LONG,'pile','pile_type','suspect_amplification','pile_power','over_rating=1')
    event(LONG,'pile','pile_type','imbalance','pile_total','imbalance=1')
    for col in ('missing_power','missing_vehicle','mismatch'):
        event(TRI,'aligned',"'grid_slot'",col,'delta_kw',col+'=1')
    # Keep each statement under the Tez counters limit. First statement resets this
    # day's audit partition; rerun the whole block if a later append fails.
    for i in range(0,len(parts),3):
        sql_part=insert(QA,'\nUNION ALL\n'.join(parts[i:i+3]))
        q+=sql_part if not i else sql_part.replace('INSERT OVERWRITE TABLE','INSERT INTO TABLE',1)
    return q

def execute(q):
    result=subprocess.run(['docker','exec','-i',HS,'bash','-c',
        'set -eu; f=$(mktemp /tmp/cpw_dwd_XXXXXX); trap \'rm -f "$f"\' EXIT; cat > "$f"; /opt/hive/bin/beeline -u jdbc:hive2://localhost:10000/default -n hive --silent=true --showHeader=false --outputformat=tsv2 -f "$f"'],
        input=q.encode(),capture_output=True,timeout=5400)
    if result.returncode:
        err=result.stderr.decode('utf8','replace')
        print(err[-2100:],flush=True)
        raise RuntimeError('Beeline error '+str(result.returncode))
    return result.stdout.decode('utf8','replace')

def preamble():
    return """SET hive.execution.engine=tez;
SET hive.compute.query.using.stats=false;
SET hive.exec.reducers.bytes.per.reducer=100000000;
SET hive.exec.reducers.max=8;
SET hive.vectorized.execution.enabled=false;
SET hive.auto.convert.join=false;
"""

def setup():
    proc(['docker','exec',NN,'hdfs','dfs','-mkdir','-p','/cpw/dwd'])
    proc(['docker','exec',NN,'hdfs','dfs','-chown','hive:users','/cpw/dwd'])
    (HERE/'dwd_ddl.sql').write_text(ddl(),encoding='utf8')
    execute(ddl())

def load(day):
    query=preamble()+generate(day)
    (HERE/f'dwd_{day}.sql').write_text(query,encoding='utf8')
    start=time.monotonic()
    print('Start',day,flush=True)
    execute(query)
    print('Loaded',day,round(time.monotonic()-start,1),flush=True)

if __name__=='__main__':
    setup()
    for day in sys.argv[1:]:
        load(day)
