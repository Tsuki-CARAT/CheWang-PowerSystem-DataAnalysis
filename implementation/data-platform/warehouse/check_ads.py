"""Hive ADS checks, independent DWS reconciliation and local report. Never alters input data."""
from load_ads import HERE,DAYS,query,tables,models,log
import csv,json,sys
from math import isclose
refs=json.loads((HERE/'dws_week.json').read_text(encoding='utf8'))['metrics']
measures='missing_power missing_pile missing_vehicle missing_15min dirty'.split()
sums={k:'sum('+k+')' for k in measures}
def wh(expr):return 'cast(round(sum('+expr+')*1000) as bigint)'
def bad(cond):return 'sum(if('+cond+',0,1))'
clock="slot between 1 and 96 AND p96=printf('%02d:%02d',cast((slot-1) DIV 4 AS int),cast((slot-1)%4*15 AS int))"
daily=dict(wh=wh('energy_kwh'),vehicles='round(sum(veh_avg)*96)',capacity='sum(capacity_kw)',piles='sum(pile_cnt)')
cases={
'grid_15min':(480000,'grid_id,slot',dict(**sums,wh=wh('charge_load*0.25'),errors=bad(clock+""" AND pile_cnt>0 AND lon between 120 and 123 AND lat between 30 and 32
 AND (charge_load is null)=(missing_power=1) AND (veh is null)=(missing_vehicle=1)
 AND (load_ratio <=> charge_load/nullif(capacity_kw,0)) AND fault_window=if(dt='20260907' AND slot between 69 and 80,1,0)"""))),
'grid_heatmap':(28110,'grid_id',dict(**daily,**sums,no_pile='sum(if(pile_cnt=0,1,0))',
 errors=bad("""lon between 120 and 123 and lat between 30 and 32 and
 ((pile_cnt=0 and charge_load=0 and veh_pile_ratio is null and load_ratio is null)
 or (pile_cnt>0 and abs(energy_kwh-avg_load_kw*24)<0.00001 and abs(load_ratio-avg_load_kw/capacity_kw)<0.000001))"""))),
'street_daily':(226,'xzq_name,jd_name',dict(**daily,ranks='count(distinct city_rank)')),
'district_supply':(16,'xzq_name',dict(**daily,ranks='count(distinct energy_rank)')),
'street_series':(226*96,'xzq_name,jd_name,slot',dict(**sums,wh=wh('charge_load_kw*0.25'),vehicles='sum(vehicle_count)',errors=bad(clock))),
'region_series':(17*96,"scope,coalesce(xzq_name,'-'),slot",dict(wh=wh("if(scope='city',charge_load_kw*0.25,0)"),
 district_wh=wh("if(scope='district',charge_load_kw*0.25,0)"),vehicles="sum(if(scope='city',vehicle_count,0))",
 city_rows="sum(if(scope='city',1,0))",errors=bad(clock))),
'grid_gap':(28110,'grid_id',dict(top50='sum(if(gap_rank<=50,1,0))',no_pile_top='sum(if(gap_rank<=50 and pile_cnt=0,1,0))',
 idle50='sum(if(idle_rank<=50,1,0))',under_1pct='sum(if(pile_cnt>0 and load_ratio<0.01,1,0))',
 distinct_no_pile='count(distinct if(pile_cnt=0,gap_score,null))',p50='min(pile_p50)',p99='min(veh_p99)',
 errors=bad("""gap_score between 0 and 100 and abs(gap_score-(0.45*demand_score+0.25*(100-supply_score)+0.30*pressure_score))<0.000001
 and (pile_cnt>0 or (supply_score=0 and pressure_score=0)) and (idle_rank is null or (avg_free>0 and load_ratio<0.01 and pile_cnt>0))"""))),
'pile_structure':(4,'pile_group',dict(piles='sum(pile_cnt)',capacity='sum(capacity_kw)',shares='sum(count_share)',capshares='sum(capacity_share)',
 ac="sum(if(pile_group='ac',pile_cnt,0))",ac_kw="sum(if(pile_group='ac',capacity_kw,0))")),
'quality':(96,'slot',dict(**sums,fault='sum(fault_window)',fault_missing='sum(fault_window*missing_power)',
 errors=bad(clock+' and abs(missing_rate_all-missing_power/28110)<0.00000001 and abs(missing_rate_piled-missing_power/5000)<0.00000001'))),
'kpi':(1,'dt',dict(**sums,wh=wh('energy_kwh'),piles='sum(pile_cnt)',capacity='sum(capacity_kw)',fault_missing='sum(fault_missing)',
 errors=bad("""grid_cnt=28110 AND piled_grid_cnt=5000 AND station_cnt=11401 AND normal_pile_cnt=54987 AND normal_capacity_kw=6972965
 and abs(avg_load_kw*24-energy_kwh)<0.001 and abs(load_ratio-avg_load_kw/capacity_kw)<0.000001
 and abs(peak_load_ratio-peak_kw/capacity_kw)<0.000001 and (if(dt='20260907',
 fault_slots=12 and abs(fault_rate_all-10519/337320)<0.000001 and abs(fault_rate_piled-10519/60000)<0.000001,
 fault_slots=0 and fault_rate_all is null and fault_rate_piled is null))""")))
}
def checks(names):
    sql=[]
    for name in names:
        n,key,aggs=cases[name]
        # Serialized key values use separator absent from date, grid IDs and administrative names.
        parts=key.replace("coalesce(xzq_name,'-')","xzq_name").split(',')
        exprs=[f"coalesce(cast({k} as string),'-')" for k in parts]
        pk="concat_ws('|',"+','.join(exprs)+")"
        sql.append(f"""SELECT 'ADS:{name}',dt,count(*),count(distinct {pk}),
 {', '.join(aggs.values())} FROM cpw_ads.ads_{name} GROUP BY dt;""")
    return '\n'.join(sql)+'\n'
