"""Build CPW history ADS in Hive. Read-only inputs. No publishing or model writes."""
import ast, hashlib, json, re, sys, time
from datetime import datetime,timezone
from load_dwd import HERE, ROOT, DAYS, NN, proc, execute, preamble

path='hdfs://namenode:8020/cpw/ads'
def query(sql):
    return execute(preamble()+"""SET hive.exec.dynamic.partition=true;
SET hive.exec.dynamic.partition.mode=nonstrict;
SET hive.exec.max.dynamic.partitions.pernode=100;
SET hive.exec.max.dynamic.partitions=200;

"""+sql)

def log(event,**data):
    rec=dict(event=event,at=datetime.now(timezone.utc).isoformat(),**data)
    with (HERE/'ads_runs.jsonl').open('a',encoding='utf8') as f:
        print(json.dumps(rec,ensure_ascii=False),file=f)
    print(event,data,flush=True)

def schema(spec):
    types=dict(s='STRING',i='INT',b='BIGINT',d='DOUBLE')
    return ', '.join(n+' '+types[t] for t,names in spec for n in names.split())

geo=[('s','grid_id xzq_name jd_name'),('d','lon lat'),('b','station_cnt pile_cnt normal_pile_cnt capacity_kw normal_capacity_kw')]
daily=[('d','charge_load energy_kwh avg_load_kw load_ratio veh_avg chg_avg veh_pile_ratio')]
quality=[('b','missing_power missing_pile missing_vehicle missing_15min dirty')]
counts=[('b','grid_cnt piled_grid_cnt station_cnt pile_cnt normal_pile_cnt capacity_kw normal_capacity_kw')]
curve=[('s','xzq_name jd_name'),('i','slot'),('s','p96'),('d','charge_load_kw vehicle_count chg_veh'),('b','capacity_kw'),('d','load_ratio')]+quality+[('i','fault_window')]
tables={
 'ads_grid_15min':geo+[('i','slot'),('s','p96'),('d','charge_load pv_gen station_load veh chg_veh avg_soc pile_total pile_occupied pile_free pile_power_kw load_ratio charge_ratio aligned_kw aligned_veh'),('i','missing_power missing_pile missing_vehicle missing_15min dirty fault_window')],
 'ads_grid_heatmap':geo+daily+[('d','avg_free'),('b','vehicle_slots')]+quality,
 'ads_street_daily':[('s','xzq_name jd_name')]+counts+daily+[('i','city_rank district_rank')],
 'ads_district_supply':[('s','xzq_name')]+counts+daily+[('i','energy_rank')],
 'ads_street_series':curve,
 'ads_region_series':[('s','scope')]+curve,
 'ads_grid_gap':[('s','grid_id xzq_name jd_name'),('b','pile_cnt'),('d','veh_avg chg_avg load_ratio avg_free veh_p99 pile_p50 demand_score supply_score pressure_score gap_score'),('i','gap_rank idle_rank')],
 'ads_pile_structure':[('s','pile_group'),('b','pile_cnt capacity_kw'),('d','count_share capacity_share')],
 'ads_quality':[('i','slot'),('s','p96')]+quality+[('i','fault_window'),('d','missing_rate_all missing_rate_piled')],
 'ads_kpi':counts+[('d','energy_kwh avg_load_kw load_ratio peak_kw peak_load_ratio'),('i','peak_slot'),('d','capacity_diff_ratio'),('b','fault_slots fault_missing'),('d','fault_rate_all fault_rate_piled')]+quality
}
# Parse the project's column definitions without importing model dependencies or weights.
tree=ast.parse((ROOT/'preparation/model/export_ads.py').read_text(encoding='utf-8-sig'))
models=ast.literal_eval(next(n.value for n in tree.body if isinstance(n,ast.Assign) and getattr(n.targets[0],'id','')=='TABLES'))
assert set(models)=={'ads_forecast','ads_forecast_series','ads_forecast_metrics'}
def ddl():
    statements=[f"CREATE DATABASE IF NOT EXISTS cpw_ads LOCATION '{path}';"]
    specs={k:schema(v) for k,v in tables.items()}
    for name,(spec,key) in models.items():
        specs[name]=re.sub(r'VARCHAR\(\d+\)|TEXT','STRING',spec)
    for name,spec in specs.items():
        fields=',\n '.join('~'+f.strip().split()[0]+'~ '+f.strip().split()[1] for f in spec.split(',')).replace('~',chr(96))
        statements.append(f"""CREATE EXTERNAL TABLE IF NOT EXISTS cpw_ads.{name} (
 {fields}
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION '{path}/{name}'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');""")
    return '\n'.join(statements)+'\n'

