"""Read-only replay of locked results apart from a local verification report."""
import csv
from unittest.mock import patch
import numpy as np
import demand as dm
import swin5 as sw
from score_v6 import restore,compare
from v6_data import RUN,CACHE,OUT,HERE,ids,channels,read_json,save,sha,check,generate
def audit(y,p,expected):
    valid=np.isfinite(y)
    diff=np.where(valid,p.astype('d')-y,0)
    denom=np.abs(y[valid]).astype('d').sum()
    m=dict(n=int(valid.sum()),WAPE=abs(diff).sum()/denom,MAE=abs(diff).sum()/valid.sum(),
           RMSE=np.sqrt(np.square(diff).sum()/valid.sum()),city_WAPE=abs(diff.sum(axis=1)).sum()/denom)
    check(all(abs(m[k]-expected[k])<1e-9 for k in m),str(m))
def verify():
    lock,stats,infer=restore()
    m=read_json(RUN/'metrics.json')
    check(m['selection_sha']==sha(RUN/'selection.json') and m['source_sha']==sha(HERE/'score_v6.py'),'lock')
    for f,h in m['outputs'].items():check(sha(RUN/f)==h,f)
    with (RUN/'trials.csv').open() as f:
        rows=list(csv.DictReader(f))
    check(len(rows)==lock['trials']==144,'trials')
    best=min(rows,key=lambda t:float(t['objective']))
    check(all(str(v)==best[k] for k,v in lock['selected'].items()),'selection')
    for name,record in lock['candidates'].items():
        check(sha(RUN/name/'best.pt')==record['sha256'] and sha(RUN/name/'validation.npz')==record['validation_sha'],name)
    report={'test_replay':{},'hashes':True,'splits':{}}
    n=0;mu=np.zeros(314);sq=mu.copy()
    for split,days,first,end in [('train',[2,3,4],97,384),('validation',[5,6],385,576),('test',[7],577,672)]:
        path=OUT/(split+'.npz')
        check(sha(path)==read_json(OUT/'verified.json')[split]['sha256'],split)
        with np.load(path) as z:
            check(np.array_equal(z['grid_id'],ids) and np.array_equal(z['channels'],channels),'id')
            check(np.array_equal(z['target_time_idx'],np.arange(first,end)) and np.array_equal(z['input_time_idx'],np.arange(first-1,end-1)),'index')
            y=z['charge_load_kw'];cars=z['charging_vehicle']
            check(np.array_equal(np.isfinite(y),z['valid']),'mask')
            report['splits'][split]=[len(y),int(z['valid'].sum())]
        if split=='test':break
        for day in days:
            a=np.load(CACHE/f'x{day}.npy',mmap_mode='r')
            with np.load(CACHE/f'y{day}.npz') as q:
                ix=(day-1)*96+q['slots']-first
                check(np.array_equal(q['y'],np.stack([y[ix],cars[ix]],-1),equal_nan=True),'cache')
                check(np.array_equal(ix,np.flatnonzero(np.arange(first,end)//96==day-1)),'slots')
            for j in range(0,len(a),8):
                block=a[j:j+8]
                check(np.isfinite(block).all(),'input')
                if split=='train':
                    v=block[np.isfinite(y[ix[j:j+8]])].astype('d')
                    n+=len(v);mu+=v.sum(0);sq+=np.square(v).sum(0)
        if split=='validation':
            b=lock['selected']
            with np.load(RUN/b['name']/'validation.npz') as z:
                p=sw.calibrated(z['raw'],z['city'],b['weight'],b['power'])
                audit(y,p,b)
                check(np.allclose(np.nanquantile(y.astype('d')-p,[.05,.95]),lock['residual']),'interval')
    mu/=n
    sd=np.sqrt(np.maximum(0,(sq-n*mu*mu)/(n-1))).clip(.15)
    check(n==stats['train_n'] and np.allclose(mu,stats['mean'],atol=1e-9) and np.allclose(sd,stats['sd'],atol=1e-9),'stats')
    report['scaler_n']=n
    print('Splits and all scaler columns checked',report)
    a,target,c,s,names=generate(7)
    check(np.array_equal(target,np.stack([y,cars],-1),equal_nan=True),'test truth')
    p,raw=infer(a,c)
    with np.load(RUN/'forecast.npz') as z:
        check(np.array_equal(z['grid_id'],ids) and np.array_equal(z['actual'],y,equal_nan=True),'truth')
        check(np.array_equal(z['target_slot'],s+1) and np.array_equal(z['input_slot'],s) and np.array_equal(z['target_time_idx'],576+s),'time')
        good=np.isfinite(y)
        check(np.array_equal(z['scored'],good) and np.array_equal(a[:,:,82],z['missing_rate']),'masks')
        for k,new in [('pred',p),('charging_vehicle',raw[:,:,2])]:
            err=abs(z[k]-new)
            check(np.isfinite(new).all() and new.min()>=0 and err.mean()<.001,k)
            report['test_replay'][k]={'mean_delta':float(err.mean()),'max_delta':float(err.max())}
        ps,common,files=compare(y,s,z['pred'])
        check(np.array_equal(common,z['common']) and files==m['references'],'comparison')
        for k,pred in ps.items():
            if k!='v3':audit(y,pred,m['full'][k])
            audit(np.where(common,y,np.nan),pred,m['common'][k])
        audit(cars,z['charging_vehicle'],m['charging_vehicle'])
        for k,q in zip(['lower','upper'],lock['residual']):
            check(np.array_equal(z[k],(z['pred'].astype('d')+q).clip(0)),k)
        inside=(y>=z['lower'])&(y<=z['upper'])
        check(inside[good].mean()==m['coverage'],'coverage')
    print('Scores and CUDA replay checked',report['test_replay'])
    original=dm.read
    def changed(day):
        x,bad=original(day)
        if day==7:
            x=x.copy();bad=bad.copy()
            x[72:]=1234;bad[72:]=False
        return x,bad
    with patch.object(dm,'read',changed),patch.object(sw,'read',changed):
        alt,_,cc,ss,_=generate(7)
    check(np.array_equal(c,cc) and np.array_equal(s,ss),'city')
    check(all(np.array_equal(a[i],alt[i]) for i in np.where(s<=72)[0]),'future leak')
    check(not np.array_equal(a[s==73],alt[s==73]),'ineffective perturbation')
    report.update(unchanged_through='18:00',changed_at='18:15',features=314,metrics_sha=sha(RUN/'metrics.json'),
                  script_sha=sha(HERE/'verify_v6.py'),passed=True)
    save(RUN/'verified.json',report)
    print('PASS',report)
if __name__=='__main__':verify()