def fetch(names):
    sql=checks(names)
    (HERE/'ads_checks.sql').write_text(checks(cases),encoding='utf8')
    out=query(sql)
    report={}
    for line in out.splitlines():
        if not line.startswith('ADS:'):continue
        tag,dt,*v=line.split('\t')
        name=tag[4:]
        keys=['rows','unique_keys',*cases[name][2]]
        report.setdefault(name,{})[dt]=dict(zip(keys,[float(x) if x!='NULL' else None for x in v],strict=True))
    return report
def validate(rep):
    errors={}
    for name,(n,key,aggs) in cases.items():
        if set(rep.get(name,{}))!=set(DAYS):
            errors[name]='missing or extra dt'
            continue
        for d,r in rep[name].items():
            u=refs[d]
            want=dict(rows=n,unique_keys=n,wh=u['source_wh'],district_wh=u['source_wh'],capacity=u['capacity_kw'],
                piles=56708,no_pile=23110,errors=0,ranks=n,fault=u['fault_rows']/5000,fault_missing=u['fault_power'],
                shares=1,capshares=1,ac=23772,ac_kw=166404,top50=50,idle50=50,city_rows=96,
                **{k:u[k] for k in measures})
            if 'vehicles' in r:want['vehicles']=rep['grid_heatmap'][d]['vehicles']
            for k,v in r.items():
                if v is None or (k in want and not isclose(v,want[k],abs_tol=0.001,rel_tol=0)):
                    errors[name+d+k]=[v,want.get(k)]
            if name=='grid_gap' and (r['distinct_no_pile'] or 0)<2:errors[name+d]='degenerate gap'
    return errors
