"""Independent local acceptance checks on staged P4 files. No DB connection."""
import os
os.environ['CUBLAS_WORKSPACE_CONFIG']=':4096:8'
from unittest.mock import patch
import json
import numpy as np
import polars as pl
import demand as dm
import serve_swin5 as svc
import swin5 as sw
from p4_dws import ROOT,HERE,OUT,PANEL,check,ids,sha,save,read_json,load_service,truth,totals,DATE,VERSION,SOURCE
from stage_p4 import schema,table_path,TABLES,DDL,classify
from predictor import risk
def eq(a,b,msg):
    check(np.array_equal(a,b,equal_nan=True),msg)
def metric(y,p,r):
    ok=np.isfinite(y)
    e=np.where(ok,p.astype('d')-y,0)
    denom=abs(y[ok].astype('d')).sum()
    test=dict(n=int(ok.sum()),WAPE=abs(e).sum()/denom,MAE=abs(e).sum()/ok.sum(),
        RMSE=np.sqrt(np.square(e).sum()/ok.sum()),city_WAPE=abs(e.sum(1)).sum()/denom)
    check(all(abs(v-r[k])<1e-9 for k,v in test.items()),str(test))
def rule_test(rules):
    rows=[(90.,8.,'normal'),(90.01,8.,'critical'),(90.,8.01,'warning'),(91.,9.,'critical'),(np.nan,9.,None)]
    for k,n,expected in rows:
        over,queue,level=classify(np.array([k]),np.array([n]),100,10,{**rules,'queue':.8})
        ref=risk(k,n,100,10,.8)
        check(ref['risk_level']==expected=={-1:None,0:'normal',1:'warning',2:'critical'}[int(level[0])],'risk')
        check(len(ref['rules'])==int(over[0])+int(queue[0]),'both flags')
