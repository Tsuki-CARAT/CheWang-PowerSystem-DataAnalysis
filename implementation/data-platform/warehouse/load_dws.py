"""Hive on Tez, CPW DWS. Static dt partition overwrites, no writes to DIM/DWD/ODS."""
import csv, json, hashlib, sys, time, re
from datetime import datetime, timezone
from load_dwd import HERE,ROOT,NN,proc,execute,preamble,DAYS,P,TYPES,G,V

C=json.loads((ROOT/'preparation/model/feature_contract.json').read_text(encoding='utf8'))
CHANNELS=sum((C['groups'][s] for s in ('power','pile','vehicle')),[])
NAMES=G+P+['swap_orders']+[f'v{i:02}' for i in range(1,31)]
assert len(CHANNELS)==len(NAMES)==82 and len(set(CHANNELS))==82
assert [s.split('__',1)[1] for s in CHANNELS[:52]]==NAMES[:52]
TAGS=[s.split('__') for s in CHANNELS[52:]]
assert len({tag[1] for tag in TAGS})==6 and all(tag[2] in V for tag in TAGS)
VEHICLE_KEYS={'出租车':'taxi','网约车':'ride_hailing','私家车':'private_car',
              '重型卡车':'heavy_truck','轻重型卡车':'light_medium_truck','公交车':'bus'}
ALIASES=CHANNELS[:52]+[f'vehicle__{VEHICLE_KEYS[t]}__{metric}' for _,t,metric in TAGS]
assert len(set(ALIASES))==82 and all(re.fullmatch('[a-z0-9_]+',x) for x in ALIASES)
META="""grid_id STRING, data_date STRING, slot INT, p96 STRING, time_idx INT,
 xzq_name STRING, jd_name STRING, station_cnt BIGINT, pile_cnt BIGINT, normal_pile_cnt BIGINT,
 capacity_kw BIGINT, normal_capacity_kw BIGINT, missing_pile INT, missing_power INT, missing_vehicle INT,
 missing_15min INT, dirty INT, mismatch INT, fault_window INT, veh DOUBLE, chg_veh DOUBLE,
 avg_soc DOUBLE, pile_total DOUBLE, pile_occupied DOUBLE, pile_free DOUBLE, pile_power_kw DOUBLE,
 load_ratio DOUBLE, normal_capacity_ratio DOUBLE"""
RAW="""grid_id STRING,slot INT,source_charge_load DOUBLE,source_pv_gen DOUBLE,source_station_load DOUBLE,
 source_veh DOUBLE,source_chg_veh DOUBLE,source_avg_soc DOUBLE, power_dirty INT, vehicle_dirty INT"""
def cols(names):
    return ',\n '.join(n+' DOUBLE' for n in names)
def table(name,fields):
    return f"""CREATE EXTERNAL TABLE IF NOT EXISTS cpw_dws.{name} (
 {fields}
) PARTITIONED BY (dt STRING)
CLUSTERED BY (grid_id) INTO 16 BUCKETS
STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/dws/{name}'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
"""
def ddl():
    return ("CREATE DATABASE IF NOT EXISTS cpw_dws LOCATION 'hdfs://namenode:8020/cpw/dws';\n"
          +table('dws_source',RAW+',\n '+cols(NAMES[52:]))
          +table('dws_panel',META+',\n '+cols(NAMES)))

def views():
    features=',\n '.join(f'{name} AS `{channel}`' for name,channel in zip(NAMES,ALIASES))
    # The target belongs to the same split as the immediately preceding input.
    splits={d:s for s,dates in C['split'].items() for d in dates}
    assert set(splits)==set(DAYS)
    split_case=' '.join(f"WHEN '{d}' THEN '{splits[d]}'" for d in DAYS)
    starts=','.join(f"'{d}'" for i,d in enumerate(DAYS) if not i or splits[d]!=splits[DAYS[i-1]])
    return f"""CREATE OR REPLACE VIEW cpw_dws.dws_model_82 AS
SELECT dt,grid_id,data_date,slot,p96,time_idx,
 {features}
FROM cpw_dws.dws_panel;
CREATE OR REPLACE VIEW cpw_dws.dws_target_h1 AS
SELECT dt,grid_id,slot,time_idx,time_idx-1 AS input_time_idx,
 CASE WHEN dirty=0 AND missing_pile=0 AND missing_power=0 THEN charge_load END AS target_kw,
 CASE dt {split_case} END AS split_name
FROM cpw_dws.dws_panel WHERE slot>1 OR dt NOT IN ({starts});
"""