def check_model_rows(rows):
    from load_forecast import TABLES,DT,inventory,inputs,read
    counts={name:int(n) for name,n in rows}
    receipt=HERE/'forecast_verified.json'
    if len(rows)!=3 or set(counts)!=set(TABLES):
        raise ValueError('Missing forecast table counts')
    if not any(counts.values()) and not receipt.exists():
        return
    if counts!={name:v[0] for name,v in TABLES.items()} or not receipt.exists():
        raise ValueError('Forecast counts or provenance changed')
    report=read(receipt)
    if not report['passed'] or report['dt']!=DT or report['repeat']['action']!='skip_identical':
        raise ValueError('Forecast not accepted')
    state=inventory(inputs(),report['repeat']['sha256'])
    if set(state.values())!={'identical'}:
        raise ValueError('Forecast partition differs from verified release')

def detail():
    sql="""SELECT 'KPI',dt,energy_kwh,avg_load_kw,load_ratio,peak_slot,peak_kw,peak_load_ratio,fault_rate_all,fault_rate_piled
FROM cpw_ads.ads_kpi;
SELECT 'CITY',dt,slot,charge_load_kw FROM cpw_ads.ads_region_series WHERE scope='city';
SELECT 'PILE',pile_group,pile_cnt,capacity_kw,count_share,capacity_share FROM cpw_ads.ads_pile_structure WHERE dt='20260907';
SELECT 'RANK',xzq_name,energy_kwh FROM cpw_ads.ads_district_supply WHERE dt='20260907' AND energy_rank=1;
SELECT 'STREET',xzq_name,jd_name,energy_kwh FROM cpw_ads.ads_street_daily WHERE dt='20260907' AND city_rank=1;
SELECT 'GAP',grid_id,xzq_name,jd_name,pile_cnt,gap_score FROM cpw_ads.ads_grid_gap WHERE dt='20260907' AND gap_rank=1;
"""+'\n'.join(f"SELECT 'MODEL','{name}',count(*) FROM cpw_ads.{name};" for name in models)
    (HERE/'ads_detail.sql').write_text(sql,encoding='utf8')
    out=query(sql)
    values={k:[] for k in 'KPI CITY PILE RANK STREET GAP MODEL'.split()}
    for line in out.splitlines():
        k,*row=line.split('\t')
        if k in values:values[k].append(row)
    check_model_rows(values['MODEL'])
    with (HERE/'dws_trace_20260907.csv').open(encoding='utf-8-sig') as f:
        trace={int(r['slot']):float(r['source_kw']) for r in csv.DictReader(f)}
    for d,energy,avg,ratio,slot,peak,pr,*fault in values['KPI']:
        series={int(s):float(v) for dt,s,v in values['CITY'] if dt==d}
        if len(series)!=96 or abs(max(series.values())-float(peak))>0.001 or abs(series[int(slot)]-float(peak))>0.001:
            raise ValueError(d)
        if d==DAYS[-1] and any(abs(v-trace[s])>0.001 for s,v in series.items()):raise ValueError('slot discrepancy')
    if len(values['KPI'])!=7:raise ValueError('KPI')
    (HERE/'ads_detail.json').write_text(json.dumps(values,ensure_ascii=False,indent=2),encoding='utf8')
    print({k:v for k,v in values.items() if k!='CITY'},flush=True)

if __name__=='__main__':
    path=HERE/'ads_week.json'
    report=json.loads(path.read_text(encoding='utf8'))['metrics'] if path.exists() and sys.argv[1:] else {}
    names=sys.argv[1:] or list(cases)
    for i in range(0,len(names),3):
        batch=names[i:i+3]
        log('checking',names=batch)
        report.update(fetch(batch))
        issues=validate(report)
        path.write_text(json.dumps(dict(metrics=report,errors=issues),indent=2),encoding='utf8')
        print('checks',issues,flush=True)
    if issues:raise ValueError(issues)
    detail()
    with (HERE/'ads_audit.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        w.writerow(['table','dt','key_within_dt','rows','unique_keys','expected'])
        for n,(size,key,_) in cases.items():
            for d in DAYS:
                r=report[n][d]
                w.writerow(['ads_'+n,d,key,int(r['rows']),int(r['unique_keys']),size])
    print(report['grid_gap'][DAYS[-1]])
    log('verified',partitions=len(report)*len(DAYS))