def verify():
    stage=read_json(ROOT/'stage_manifest.json')
    m=read_json(ROOT/'metrics.json')
    for f,h in {**m['arrays'],**stage['files']}.items():check(sha(ROOT/f)==h,f)
    for f,h in m['sources'].items():check(sha(HERE/f)==h,f)
    check(stage['script_sha']==sha(HERE/'stage_p4.py') and stage['ddl_sha']==sha(DDL),'script and ddl')
    check(sha(OUT/'manifest.json')==m['snapshot_sha'],'snapshot')
    for f,h in read_json(OUT/'manifest.json')['files'].items():
        if f.startswith('panel'):check(sha(OUT/f)==h,f)
    result={'sha_checks':True,'tables':{},'alerts':[]}
    tables=[]
    for t,n,key in zip(TABLES,[480000,96,1],[['data_date','grid_id','slot'],['data_date','slot'],['data_date','horizon','model_version']]):
        f=pl.read_parquet(table_path(t),hive_partitioning=False)
        check(list(f.schema.items())==list(schema(t).items()) and f.height==n,t)
        check(f.select(key).n_unique()==n and f['horizon'].to_list().count(1)==n,'unique keys')
        for k,v in [('data_date',DATE),('model_version',VERSION),('updated_at',m['evaluated_at'])]:
            check(f[k].n_unique()==1 and str(f[k][0])==v,k)
        check(all(f[k].null_count()==0 for k in f.columns if k!='actual_kw'),'null')
        result['tables'][t]=n
        tables.append(f)
    f,s,b=tables
    check(json.loads(b['report'][0])==m and b['n_scored'][0]==m['scored'],'report')
    for col,key in [('wape','WAPE'),('mae','MAE'),('rmse','RMSE')]:check(b[col][0]==m['model'][key],key)
    check(b['baseline_wape'][0]==m['grid_slot_mean']['WAPE'],'baseline')
    check(f['grid_id'].to_list()==ids*96 and f['p96'].to_list()==[f'{i//4:02}:{15*(i%4):02}' for i in range(96) for _ in ids],'grid and time')
    eq(f['slot'].to_numpy(),np.repeat(np.arange(1,97),5000),'slot')
    eq(f['time_idx'].to_numpy(),np.repeat(np.arange(576,672),5000),'time_idx')
    for k,v in [('source',SOURCE),('placeholder',0),('trained_at',m['trained_at'])]:
        check(f[k].unique().to_list()==[v],k)
    with np.load(ROOT/'forecast.npz') as z:d=dict(z)
    with np.load(ROOT/'warnings.npz') as z:w=dict(z)
    eq(d['input_time_idx']+1,d['target_time_idx'],'input horizon')
    for col,name in [('charge_load_kw','pred'),('actual_kw','actual'),('pred_charging_vehicle','charging_vehicle'),
                     ('lower_kw','lower'),('upper_kw','upper'),('missing_rate','missing_rate'),('dirty','dirty'),('scored','scored')]:
        eq(f[col].to_numpy().reshape(96,-1),d[name],col)
    check(f['actual_kw'].null_count()==m['prediction_only'],'missing actual')
    model,cfg,pick=load_service()
    y,cars,bad=truth(7)
    eq(y,d['actual'],'power truth');eq(cars,d['actual_cars'],'vehicle truth');eq(bad,d['dirty'],'dirty')
    ok=np.isfinite(y);p=d['pred']
    eq(ok,d['scored'],'scored')
    check(not (ok&bad).any(),'dirty scores')
    with np.load(OUT/'test_h1.npz') as z:
        eq(z['pred'],p[1:],'H1 reference');eq(z['charging_vehicle'],d['charging_vehicle'][1:],'cars reference')
        eq(z['actual'],y[1:],'test labels')
    metric(y,p,m['model']);metric(y,d['baseline'],m['grid_slot_mean'])
    metric(y[1:],p[1:],m['strict_95'])
    pred=totals(p,ok);obs=totals(y,ok)
    for col,a in [('slot',np.arange(1,97)),('pred_sum',pred),('actual_sum',obs),('n_scored',ok.sum(1)),('n_predicted',np.full(96,5000))]:
        eq(s[col].to_numpy(),a,col)
    for tag,actual,forecast,l,u,name in [('grid',y,p,d['lower'],d['upper'],'coverage'),
                ('city',obs,pred,s['lower_kw'].to_numpy(),s['upper_kw'].to_numpy(),'city_coverage')]:
        for offset,v in zip(m['error_band'][tag],[l,u]):eq((forecast.astype('d')+offset).clip(0),v,tag)
        valid=np.isfinite(actual)
        check(((actual>=l)&(actual<=u))[valid].mean()==m[name] and (l<=forecast).all() and (u>=forecast).all(),tag)
    print('Verified table schemas, row counts, keys, truth masks, metrics, intervals and exact reference')
    rules=m['rules'];rule_test(rules)
    alerts=pl.read_parquet(ROOT/'alerts.parquet')
    check(alerts.select(['grid_id','input_time_idx','horizon']).n_unique()==alerts.height,'alert key')
    eq(w['load'][0],p,'first step');eq(w['cars'][0],d['charging_vehicle'],'vehicles')
    for h in range(4):
        k=w['load'][h,h:];c=w['cars'][h,h:]
        check(np.isnan(w['load'][h,:h]).all() and np.isnan(w['cars'][h,:h]).all(),'outside')
        check(np.isfinite(k).all() and np.isfinite(c).all() and k.min()>=0 and c.min()>=0,'nonnegative')
        rec=m['leads'][h]
        metric(y[h:],k,rec['load']);metric(cars[h:],c,rec['vehicles'])
        over=k>.9*d['capacity'];queue=c>rules['queue']*d['piles']
        a=alerts.filter(pl.col('horizon')==h+1)
        j,i=np.where(over|queue)
        check(a['grid_id'].to_list()==np.array(ids)[i].tolist(),'alert keys')
        for col,values in [('overload',over[j,i]),('queue',queue[j,i]),('target_slot',j+h+1),('input_time_idx',575+j),
                           ('target_time_idx',576+j+h),('charge_load_kw',k[j,i]),('pred_charging_vehicle',c[j,i])]:
            eq(a[col].to_numpy(),values,col)
        check(a['risk_level'].to_list()==np.where(over[j,i],'critical','warning').tolist(),'priority')
        for name,mask,actual,threshold in [('overload',over,y[h:],.9*d['capacity']),('queue',queue,cars[h:],rules['queue']*d['piles'])]:
            valid=np.isfinite(actual)
            true=valid&(actual>threshold)
            r=rec[name]
            check(int((true&mask).sum())==r['hits'] and int(true.sum())==r['observed'] and int((valid&mask).sum())==r['predicted'],name)
        alt=c>rules['queue_test']*d['piles']
        check(int(alt.sum())==stage['alerts'][h]['queue_test'] and alt.sum()<queue.sum(),'threshold sensitivity')
        result['alerts'].append(a.height)
    # Overwrite current and future frames in memory only, rebuilding all model inputs.
    # At the 17:45 issue, all four target forecasts must be invariant.
    original=dm.read
    def changed(day):
        x,b=original(day)
        if day==7:
            x=x.copy();b=b.copy();x[72:]=2345;b[72:]=False
        return x,b
    focus=np.array([0,72])
    x6,b6=original(6)
    lag=svc.previous(focus)
    eq(lag[0],np.where(b6[-1,:,None],np.nan,x6[-1]),'midnight')
    eq(np.isnan(svc.previous(np.arange(96))).mean(-1,dtype='f'),d['missing_rate'],'missing rate')
    # Pin the reduction order of CUDA index_add for an exact controlled comparison.
    import torch
    torch.use_deterministic_algorithms(True)
    before=list(model.steps(focus,lag))
    control=list(model.steps(focus,lag))
    for h in range(4):
        for i in range(2):eq(before[h][i],control[h][i],'GPU repeatability')
    nextlag=svc.previous(np.array([73]))
    with patch.object(dm,'read',changed),patch.object(sw,'read',changed),patch.object(svc,'read',changed):
        hist,city=sw.history(7)
        eq(hist,model.hist,'history leak');eq(city,model.city,'city leak')
        lag2=svc.previous(focus)
        eq(lag,lag2,'input leak')
        check(not np.array_equal(nextlag,svc.previous(np.array([73])),equal_nan=True),'perturbation')
        after=list(model.steps(focus,lag2))
    for h in range(4):
        for i in range(2):eq(before[h][i],after[h][i],'future leakage')
    torch.use_deterministic_algorithms(False)
    # Compare full batches of the stored recursive replay with the reference rollout.
    steps=list(model.steps(np.arange(13,25),svc.previous(np.arange(13,25))))
    for h,(power,num) in enumerate(steps):
        for block,key in [(power,'load'),(num,'cars')]:
            error=abs(block-w[key][h,13+h:25+h])
            check(error.mean()<.01,'rollout parity')
    result.update(passed=True,midnight_input=575,exact_h1_reference=True,threshold_test=True,
                  future_perturbation='18:00 onward; forecasts issued at 17:45 unchanged for 4 steps',
                  alerts_total=alerts.height,stage_sha=sha(ROOT/'stage_manifest.json'),verifier_sha=sha(HERE/'verify_p4.py'))
    save(ROOT/'verified.json',result)
    print('PASS',result)
if __name__=='__main__':verify()