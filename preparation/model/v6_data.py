"""Build v6 features causally from the audited DWS panel; fit the train-only scaler."""
import numpy as np
from dws_dataset import HERE,OUT,PANEL,V5,days,sha,check,read_json,save,ids,channels
import demand as dm
from dws_eval import switch,inputs
RUN=HERE/'runs/swin-v6'
CACHE=RUN/'frames'
def rolling(a,k):
    # Prior full days only, not the prediction day. No wrap at midnight.
    cs=np.cumsum(np.pad(a,((1,0),(0,0))),axis=0,dtype='d')
    ix=np.arange(96)
    return (cs[np.minimum(ix+k+1,96)]-cs[np.maximum(ix-k,0)]).astype('f')
def extra(day,slots):
    names=[]; parts=[]
    def put(name,val):
        names.append(name)
        parts.append(np.broadcast_to(val,(96,5000))[slots].astype('f'))
    source=[dm.fields(j) for j in range(1,day)]
    week=day>=5 and day<=6
    # Use the same fixed weekend assumptions as the frozen v5 history.
    def past(j,factor):
        a=np.stack([x[j] for x in source])
        a[4:]/=factor
        return a
    y=past(0,.82)
    traffic=past(1,.85)
    chg=past(2,.83)
    busy=past(11,.86)
    for name,a in [('kw',y),('flow',traffic),('charging',chg),('occupied',busy)]:
        valid=np.isfinite(a)
        num=valid.sum(0,dtype='f')
        total=np.nansum(a,axis=0)
        profile=dm.mean(a,(0,2))[:,None]
        norm=a/np.maximum(profile,0.01)
        normsum=np.nansum(norm,axis=0)
        gridmean=dm.mean(a,(0,1))
        for k in (1,4,12):
            denom=rolling(num,k).clip(1)
            value=rolling(total,k)/denom
            put(name+f'_mean_{k}',value)
            put(name+f'_profile_{k}',rolling(normsum,k)/denom*profile)
            put(name+f'_relative_{k}',value/(1+gridmean))
            put(name+f'_active_{k}',rolling((a>0).sum(0),k)/denom)
            if name=='kw':
                put(f'kw_rms_{k}',np.sqrt(rolling(np.nansum(a*a,axis=0),k).clip(0)/denom))
                put(f'kw_per_car_{k}',rolling(total,k)/(rolling(np.nansum(chg,axis=0),k)+1))
        put(name+'_grid_profile',dm.mean(norm,(0,1))*profile)
        put(name+'_shape',profile/np.mean(profile))
    for name,a in [('kw',y),('flow',traffic)]:
        p=dm.mean(a,(0,2))[:,None]
        q=dm.mean(a)
        cross=dm.mean(a*p,(0,1))
        avg=dm.mean(a,(0,1))
        slope=(cross-avg*p.mean())/max(1e-6,float(p.var()))
        fit=avg+slope*(p-p.mean())
        put(name+'_fit',fit)
        put(name+'_variance',np.sqrt(dm.mean((a-fit)**2,(0,1))))
        put(name+'_rel',q/(fit.clip(0)+1))
    # Input reliability and recent dynamics use strictly earlier frames, within split.
    first={2:2,3:2,4:2,5:5,6:5,7:7}[day]
    def lagseries(index):
        arr=dm.fields(day)[index]
        prev=dm.fields(day-1)[index][-8:] if day>first else np.full((8,5000),np.nan,'f')
        return np.concatenate([prev,arr[:-1]])
    for name,j in [('kw',0),('flow',1),('charging',2)]:
        a=lagseries(j)
        for k in (2,8):
            hist=np.stack([a[8-i:104-i] for i in range(1,k+1)])
            put(f'{name}_lag_{k}',dm.mean(hist))
            put(f'{name}_observed_{k}',np.isfinite(hist).mean(0))
    x,bad=dm.read(day)
    prev,prevbad=dm.read(day-1) if day>first else (None,None)
    for name,sl in [('power',slice(0,3)),('pile',slice(3,52)),('vehicle',slice(52,82))]:
        miss=np.isnan(x[:,:,sl]).all(-1)
        start=np.isnan(prev[-1:,:,sl]).all(-1) if prev is not None else np.ones((1,5000),bool)
        put(name+'_absent',np.concatenate([start,miss[:-1]]))
    put('dirty_lag',np.concatenate([prevbad[-1:] if prev is not None else np.ones((1,5000),bool),bad[:-1]]))
    b=np.stack(parts,-1)
    check(np.isfinite(b).all(),'non-finite v6 features')
    return np.log1p(b.clip(0)),names
def generate(day):
    switch(PANEL)
    x,city,y,slots=inputs(day)
    ext,names=extra(day,slots)
    charge=np.where(np.isfinite(y),dm.fields(day)[2][slots],np.nan)
    return np.concatenate([x,ext],-1),np.stack([y,charge],-1),city,slots,names
def prepare():
    RUN.mkdir(exist_ok=False)
    CACHE.mkdir()
    switch(PANEL)
    manifest=read_json(OUT/'manifest.json')
    for name,h in manifest['files'].items():
        if name.startswith('panel/') and '20260907' not in name:check(sha(OUT/name)==h,name)
    dd=read_json(OUT/'verified.json')
    n=0
    sums=sq=None
    for day in range(2,7):
        a,y,c,s,names=generate(day)
        if sums is None:sums=np.zeros(a.shape[-1]);sq=sums.copy()
        check(a.shape[1:]==(5000,230+len(names)),'shape')
        if day<=4:
            for i in range(0,len(a),6):
                z=a[i:i+6][np.isfinite(y[i:i+6,:,0])].astype('d')
                n+=len(z);sums+=z.sum(0);sq+=np.square(z).sum(0)
        np.save(CACHE/f'x{day}.npy',a)
        np.savez(CACHE/f'y{day}.npz',y=y,city=c,slots=s)
        print('ready',day,a.shape,np.isfinite(y[:,:,0]).sum(),flush=True)
        del a,y
    m=sums/n;std=np.maximum(.15,np.sqrt(np.maximum(0,(sq-n*m*m)/(n-1))))
    old=read_json(OUT/'train_normalization.json')
    check(n==dd['train']['valid'] and np.allclose(m[:230],old['mean']) and np.allclose(std[:230],old['sd']),'scaler')
    save(RUN/'features.json',dict(train_n=n,validation_n=dd['validation']['valid'],mean=m.tolist(),sd=std.tolist(),
        extras=names,channels=channels,train=days[1:4],validation=days[4:6],test=days[6:],
        hashes={p:sha(HERE/p) for p in ('network.py','spatial.py','demand.py','swin5.py','dws_eval.py','v6_data.py')}))
if __name__=='__main__':prepare()
