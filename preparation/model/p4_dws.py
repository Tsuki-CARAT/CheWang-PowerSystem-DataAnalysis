"""Frozen v5 rolling replay on the local DWS snapshot. No services or DB writes."""
from datetime import datetime,timezone
import numpy as np
import torch
import demand as dm
import swin5 as sw
from dws_dataset import HERE,OUT,PANEL,V5,W,ids,channels,check,read_json,save,sha,days
from dws_eval import switch,inputs,baseline,frozen_hash,infer,summary
from serve_swin5 import SwinService,previous
ROOT=HERE/'runs/p4-dws-v5/validated'
DATE='2026-09-07'
VERSION='cpw-swin-v5'
SOURCE='cpw_dws.dws_model_82/20260901-20260907'
RULES=HERE/'p4_rules.json'
def load_service():
    switch(PANEL)
    cfg,pick=frozen_hash()
    torch.set_float32_matmul_precision('high')
    model=SwinService('cuda')
    check(model.info['ids']==ids and model.info['channels']==channels and model.info['source']=='cpw_dws.dws_model_82','DWS layout')
    check(model.cfg==pick and model.info['pile_count']==read_json(PANEL/'panel.json')['pile_count'],'service')
    return model,cfg,pick

def truth(day):
    x,bad=dm.read(day)
    with np.load(PANEL/(days[day-1]+'-h1.npz')) as z:
        check(np.array_equal(bad,z['dirty']),'flags')
        invalid=bad|z['missing_power']|z['missing_pile']
        y=np.where(invalid,np.nan,x[:,:,0])
        check(np.array_equal(y[1:],z['target_kw'][1:],equal_nan=True),'target keys')
        car=np.where(bad|z['missing_pile']|z['missing_vehicle'],np.nan,dm.fields(day)[2])
    return y,car,bad

def quantiles(y,p):
    e=y.astype('d')-p
    return dict(grid=np.nanquantile(e,[.05,.95]).tolist(),city=np.quantile(np.nansum(e,axis=1),[.05,.95]).tolist())
def bounds(p,quant):
    return [np.maximum(0,p.astype('d')+v) for v in quant]
def coverage(y,lo,hi):
    ok=np.isfinite(y)
    return float(((y>=lo)&(y<=hi))[ok].mean())
def totals(a,ok):
    return np.where(ok,a,0).sum(1,dtype='d')
def count(actual,pred,threshold):
    mask=np.isfinite(actual)&np.isfinite(pred)
    a=mask&(actual>threshold);b=mask&(pred>threshold)
    n=int(a.sum());f=int(b.sum());tp=int((a&b).sum())
    return dict(valid=int(mask.sum()),observed=n,predicted=f,hits=tp,
        precision=tp/f if f else None,recall=tp/n if n else None)

def replay(model):
    # Store each horizon by target, with no wrap-around or fabricated next-day rows.
    kw=np.full((4,96,5000),np.nan,'f')
    cars=np.full_like(kw,np.nan)
    missing=np.zeros((96,5000),'f')
    # Keep the split-local batch boundaries unchanged. Midnight is a separate issue.
    for s in (np.array([0]),np.arange(1,96)):
        lag=previous(s)
        missing[s]=np.isnan(lag).mean(-1,dtype='f')
        kw[0,s],cars[0,s]=next(model.steps(s,lag,1))
        del lag
    # Never read future observations in a rollout. Use model outputs for load,
    # a past weekday for other channels, as in serve_swin5.SwinService.steps.
    for h in range(1,4):
        for start in range(0,96-h,12):
            t=np.arange(start,min(start+12,96-h))+h
            prev=t-1
            lag=np.where(model.bad[prev,:,None],np.nan,model.proxy[prev])
            lag[:,:,0]=kw[h-1,prev]
            kw[h,t],cars[h,t]=next(model.steps(t,lag,1))
    return kw,cars,missing