def build(days):
    if not days or not set(days)<=set(DAYS):raise ValueError(days)
    scope="dt IN ("+','.join("'"+d+"'" for d in days)+')'
    def sub(table,alias):
        return f"(SELECT * FROM {table} WHERE {scope}) {alias}"
    def ads(n,a):
        return sub('cpw_ads.ads_'+n,a)
    vehicle=sub('cpw_dwd.dwd_vehicle_15min','v')
    heat=ads('grid_heatmap','g')
    hourly=ads('grid_15min','h')
    streets=ads('street_series','s')
    regions=ads('region_series','r')
    city=ads('district_supply','d')
    jobs={}
    def add(name,body):
        table='ads_'+name
        assert table in tables
        jobs[name]=f"INSERT OVERWRITE TABLE cpw_ads.{table} PARTITION (dt)\n"+body.strip()+';\n'

    add('grid_15min',f"""
SELECT p.grid_id,p.xzq_name,p.jd_name,cast(g.centroid_x AS double),cast(g.centroid_y AS double),
 p.station_cnt,p.pile_cnt,p.normal_pile_cnt,p.capacity_kw,p.normal_capacity_kw,p.slot,p.p96,
 s.source_charge_load,s.source_pv_gen,s.source_station_load,s.source_veh,s.source_chg_veh,s.source_avg_soc,
 p.pile_total,p.pile_occupied,p.pile_free,p.pile_power_kw,s.source_charge_load/nullif(p.capacity_kw,0),
 s.source_chg_veh/nullif(s.source_veh,0),p.charge_load,p.veh,p.missing_power,p.missing_pile,p.missing_vehicle,
 p.missing_15min,p.dirty,p.fault_window,p.dt
FROM {sub('cpw_dws.dws_panel','p')}
LEFT JOIN {sub('cpw_dws.dws_source','s')} ON p.dt=s.dt AND p.grid_id=s.grid_id AND p.slot=s.slot
JOIN cpw_dim.dim_grid g ON p.grid_id=g.grid_id""")

    add('grid_heatmap',f"""
SELECT g.grid_id,g.xzq_name,g.jd_name,cast(m.centroid_x AS double),cast(m.centroid_y AS double),
 g.station_cnt,g.pile_cnt,g.normal_pile_cnt,g.capacity_kw,g.normal_capacity_kw,
 if(g.pile_cnt=0,0,h.kw),if(g.pile_cnt=0,0,h.kw*0.25),if(g.pile_cnt=0,0,h.kw/96),
 h.kw/96/nullif(g.capacity_kw,0),v.veh/96,v.chg/96,v.veh/96/nullif(g.pile_cnt,0),
 h.avg_free,coalesce(v.n,0),h.mp,h.ml,h.mv,h.ma,h.dirty,g.dt
FROM (SELECT c.*,x.dt FROM cpw_dim.dim_grid_capacity c
 LATERAL VIEW explode(array({','.join(repr(d) for d in days)})) x AS dt) g
JOIN cpw_dim.dim_grid m ON g.grid_id=m.grid_id
LEFT JOIN (SELECT dt,grid_id,sum(charge_load) AS kw,avg(pile_free) AS avg_free,
 sum(missing_power) AS mp,sum(missing_pile) AS ml,sum(missing_vehicle) AS mv,
 sum(missing_15min) AS ma,sum(dirty) AS dirty FROM {hourly} GROUP BY dt,grid_id) h
 ON g.grid_id=h.grid_id AND g.dt=h.dt
LEFT JOIN (SELECT dt,grid_id,sum(num_vehicle) AS veh,sum(num_vehicle_c) AS chg,count(distinct slot) AS n
 FROM {vehicle} GROUP BY dt,grid_id) v ON g.grid_id=v.grid_id AND g.dt=v.dt""")

    common="""count(*),sum(if(pile_cnt>0,1,0)),sum(station_cnt),sum(pile_cnt),sum(normal_pile_cnt),sum(capacity_kw),
 sum(normal_capacity_kw),sum(charge_load),sum(energy_kwh),sum(avg_load_kw),sum(avg_load_kw)/nullif(sum(capacity_kw),0),
 sum(veh_avg),sum(chg_avg),sum(veh_avg)/nullif(sum(pile_cnt),0)"""
    add('street_daily',f"""SELECT xzq_name,jd_name,{common},
 row_number() over(partition by dt order by sum(energy_kwh) desc,xzq_name,jd_name),
 row_number() over(partition by dt,xzq_name order by sum(energy_kwh) desc,jd_name),dt
FROM {heat} GROUP BY dt,xzq_name,jd_name""")
    add('district_supply',f"""SELECT xzq_name,{common},
 row_number() over(partition by dt order by sum(energy_kwh) desc,xzq_name),dt
FROM {heat} GROUP BY dt,xzq_name""")
    add('street_series',f"""
SELECT a.xzq_name,a.jd_name,a.slot,a.p96,if(a.cap=0,0,b.kw),v.veh,v.chg,a.cap,b.kw/nullif(a.cap,0),
 coalesce(b.mp,0),coalesce(b.ml,0),coalesce(b.mv,0),coalesce(b.ma,0),coalesce(b.dirty,0),
 if(a.dt='20260907' and a.slot between 69 and 80,1,0),a.dt
FROM (SELECT m.xzq_name,m.jd_name,m.capacity_kw AS cap,z.dt,f.slot,
 printf('%02d:%02d',cast((f.slot-1) DIV 4 AS int),cast((f.slot-1)%4*15 AS int)) AS p96
 FROM cpw_dim.dim_street m LATERAL VIEW explode(array({','.join(repr(d) for d in days)})) z AS dt
 LATERAL VIEW explode(array({','.join(str(i) for i in range(1,97))})) f AS slot) a
LEFT JOIN (SELECT dt,xzq_name,jd_name,slot,sum(charge_load) AS kw,sum(missing_power) AS mp,
 sum(missing_pile) AS ml,sum(missing_vehicle) AS mv,sum(missing_15min) AS ma,sum(dirty) AS dirty
 FROM {hourly} GROUP BY dt,xzq_name,jd_name,slot) b ON a.dt=b.dt AND a.xzq_name=b.xzq_name AND a.jd_name=b.jd_name AND a.slot=b.slot
LEFT JOIN (SELECT v.dt,c.xzq_name,c.jd_name,v.slot,sum(v.num_vehicle) AS veh,sum(v.num_vehicle_c) AS chg
 FROM {vehicle} JOIN cpw_dim.dim_grid_capacity c ON v.grid_id=c.grid_id GROUP BY v.dt,c.xzq_name,c.jd_name,v.slot) v
 ON a.dt=v.dt AND a.xzq_name=v.xzq_name AND a.jd_name=v.jd_name AND a.slot=v.slot""")
    add('region_series',f"""SELECT if(xzq_name IS NULL,'city','district'),xzq_name,cast(NULL AS string),slot,max(p96),
 sum(charge_load_kw),sum(vehicle_count),sum(chg_veh),sum(capacity_kw),sum(charge_load_kw)/nullif(sum(capacity_kw),0),
 sum(missing_power),sum(missing_pile),sum(missing_vehicle),sum(missing_15min),sum(dirty),max(fault_window),dt
FROM {streets} GROUP BY dt,slot,xzq_name GROUPING SETS ((dt,slot,xzq_name),(dt,slot))""")
    add('quality',f"""SELECT r.slot,r.p96,r.missing_power,r.missing_pile,r.missing_vehicle,r.missing_15min,r.dirty,
 r.fault_window,r.missing_power/d.ng,r.missing_power/d.np,r.dt FROM {regions}
 JOIN (SELECT dt,sum(grid_cnt) AS ng,sum(piled_grid_cnt) AS np FROM {city} GROUP BY dt) d
 ON r.dt=d.dt WHERE r.scope='city'""")
    add('kpi',f"""
SELECT d.ng,d.np,d.ns,d.pc,d.npc,d.cap,d.ncap,r.kw*0.25,r.kw/96,r.kw/96/d.cap,r.peak_kw,r.peak_kw/d.cap,
 r.peak_slot,(d.cap-d.ncap)/d.cap,r.f,r.fm,r.fm/nullif(r.f*d.ng,0),r.fm/nullif(r.f*d.np,0),
 r.mp,r.ml,r.mv,r.ma,r.dirty,d.dt
FROM (SELECT dt,sum(grid_cnt) AS ng,sum(piled_grid_cnt) AS np,sum(station_cnt) AS ns,sum(pile_cnt) AS pc,
 sum(normal_pile_cnt) AS npc,sum(capacity_kw) AS cap,sum(normal_capacity_kw) AS ncap FROM {city} GROUP BY dt) d
JOIN (SELECT dt,sum(charge_load_kw) AS kw,max(charge_load_kw) AS peak_kw,min(if(rn=1,slot,NULL)) AS peak_slot,
 sum(fault_window) AS f,sum(fault_window*missing_power) AS fm,sum(missing_power) AS mp,sum(missing_pile) AS ml,
 sum(missing_vehicle) AS mv,sum(missing_15min) AS ma,sum(dirty) AS dirty
 FROM (SELECT *,row_number() over(partition by dt order by charge_load_kw desc,slot) AS rn FROM {regions}
 WHERE scope='city') x GROUP BY dt) r ON d.dt=r.dt""")
    add('grid_gap',f"""
SELECT grid_id,xzq_name,jd_name,pile_cnt,veh_avg,chg_avg,load_ratio,avg_free,v99,p50,demand,supply,pressure,score,
 if(score IS NOT NULL,row_number() over(partition by dt order by score desc nulls last,grid_id),NULL),
 if(idle=1,row_number() over(partition by dt,idle order by avg_free desc,load_ratio,grid_id),NULL),dt
FROM (SELECT x.*,0.45*demand+0.25*(100-supply)+0.30*pressure AS score,
 if(pile_cnt>0 AND load_ratio<0.01 AND avg_free>0,1,0) AS idle
 FROM (SELECT g.*,t.v99,t.p50,
 least(100.0,g.veh_avg/nullif(t.v99,0)*100) AS demand,
 least(100.0,g.pile_cnt/nullif(t.p50,0)*100) AS supply,
 if(g.pile_cnt=0,0,least(100.0,greatest(0.0,g.load_ratio*100))) AS pressure
 FROM {heat} JOIN (SELECT dt,percentile_approx(veh_avg,0.99,30000) AS v99,
 percentile(if(pile_cnt>0,pile_cnt,NULL),0.5) AS p50 FROM {heat} GROUP BY dt) t
 ON g.dt=t.dt) x) y""")
    add('pile_structure',f"""
SELECT a.grp,a.pc,a.cap,a.pc/sum(a.pc) over(partition by x.dt),a.cap/sum(a.cap) over(partition by x.dt),x.dt
FROM (SELECT grp,count(*) AS pc,sum(kw) AS cap FROM (
 SELECT CASE WHEN pile_type IN ('v2g_inf','dc_inf') THEN 'inf' WHEN pile_type='ac' THEN 'ac'
 WHEN substr(pile_type,1,3)='v2g' THEN 'v2g' ELSE 'dc' END AS grp,
 cast(rated_power_kw AS bigint) AS kw FROM cpw_dim.dim_pile_info) p GROUP BY grp) a
 LATERAL VIEW explode(array({','.join(repr(d) for d in days)})) x AS dt""")
    return jobs

def run(days,only=None):
    jobs=build(days)
    if only and not set(only)<=set(jobs):raise ValueError(only)
    proc(['docker','exec',NN,'hdfs','dfs','-mkdir','-p','/cpw/ads'])
    proc(['docker','exec',NN,'hdfs','dfs','-chown','hive:users','/cpw/ads'])
    sql=ddl()
    (HERE/'ads_ddl.sql').write_text(sql,encoding='utf8')
    query(sql)
    log('ddl',tables=len(tables)+len(models))
    for name,sql in jobs.items():
        if only and name not in only:continue
        label='week' if len(days)==7 else days[0]
        (HERE/f'ads_{label}_{name}.sql').write_text(sql,encoding='utf8')
        t=time.monotonic()
        log('start',name=name,scope=label,sha256=hashlib.sha256(sql.encode()).hexdigest())
        try:query(sql)
        except Exception as exc:
            log('failed',name=name,error=str(exc))
            raise
        log('written',name=name,scope=label,seconds=round(time.monotonic()-t,1))

if __name__=='__main__':
    run(DAYS if sys.argv[1]=='week' else [sys.argv[1]],sys.argv[2:])