def build(day):
    if day not in DAYS: raise ValueError(day)
    dt=f"dt='{day}'"
    date=f'2026-09-{day[-2:]}'
    offset=(int(day[-2:])-1)*96
    slots=','.join(map(str,range(1,97)))
    pivot=',\n '.join(f"MAX(CASE WHEN v.vehicle_type='{tag[1]}' THEN v.{tag[2]} END) AS {n}"
                         for tag,n in zip(TAGS,NAMES[52:]))
    car=', '.join('v.'+n for n in NAMES[52:])
    sums=[ '+'.join('w.'+k+'_'+s for k in TYPES) for s in 'tof' ]
    measurements=',\n '.join(['a.'+n for n in G]+['w.'+n for n in P+['swap_orders']]+
                       ['CASE WHEN a.grid_id IS NOT NULL THEN r.'+n+' END' for n in NAMES[52:]])
    source=f"""INSERT OVERWRITE TABLE cpw_dws.dws_source PARTITION ({dt})
SELECT COALESCE(p.grid_id,v.grid_id), COALESCE(p.slot,v.slot),p.charge_load,p.pv_gen,p.station_load,
 v.veh,v.chg,v.soc,p.dirty,v.dirty,{car}
FROM (
 SELECT p.grid_id,p.slot,p.charge_load,p.pv_gen,p.station_load,p.dirty
 FROM cpw_dwd.dwd_power_15min p JOIN cpw_dim.dim_grid_capacity d ON p.grid_id=d.grid_id
 WHERE p.{dt} AND d.pile_cnt>0
) p FULL OUTER JOIN (
 SELECT v.grid_id,v.slot,SUM(v.num_vehicle) AS veh,SUM(v.num_vehicle_c) AS chg,
 SUM(v.avg_soc*v.num_vehicle)/NULLIF(SUM(CASE WHEN v.avg_soc IS NOT NULL THEN v.num_vehicle END),0) AS soc,
 MAX(v.dirty) AS dirty,{pivot}
 FROM cpw_dwd.dwd_vehicle_15min v JOIN cpw_dim.dim_grid_capacity d ON v.grid_id=d.grid_id
 WHERE v.{dt} AND d.pile_cnt>0 GROUP BY v.grid_id,v.slot
) v ON p.grid_id=v.grid_id AND p.slot=v.slot;
"""
    panel=f"""INSERT OVERWRITE TABLE cpw_dws.dws_panel PARTITION ({dt})
SELECT k.grid_id,'{date}',k.slot,
 concat(lpad(cast((k.slot-1) DIV 4 AS STRING),2,'0'),':',lpad(cast(((k.slot-1)%4)*15 AS STRING),2,'0')),
 {offset}+k.slot-1,k.xzq_name,k.jd_name,k.station_cnt,k.pile_cnt,k.normal_pile_cnt,k.capacity_kw,k.normal_capacity_kw,
 IF(a.grid_id IS NULL,1,0),IF(r.power_dirty IS NULL,1,0),IF(r.vehicle_dirty IS NULL,1,0),
 IF(a.grid_id IS NULL OR r.power_dirty IS NULL OR r.vehicle_dirty IS NULL,1,0),
 IF(a.dirty=1 OR w.dirty=1 OR r.power_dirty=1 OR r.vehicle_dirty=1,1,0),a.mismatch,
 IF('{day}'='20260907' AND k.slot BETWEEN 69 AND 80,1,0),
 a.veh,a.chg_veh,a.avg_soc,{','.join(sums)},a.pile_power_kw,
 a.charge_load/NULLIF(k.capacity_kw,0),a.charge_load/NULLIF(k.normal_capacity_kw,0),
 {measurements}
FROM (SELECT d.*,s.slot FROM cpw_dim.dim_grid_capacity d
 LATERAL VIEW explode(array({slots})) s AS slot WHERE d.pile_cnt>0) k
LEFT JOIN (SELECT * FROM cpw_dwd.tri_aligned WHERE {dt}) a ON a.grid_id=k.grid_id AND a.slot=k.slot
LEFT JOIN (SELECT * FROM cpw_dwd.dwd_pile_15min WHERE {dt}) w ON w.grid_id=k.grid_id AND w.slot=k.slot
LEFT JOIN (SELECT * FROM cpw_dws.dws_source WHERE {dt}) r ON r.grid_id=k.grid_id AND r.slot=k.slot;
"""
    return source,panel

def log(phase,**data):
    row=dict(phase=phase,when=datetime.now(timezone.utc).isoformat(),**data)
    print(phase,data,flush=True)
    with (HERE/'dws_runs.jsonl').open('a',encoding='utf8') as fp:print(json.dumps(row,ensure_ascii=False),file=fp)

def setup():
    proc(['docker','exec',NN,'hdfs','dfs','-mkdir','-p','/cpw/dws'])
    proc(['docker','exec',NN,'hdfs','dfs','-chown','hive:users','/cpw/dws'])
    for name,q in [('dws_ddl',ddl()),('dws_views',views())]:
        (HERE/(name+'.sql')).write_text(q,encoding='utf8')
        execute(q)
    (HERE/'dws_channels.json').write_text(json.dumps([dict(index=i,field=n,hive_alias=ALIASES[i],channel=c)
        for i,(n,c) in enumerate(zip(NAMES,CHANNELS))],ensure_ascii=False,indent=2),encoding='utf8')

def load(day):
    q=preamble()+''.join(build(day))
    (HERE/('dws_'+day+'.sql')).write_text(q,encoding='utf8')
    log('start',dt=day,sha256=hashlib.sha256(q.encode()).hexdigest())
    t=time.monotonic()
    try:execute(q)
    except Exception as exc:
        log('failed',dt=day,error=str(exc))
        raise
    log('written',dt=day,seconds=round(time.monotonic()-t,1))

if __name__=='__main__':
    setup()
    for day in sys.argv[1:]:load(day)
