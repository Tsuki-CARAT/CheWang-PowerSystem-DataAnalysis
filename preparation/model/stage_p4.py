"""Create local Parquet staging files that match the three Hive ORC schemas."""
import json,re
from datetime import date
import numpy as np
import polars as pl
from p4_dws import ROOT,VERSION,DATE,SOURCE,RULES,HERE,W,ids,read_json,sha,save,check,totals,summary
DDL=W/'ads_ddl.sql'
PART='dt=20260907'
STAGE=ROOT/'stage'
TABLES=['ads_forecast','ads_forecast_series','ads_forecast_metrics']
def schema(table):
    sql=DDL.read_text(encoding='utf8')
    match=re.search(r'CREATE EXTERNAL TABLE IF NOT EXISTS cpw_ads\.'+table+r' \((.*?)\) PARTITIONED BY \(dt STRING\) STORED AS ORC',sql,re.S)
    check(match is not None,table)
    fields=re.findall(r'`(\w+)` (\w+)',match[1])
    types={'STRING':pl.String,'DATE':pl.Date,'INT':pl.Int32,'DOUBLE':pl.Float64}
    return {n:types[k] for n,k in fields}
def table_path(name):
    return STAGE/name/PART/'data.parquet'
def write_table(name,data):
    target=table_path(name)
    target.parent.mkdir(parents=True,exist_ok=True)
    spec=schema(name)
    check(set(spec)==set(data),name)
    df=pl.DataFrame(data).select(list(spec)).cast(spec)
    df.write_parquet(target,compression='snappy',statistics=True)
    print(name,df.shape)
def classify(kw,cars,cap,plugs,r):
    valid=np.isfinite(kw)&np.isfinite(cars)&(cap>0)&(plugs>0)
    over=valid&(kw>r['overload']*cap)
    queue=valid&(cars>r['queue']*plugs)
    return over,queue,np.select([~valid,over,queue],[-1,2,1],default=0).astype('i1')
def stamps():
    return [f'{t//4:02}:{15*(t%4):02}' for t in range(96)]
def main():
    m=read_json(ROOT/'metrics.json')
    for f,h in m['sources'].items():check(sha(HERE/f)==h,f)
    for f,h in m['arrays'].items():check(sha(ROOT/f)==h,f)
    check(not m['placeholder'] and m['model_version']==VERSION and m['date']==DATE,'metadata')
    with np.load(ROOT/'forecast.npz') as z:d=dict(z)
    with np.load(ROOT/'warnings.npz') as z:a=dict(z)
    y,p,ok=d['actual'],d['pred'],d['scored']
    check(np.array_equal(ok,np.isfinite(y)) and np.array_equal(a['load'][0],p),'mask')
    slot=np.arange(1,97);clock=stamps()
    common=dict(data_date=date.fromisoformat(DATE),horizon=1,model_version=VERSION,updated_at=m['evaluated_at'])
    fields={k:d[f].ravel() for k,f in [('charge_load_kw','pred'),('lower_kw','lower'),('upper_kw','upper'),
        ('pred_charging_vehicle','charging_vehicle'),('missing_rate','missing_rate'),('scored','scored'),('dirty','dirty')]}
    check(not STAGE.exists(),'already staged')
    write_table(TABLES[0],dict(**common,grid_id=ids*96,slot=slot.repeat(5000),p96=np.repeat(clock,5000).tolist(),
        time_idx=(575+slot).repeat(5000),actual_kw=pl.Series(y.ravel()).fill_nan(None),**fields,
        trained_at=m['trained_at'],placeholder=0,source=SOURCE))
    pred=totals(p,ok);actual=totals(y,ok)
    write_table(TABLES[1],dict(**common,slot=slot,pred_sum=pred,actual_sum=actual,lower_kw=d['city_lower'],
        upper_kw=d['city_upper'],n_scored=ok.sum(1),n_predicted=5000))
    main_scores=m['model']
    write_table(TABLES[2],dict(**common,wape=main_scores['WAPE'],mae=main_scores['MAE'],rmse=main_scores['RMSE'],
        baseline_wape=m['grid_slot_mean']['WAPE'],n_scored=main_scores['n'],report=json.dumps(m,allow_nan=False)))
    scores=[summary(y[j:j+1],p[j:j+1]) for j in range(96)]
    pl.DataFrame(dict(slot=slot,p96=clock,fault=(slot>=69)&(slot<=80),n_scored=ok.sum(1),actual_kw=actual,pred_kw=pred,
        baseline_kw=totals(d['baseline'],ok),lower_kw=d['city_lower'],upper_kw=d['city_upper'],
        full_pred_kw=p.sum(1,dtype='d'),**{k:[v[k] for v in scores] for k in ['WAPE','MAE','RMSE']})).write_csv(ROOT/'series.csv',include_bom=True)
    rules=m['rules']
    cap=d['capacity'];plugs=d['piles']
    alerts=[];stats=[]
    for h in range(4):
        k=a['load'][h,h:];c=a['cars'][h,h:]
        over,queue,level=classify(k,c,cap,plugs,rules)
        _,trial,_=classify(k,c,cap,plugs,{**rules,'queue':rules['queue_test']})
        check((level>=0).all(),'missing output')
        stats.append(dict(horizon=h+1,rows=int(k.size),overload=int(over.sum()),queue=int(queue.sum()),
            both=int((over&queue).sum()),distinct=int((level>0).sum()),normal=int((level==0).sum()),
            queue_test=int(trial.sum())))
        j,i=np.where(level>0)
        t=j+h
        alerts.append(pl.DataFrame(dict(grid_id=d['grid_id'][i].tolist(),input_time_idx=575+j,
            target_time_idx=576+t,target_slot=t+1,p96=np.array(clock)[t].tolist(),horizon=h+1,minutes=(h+1)*15,
            risk_level=np.where(over[j,i],'critical','warning').tolist(),overload=over[j,i],queue=queue[j,i],
            charge_load_kw=k[j,i].astype('d'),overload_kw=rules['overload']*cap[i],
            pred_charging_vehicle=c[j,i].astype('d'),queue_vehicles=rules['queue']*plugs[i],
            model_version=VERSION,source=SOURCE,data_date=DATE,placeholder=False)))
    alerts=pl.concat(alerts).sort(['input_time_idx','horizon','grid_id'])
    alerts.write_parquet(ROOT/'alerts.parquet',compression='snappy')
    alerts.write_csv(ROOT/'alerts.csv',include_bom=True)
    pl.DataFrame(stats).write_csv(ROOT/'alert_summary.csv',include_bom=True)
    check(rules==read_json(RULES),'rules')
    print('Alert counts',stats)
    outputs=[table_path(t) for t in TABLES]+[ROOT/f for f in ('series.csv','alerts.parquet','alerts.csv','alert_summary.csv','metrics.json')]
    save(ROOT/'stage_manifest.json',dict(file_format='parquet',target='cpw_ads ORC',dt='20260907',
         script_sha=sha(HERE/'stage_p4.py'),ddl_sha=sha(DDL),threshold_check=dict(from_ratio=rules['queue'],to_ratio=rules['queue_test'],applied=False),
         alerts=stats,files={p.relative_to(ROOT).as_posix():sha(p) for p in outputs}))
if __name__=='__main__':main()