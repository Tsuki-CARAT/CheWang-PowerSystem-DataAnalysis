"""DIM import. ODS and original DIM sources are read-only. Run with Python + pandas."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import csv
import hashlib
import json
import re
import sys
import pandas as pd
from load_ods import HERE, ROOT, NN, proc, sql, transfer

BASE = '/cpw/dim'
SPECS = {
    'dim_grid': ('sh_grid_500m', ['grid_id'], 28110),
    'dim_pile_info': ('pile_info', ['pile_id'], 56708),
    'dim_station_info': ('station_info', ['station_id'], 11401),
    'dim_grid_pile_profile': ('grid_pile_profile', ['grid_id','pile_type'], 24416)
}
METRICS = ['station_cnt','pile_cnt','normal_pile_cnt','capacity_kw','normal_capacity_kw']
ZONE = ['xzq_name','jd_name']
CAPACITY = ['grid_id']+ZONE+METRICS
STREET = ZONE+['grid_cnt','piled_grid_cnt']+METRICS


def inventory():
    frames,items = {},[]
    for name,(stem,keys,n) in SPECS.items():
        path = ROOT/'01-数据'/'dim'/(stem+'.csv')
        content = path.read_bytes()
        frame = pd.read_csv(path,dtype=str,keep_default_na=False,encoding='utf-8-sig')
        if b'"' in content or any(not re.fullmatch('[a-zA-Z_][a-zA-Z_0-9]*',k) for k in frame):
            raise ValueError('Unexpected CSV schema or quoting in '+stem)
        if len(frame)!=n or frame.duplicated(keys).any() or frame[keys].eq('').any().any():
            raise ValueError('Invalid primary key or record count for '+stem)
        frames[name]=frame
        items.append(dict(table=name,source=path.relative_to(ROOT).as_posix(),key=keys,
                          rows=n,columns=list(frame),sha256=hashlib.sha256(content).hexdigest(),
                          size=len(content),hdfs=f'{BASE}/{name}/{path.name}'))
    return frames,items


def reference(frames):
    g,p,s,u=[frames[k].copy() for k in SPECS]
    p['kw']=pd.to_numeric(p.rated_power_kw,errors='raise')
    p['normal']=p.status.eq('正常').astype(int)
    p['normal_kw']=p.kw*p.normal
    def mismatch(a,b):
        return int(a.astype(str).ne(b.astype(str)).sum())
    sta=s.set_index('station_id')
    grid=g.set_index('grid_id')
    counts=p.groupby(['grid_id','pile_type']).size()
    profile=u.set_index(['grid_id','pile_type']).pile_cnt.astype(int)
    by_station=sta[['grid_id','total_power_kw']].copy()
    by_station['total_power_kw']=by_station.total_power_kw.astype(int)
    by_station['pile_sum_kw']=p.groupby('station_id').kw.sum()
    by_station['delta_kw']=by_station.total_power_kw-by_station.pile_sum_kw
    by_station[by_station.delta_kw.ne(0)].to_csv(HERE/'dim_station_differences.csv',encoding='utf-8-sig')
    by_type=pd.concat([profile.rename('profile_count'),counts.rename('pile_count')],axis=1).fillna(0).astype(int)
    by_type['delta_count']=by_type.profile_count-by_type.pile_count
    different=by_type[by_type.delta_count.ne(0)]
    different.to_csv(HERE/'dim_profile_differences.csv',encoding='utf-8-sig')
    checks={
        'orphan_station_grid':int((~s.grid_id.isin(g.grid_id)).sum()),
        'orphan_pile_grid':int((~p.grid_id.isin(g.grid_id)).sum()),
        'orphan_profile_grid':int((~u.grid_id.isin(g.grid_id)).sum()),
        'orphan_pile_station':int((~p.station_id.isin(s.station_id)).sum()),
        'pile_station_grid_diff':mismatch(p.grid_id,p.station_id.map(sta.grid_id)),
        'station_district_diff':mismatch(s.xzq_name,s.grid_id.map(grid.xzq_name)),
        'station_pile_count_diff':int(sta.pile_cnt.astype(int).ne(p.groupby('station_id').size().reindex(sta.index)).sum()),
        'station_capacity_diff':int(sta.total_power_kw.astype(float).ne(p.groupby('station_id').kw.sum().reindex(sta.index)).sum()),
        'profile_key_diff':len(counts.index.symmetric_difference(profile.index)),
        'profile_count_diff':int(counts.ne(profile.reindex(counts.index)).sum()),
        'grid_pile_count_diff':int(profile.groupby(level=0).sum().ne(p.groupby('grid_id').size()).sum()),
        'invalid_capacity':int((p.kw<=0).sum()),
        'unknown_status':int((~p.status.isin(['正常','检修','故障','离线'])).sum())}
    cap=p.groupby('grid_id').agg(station_cnt=('station_id','nunique'),pile_cnt=('pile_id','size'),
          normal_pile_cnt=('normal','sum'),capacity_kw=('kw','sum'),normal_capacity_kw=('normal_kw','sum'))
    cap=g[['grid_id']+ZONE].join(cap,on='grid_id')
    cap[METRICS]=cap[METRICS].fillna(0).astype('int64')
    st=cap.assign(grid_cnt=1,piled_grid_cnt=cap.pile_cnt.gt(0).astype(int)).groupby(ZONE,as_index=False)[STREET[2:]].sum()
    totals={k:int(st[k].sum()) for k in STREET[2:]}
    totals.update(streets=len(st),districts=g.xzq_name.nunique(),street_names=g.jd_name.nunique(),pile_types=p.pile_type.nunique())
    print('reference',totals,'key checks',checks,flush=True)
    return cap,st,checks,totals


def make_sql(items):
    ddl=["CREATE DATABASE IF NOT EXISTS cpw_dim LOCATION 'hdfs://namenode:8020/cpw/dim'"]
    for a in items:
        columns=',\n  '.join('`'+c+'` STRING' for c in a['columns'])
        t=a['table']
        ddl.append(f"""CREATE EXTERNAL TABLE IF NOT EXISTS cpw_dim.{t} (
  {columns}
)
ROW FORMAT DELIMITED FIELDS TERMINATED BY ','
STORED AS TEXTFILE LOCATION 'hdfs://namenode:8020/cpw/dim/{t}'
TBLPROPERTIES ('skip.header.line.count'='1', 'external.table.purge'='false')""")
    for name,columns in [('dim_grid_capacity',CAPACITY),('dim_street',STREET)]:
        cols=', '.join(c+(' STRING' if c in ZONE+['grid_id'] else ' BIGINT') for c in columns)
        ddl.append(f"""CREATE EXTERNAL TABLE IF NOT EXISTS cpw_dim.{name} ({cols})
STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/dim/{name}'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false')""")
    ddl += ["""INSERT OVERWRITE TABLE cpw_dim.dim_grid_capacity
SELECT g.grid_id, g.xzq_name, g.jd_name, COALESCE(s.station_cnt,0),
       COALESCE(p.pile_cnt,0), COALESCE(p.normal_pile_cnt,0),
       COALESCE(p.capacity_kw,0), COALESCE(p.normal_capacity_kw,0)
FROM cpw_dim.dim_grid g
LEFT JOIN (SELECT grid_id, COUNT(*) AS station_cnt
           FROM cpw_dim.dim_station_info GROUP BY grid_id) s ON g.grid_id=s.grid_id
LEFT JOIN (SELECT grid_id, COUNT(*) AS pile_cnt,
             SUM(CASE WHEN status='正常' THEN 1 ELSE 0 END) AS normal_pile_cnt,
             SUM(CAST(rated_power_kw AS BIGINT)) AS capacity_kw,
             SUM(CASE WHEN status='正常' THEN CAST(rated_power_kw AS BIGINT) ELSE 0 END) AS normal_capacity_kw
           FROM cpw_dim.dim_pile_info GROUP BY grid_id) p ON g.grid_id=p.grid_id""",
    """INSERT OVERWRITE TABLE cpw_dim.dim_street