def main():
    check(not ROOT.exists(),str(ROOT)+' exists')
    manifest=read_json(OUT/'manifest.json')
    for f,h in manifest['files'].items():check(sha(OUT/f)==h,f)
    for f,h in manifest['contracts'].items():check(sha((HERE if f=='feature_contract.json' else W)/f)==h,f)
    model,cfg,pick=load_service()
    print('Verified panel, contracts and checkpoint',pick['sha256'])
    vs=[];ys=[]
    for day in (5,6):
        a,c,y,s=inputs(day)
        p,_=infer(model.net,dict(mu=model.mu,sd=model.sd),a,c,pick)
        vs.append(p);ys.append(y);del a
    val=np.vstack(ys);vp=np.vstack(vs)
    band=quantiles(val,vp)
    check(np.allclose(band['grid'],read_json(OUT/'metrics.json')['interval_dws_val_p05_p95'],atol=.001),'validation parity')
    print('Validation',summary(val,vp),band)
    kw,cars,miss=replay(model)
    y,car,bad=truth(7)
    base=baseline()
    good=np.isfinite(y)
    p=kw[0]
    lo,hi=bounds(p,band['grid'])
    city=totals(p,good);obs=totals(y,good)
    low,high=bounds(city,band['city'])
    with np.load(OUT/'test_h1.npz') as z:
        check(np.array_equal(y[1:],z['actual'],equal_nan=True) and np.array_equal(z['grid_id'],ids),'strict truth')
        delta=abs(z['pred'].astype('d')-p[1:])
        check(delta.mean()<.01,'unexpected replay deviation')
        qdiff=abs(z['charging_vehicle'].astype('d')-cars[0,1:])
        print('H1 parity',delta.mean(),delta.max(),qdiff.max())
    cap=np.array(model.info['capacity'],dtype='d')
    plugs=np.array(model.info['pile_count'])
    check((cap>0).all() and (plugs>0).all(),'threshold denominator')
    rules=read_json(RULES)
    check(rules['overload']==.9 and 0<rules['queue']<=1,'threshold')
    leads=[]
    for j in range(4):
        k,n=kw[j,j:],cars[j,j:]
        check(np.isfinite(k).all() and np.isfinite(n).all() and min(k.min(),n.min())>=0,'forecast')
        r=dict(minutes=15*(j+1),slots=96-j,rows=int(k.size),load=summary(y[j:],k),
            vehicles=summary(car[j:],n),overload=count(y[j:],k,rules['overload']*cap),
            queue=count(car[j:],n,rules['queue']*plugs))
        leads.append(r)
        print('lead',r)
    fault=np.arange(96)
    fault=(fault>=68)&(fault<80)
    metrics=dict(date=DATE,horizon=1,model_version=VERSION,placeholder=False,source=SOURCE,
        trained_at=read_json(V5/'metrics.json')['trained_at'],evaluated_at=datetime.now(timezone.utc).isoformat(),
        training=dict(seed=cfg['seed'],epoch=pick['epoch'],weight_sha=pick['sha256'],train=days[1:4],validation=days[4:6],test=days[6:],history=days[:1],panel='panel-v2'),
        input_schema='DWS 82',input_time_idx=[575,670],forecast_time_idx=[576,671],device=torch.cuda.get_device_name(),torch=str(torch.__version__),
        expected=p.size,scored=int(good.sum()),prediction_only=int((~good).sum()),model=summary(y,p),grid_slot_mean=summary(y,base),
        fault=summary(y[fault],p[fault]),outside_fault=summary(y[~fault],p[~fault]),midnight=summary(y[:1],p[:1]),
        strict_95=summary(y[1:],p[1:]),reference_mae=float(delta.mean()),reference_max=float(delta.max()),reference_car_max=float(qdiff.max()),
        validation=summary(val,vp),error_band=dict(method='DWS validation actual minus forecast P05/P95, H1; city sums on paired grids',**band),
        coverage=coverage(y,lo,hi),city_coverage=coverage(obs,low,high),rules=rules,leads=leads,
        sources={f:sha(HERE/f) for f in ('p4_dws.py','p4_rules.json','swin5.py','demand.py','serve_swin5.py','dws_eval.py','dws_dataset.py','spatial.py','network.py')},
        snapshot_sha=sha(OUT/'manifest.json'))
    metrics['relative_gain']=1-metrics['model']['WAPE']/metrics['grid_slot_mean']['WAPE']
    ROOT.mkdir(parents=True)
    np.savez_compressed(ROOT/'forecast.npz',grid_id=np.array(ids),actual=y,actual_cars=car,pred=p,charging_vehicle=cars[0],
        missing_rate=miss,lower=lo,upper=hi,baseline=base,scored=good,dirty=bad,city_lower=low,city_upper=high,
        capacity=cap,piles=plugs,input_time_idx=np.arange(575,671),target_time_idx=np.arange(576,672))
    np.savez_compressed(ROOT/'warnings.npz',load=kw,cars=cars)
    metrics['arrays']={f:sha(ROOT/f) for f in ('forecast.npz','warnings.npz')}
    save(ROOT/'metrics.json',metrics)
    print('H1',metrics['model'],metrics['grid_slot_mean'],metrics['reference_mae'],metrics['reference_max'])
if __name__=='__main__':main()