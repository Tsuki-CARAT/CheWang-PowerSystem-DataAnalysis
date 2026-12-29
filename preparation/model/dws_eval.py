"""Frozen Swin-MoE evaluation on the official DWS. No weight updates, no ADS writes."""
import csv, json, sys, time, gc
from datetime import datetime,timezone
import numpy as np
import torch
import demand as dm
import swin5 as sw
from dws_dataset import HERE,OUT,PANEL,OLD,V5,read_json,save,check,days,sha,channels,ids,splits
def switch(data):
    dm.DATA=sw.DATA=data
def labels(i):
    with np.load(PANEL/(days[i-1]+'-h1.npz')) as z:return z['target_kw']
def inputs(i):
    """Return target-indexed frames. Exclude the first target of each split before model execution."""
    dt=days[i-1]
    with np.load(PANEL/(dt+'-h1.npz')) as z:
        target=z['target_time_idx']
        source=z['input_time_idx']
        target_kw=z['target_kw']
    rows=target%96
    check(np.all(source==target-1) and all(splits[days[int(t)//96]]==splits[dt] for t in source),'alignment')
    prior,city=sw.history(i)
    lag=sw.frame(i)[:-1]
    if rows[0]==0:lag=np.concatenate([sw.frame(i-1)[-1:],lag])
    check(len(lag)==len(rows) and np.array_equal(rows,np.arange(rows[0],96)),'lag mismatch')
    x=sw.assemble(prior[rows],lag)
    check(x.shape==(len(rows),5000,230) and np.isfinite(x).all(),'invalid model input')
    return x,city[rows],target_kw[rows],rows
def accumulate(xs):
    n=0
    sums=np.zeros(230,'d')
    squares=sums.copy()
    for i in xs:
        x,city,y,rows=inputs(i)
        for start in range(0,len(rows),6):
            s=slice(start,start+6)
            a=x[s][np.isfinite(y[s])].astype('d')
            sums+=a.sum(0);squares+=np.square(a).sum(0);n+=len(a)
        print('train stats',i,n,flush=True)
        del x
    mu=sums/n
    sd=np.maximum(0.15,np.sqrt(np.maximum((squares-sums*mu)/(n-1),0)))
    return dict(n=n,days=days[1:4],layout='log1p nonnegative masked lag 82; missing fraction; history 147',
                mean=mu.tolist(),sd=sd.tolist(),ddof=1,sd_floor=0.15)
def infer(net,ck,x,city,pick):
    t=sw.normalize(torch.as_tensor(x,device='cuda'),ck['mu'].cuda(),ck['sd'].cuda())
    raw=sw.predict(net,t)
    pred=sw.calibrated(raw,city,pick['weight'],pick['power'])
    check(np.isfinite(pred).all() and (pred>=0).all(),'nonfinite forecast')
    return pred,raw[...,2]
def summary(y,p):
    mask=np.isfinite(y)
    check(np.isfinite(p[mask]).all(),'forecast missing where target valid')
    return dm.score(y,np.where(mask,p,0.))
def baseline():
    tr=np.stack([labels(i) for i in [2,3,4]])
    return np.where(np.isfinite(tr).any(0),dm.mean(tr),np.nanmean(tr,dtype='d'))
def frozen_hash():
    cfg=read_json(V5/'config.json')
    pick=read_json(V5/'selected.json')
    hashes={k:sha(HERE/k) for k in cfg['hashes']}
    check(hashes==cfg['hashes'],('v5 source changed',[k for k in hashes if hashes[k]!=cfg['hashes'][k]]))
    check(sha(V5/'best.pt')==pick['sha256'],'weight mismatch')
    return cfg,pick
def replay():
    cfg,pick=frozen_hash()
    check(torch.cuda.is_available(),'CUDA required for v5 reproduction')
    torch.set_float32_matmul_precision('high')
    stats=read_json(OUT/'manifest.json')
    for name,h in stats['files'].items():check(sha(OUT/name)==h,name)
    switch(OLD)
    net,ck=sw.load_model()
    check(ck['epoch']==pick['epoch'] and ck['ids']==ids and ck['channels']==channels,'checkpoint key mismatch')
    check(ck['mu'].numel()==230 and torch.isfinite(ck['mu']).all() and ck['sd'].min()>=.15,'v5 normalization')
    print('checkpoint',cfg['params'],pick['epoch'],torch.cuda.get_device_name(),flush=True)
    x,c=sw.batch(7)
    oldpred,_=infer(net,ck,x,c,pick)
    del x
    oldtruth=dm.truth(7)
    with np.load(V5/'forecast.npz') as z:
        check(np.array_equal(z['grid_id'],ids) and np.array_equal(z['actual'],oldtruth,equal_nan=True),'v5 truth mismatch')
        diff=np.abs(z['pred']-oldpred)
        check(diff.mean()<.1,'old prediction replay failed')
        original=z['pred'].copy()
    report=dict(sha256=pick['sha256'],epoch=ck['epoch'],training_seed=cfg['seed'],architecture='cpw-swin-v5',
                cuda=torch.cuda.get_device_name(),torch=str(torch.__version__),frozen_source=cfg['hashes'],
                code_hash={p:sha(HERE/p) for p in ['dws_dataset.py','dws_export.py','dws_eval.py']},
                replay_mean_abs=float(diff.mean()),replay_max=float(diff.max()),original_full=summary(oldtruth,original),
                old_on_common=summary(labels(7),oldpred),old_calibration=[pick['weight'],pick['power']])
    print('original',report['original_full'],report['replay_mean_abs'],flush=True)
    # Reconstruct published normalization exactly using only original training rows.
    n=0
    sums=np.zeros(230,'d');sq=sums.copy()
    for day in [2,3,4]:
        oldx,_=sw.batch(day)
        y=dm.truth(day)
        for a,b in zip(np.split(oldx,16),np.split(y,16)):
            vals=a[np.isfinite(b)].astype('d')
            sums+=vals.sum(0);sq+=np.square(vals).sum(0);n+=len(vals)
        del a,b,vals,oldx
    mu=sums/n
    sd=np.maximum(0.15,np.sqrt(np.maximum((sq-sums*mu)/(n-1),0)))
    report['v5_stats_check']=dict(n=n,mu_max=float(abs(mu-ck['mu'].numpy()).max()),sd_max=float(abs(sd-ck['sd'].numpy()).max()))
    print('stats audit',report['v5_stats_check'],flush=True)
    check(n==cfg['n_train'] and np.allclose(mu,ck['mu'].numpy(),atol=1e-5) and np.allclose(sd,ck['sd'].numpy(),atol=1e-5),'checkpoint statistics')
    switch(PANEL)
    new=accumulate([2,3,4])
    check(new['n']==stats['labels']['train'],'training population')
    save(OUT/'train_normalization.json',new)
    check(np.array_equal(sw.layout()[0],net.regions.cpu()),'grid layout')
    val_y=[];val_p=[]
    base=baseline()
    for i in (5,6,7):
        x,c,y,rows=inputs(i)
        p,cars=infer(net,ck,x,c,pick)
        print('DWS',i,summary(y,p),flush=True)
        if i<7:
            val_y.append(y);val_p.append(p)
            del x
            continue
        missing=x[:,:,82].copy()
        del x
    val=np.vstack(val_y);vp=np.vstack(val_p)
    report['validation']=summary(val,vp)
    report['validation_base']=summary(val,np.vstack([base[1:],base]))
    report['test']=summary(y,p)
    report['test_base']=summary(y,base[rows])
    report['new_vs_base_pct']=100*(1-report['test']['WAPE']/report['test_base']['WAPE'])
    report['new_minus_old_pp']=100*(report['test']['WAPE']-report['old_on_common']['WAPE'])
    fault=(rows>=68)&(rows<=79)
    for name,mask in [('fault',fault),('outside',~fault),('input_fully_masked',missing==1),('input_observed',missing<1)]:
        if mask.ndim==1:mask=mask[:,None]
        obs=np.where(mask,y,np.nan)
        report[name]={k:summary(obs,z) for k,z in [('DWS',p),('old',oldpred[rows]),('base',base[rows])]}
    residual=val.astype('d')-vp
    quant=np.nanquantile(residual,[.05,.95])
    report['interval_dws_val_p05_p95']=quant.tolist()
    low,high=[np.maximum(0.,p+off) for off in quant]
    good=np.isfinite(y)
    report['test_coverage']=float(((y[good]>=low[good])&(y[good]<=high[good])).mean())
    check(report['validation']['n']==stats['labels']['validation'] and report['test']['n']==stats['labels']['test'],'label count')
    np.savez_compressed(OUT/'test_h1.npz',grid_id=np.array(ids),target_slot=rows+1,input_slot=rows,
          target_time_idx=576+rows,actual=y,pred=p,scored=good,baseline=base[rows],old_pred=oldpred[rows],
          lower=low,upper=high,charging_vehicle=cars,missing_rate=missing)
    with (OUT/'series.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['target_slot','time','fault','valid','actual_kw','dws_kw','old_kw','base_kw','wape','mae','rmse'])
        for j,s in enumerate(rows):
            ok=good[j];m=summary(y[j:j+1],p[j:j+1])
            w.writerow([s+1,f'{s//4:02}:{s%4*15:02}',int(fault[j]),m['n'],
              *[a[ok].sum(dtype='d') for a in (y[j],p[j],oldpred[s],base[s])],m['WAPE'],m['MAE'],m['RMSE']])
    check(sha(V5/'best.pt')==pick['sha256'],'weight changed')
    report['at']=datetime.now(timezone.utc).isoformat()
    save(OUT/'metrics.json',report)
    print('PASS',report['test'],report['test_base'],report['new_minus_old_pp'],flush=True)
if __name__=='__main__':replay()