SELECT xzq_name, jd_name, COUNT(*), SUM(CASE WHEN pile_cnt>0 THEN 1 ELSE 0 END),
       SUM(station_cnt), SUM(pile_cnt), SUM(normal_pile_cnt), SUM(capacity_kw), SUM(normal_capacity_kw)
FROM cpw_dim.dim_grid_capacity GROUP BY xzq_name,jd_name"""]
    return ';\n\n'.join(ddl)+';'


def compare(frames,cap,st):
    # Full, key-sorted comparison of every column instead of relying on aggregate totals.
    audit=[]
    for name,df in {**frames,'dim_grid_capacity':cap,'dim_street':st}.items():
        keys=SPECS[name][1] if name in SPECS else (ZONE if name=='dim_street' else ['grid_id'])
        prefix='DIM_'+name+'\t'
        out=sql("SET hive.fetch.task.conversion=more; SELECT 'DIM_"+name+"', t.* FROM cpw_dim."+name+" t;")
        records=[line[len(prefix):].split('\t') for line in out.splitlines() if line.startswith(prefix)]
        got=pd.DataFrame(records,columns=df.columns)
        a=df.astype(str).sort_values(keys).reset_index(drop=True)
        b=got.astype(str).sort_values(keys).reset_index(drop=True)
        diff=int((a!=b).any(axis=1).sum()) if len(a)==len(b) else None
        row=dict(table=name,key='+'.join(keys),expected=len(df),hive_rows=len(got),
                 duplicate_keys=int(got.duplicated(keys).sum()),different_rows=diff)
        print(row,flush=True)
        if diff and diff>0:
            print((a!=b).sum().to_dict(),flush=True)
        audit.append(row)
    return audit


def main():
    frames,items=inventory()
    cap,st,checks,totals=reference(frames)
    ddl=make_sql(items)
    (HERE/'dim.sql').write_text(ddl+'\n',encoding='utf8')
    (HERE/'dim_manifest.json').write_text(json.dumps(items,ensure_ascii=False,indent=2),encoding='utf8')
    if '--audit' not in sys.argv:
        paths=[BASE+'/'+a['table'] for a in items]
        proc(['docker','exec',NN,'hdfs','dfs','-mkdir','-p',*paths])
        proc(['docker','exec',NN,'hdfs','dfs','-chown','hive:users',BASE,*paths])
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(transfer,items))
        print('Creating Hive DIM tables and refreshing aggregates',flush=True)
        sql(ddl)
    audit=compare(frames,cap,st)
    expected=dict(districts=16,streets=226,street_names=226,pile_types=12,grid_cnt=28110,piled_grid_cnt=5000,
                  station_cnt=11401,pile_cnt=56708,normal_pile_cnt=54987,capacity_kw=7176144,normal_capacity_kw=6972965)
    load_ok=all(a['different_rows']==0 and a['duplicate_keys']==0 for a in audit)
    source_diffs={k:checks[k] for k in ('station_capacity_diff','profile_key_diff','profile_count_diff')}
    hard_errors={k:v for k,v in checks.items() if k not in source_diffs}
    success=totals==expected and not any(checks.values()) and load_ok
    diffs=pd.read_csv(HERE/'dim_profile_differences.csv')
    station_kw=int(frames['dim_station_info'].total_power_kw.astype(int).sum())
    grid_diff=diffs.grid_id.nunique()
    report=dict(verified=success,checked_at=datetime.now(timezone.utc).isoformat(),totals=totals,
                expected=expected,integrity_errors=checks,tables=audit)
    report.update(hive_matches_reference=load_ok,source_discrepancies=source_diffs,
                  profile_affected_grids=int(grid_diff),station_declared_kw=station_kw,
                  status='PASS' if success else 'SOURCE_DIFFERENCES' if load_ok and totals==expected and not any(hard_errors.values()) else 'FAILED')
    (HERE/'dim_audit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(report['status'],grid_diff,station_kw,flush=True)
    with (HERE/'dim_audit.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=audit[0])
        w.writeheader()
        w.writerows(audit)
    if report['status']=='FAILED':
        raise SystemExit('DIM validation failed, see dim_audit.json')
    if not success:
        print('Source differences remain. See dim_audit.json and both difference CSVs.')


if __name__=='__main__':
    main()
