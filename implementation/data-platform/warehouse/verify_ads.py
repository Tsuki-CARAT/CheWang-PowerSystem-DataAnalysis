"""Compare gap ranking populations and test a scoped KPI rebuild."""
from load_ads import HERE,query,run,log,DAYS
import json,math
def kpis():
    lines=query("SELECT 'DAY',dt,energy_kwh,avg_load_kw,load_ratio,peak_slot,peak_kw,peak_load_ratio,fault_slots,fault_missing,coalesce(fault_rate_all,-1),coalesce(fault_rate_piled,-1),missing_15min,dirty FROM cpw_ads.ads_kpi;")
    return {r[1]:list(map(float,r[2:])) for r in (s.split('\t') for s in lines.splitlines()) if r[0]=='DAY'}
q="""SELECT 'POP',dt,min(if(pile_cnt=0,gap_score,NULL)),max(if(pile_cnt=0,gap_score,NULL)),
 min(if(gap_rank<=50,gap_score,NULL)),sum(if(gap_rank<=50 and pile_cnt=0,1,0)),
 max(if(pile_cnt=0,veh_avg,NULL)),max(if(pile_cnt=0,chg_avg,NULL)),min(veh_p99),min(pile_p50),
 count(distinct if(pile_cnt=0,gap_score,null)),
 sum(if(abs(demand_score-least(100.0,veh_avg/veh_p99*100))>0.000001 OR
 abs(supply_score-least(100.0,pile_cnt/pile_p50*100))>0.000001 OR
 abs(pressure_score-if(pile_cnt=0,0,least(100.0,greatest(0.0,load_ratio*100))))>0.000001,1,0))
 FROM cpw_ads.ads_grid_gap GROUP BY dt;
"""
for name in ('gap','idle','new_site'):
    q+=f"SELECT '{name}',dt,count(*),count(distinct grid_id),sum(if(pile_cnt=0,1,0)) FROM cpw_ads.ads_{name}_top50 GROUP BY dt;\n"
(HERE/'ads_gap_check.sql').write_text(q,encoding='utf8')
data={k:{} for k in ('POP','gap','idle','new_site')}
for line in query((HERE/'ads_views.sql').read_text(encoding='utf8')+q).splitlines():
    k,*args=line.split('\t')
    if k in data:
        d,*nums=args
        data[k][d]=list(map(float,nums))
for k,day in data.items():
    if set(day)!=set(DAYS):raise ValueError(k)
    for d,x in day.items():
        if k=='POP':
            if x[-1]!=0 or x[-2]<=1:raise ValueError((k,d,x))
        elif x[:2]!=[50,50] or (k=='new_site' and x[2]!=50) or (k=='idle' and x[2]!=0):
            raise ValueError((k,d,x))
print(data,flush=True)
(HERE/'ads_gap_check.json').write_text(json.dumps(data,indent=2),encoding='utf8')
before=kpis()
run([DAYS[-1]],['kpi'])
after=kpis()
if set(before)!=set(DAYS) or set(after)!=set(DAYS) or any(not math.isclose(x,y,rel_tol=1e-12,abs_tol=1e-10)
    for d in DAYS for x,y in zip(before[d],after[d],strict=True)):raise ValueError((before,after))
(HERE/'ads_repeat.json').write_text(json.dumps(dict(before=before,after=after),indent=2),encoding='utf8')
log('gap_and_kpi_repeat_verified')
