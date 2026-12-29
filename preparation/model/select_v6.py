"""Lock one checkpoint and calibration on validation data only."""
import csv,json,itertools
from datetime import datetime,timezone
import numpy as np
from v6_data import RUN,HERE,OUT,check,sha,save,read_json
from swin5 import rank,calibrated,score

SOURCES={'context':'train_v6.py','peak':'train_v6.py','smooth':'train_v6_smooth.py'}
def main():
    check(not (RUN/'selection.json').exists(),'already locked')
    stats=read_json(RUN/'features.json')
    files=list(stats['hashes'])+['select_v6.py','dws_dataset.py']+list(set(SOURCES.values()))
    hashes={f:sha(HERE/f) for f in sorted(files)}
    check(all(hashes[f]==h for f,h in stats['hashes'].items()),'feature source')
    with np.load(OUT/'validation.npz') as z:
        y=z['charge_load_kw'];slots=z['target_time_idx']%96
    check(y.shape==(191,5000) and np.isfinite(y).sum()==stats['validation_n'],'labels')
    trials=[];results={}
    for name,source in SOURCES.items():
        folder=RUN/name
        cfg=read_json(folder/'config.json')
        log=[json.loads(t) for t in (folder/'progress.jsonl').read_text().splitlines()]
        last=log[-1]
        check(cfg['source_hash']==hashes[source] and cfg['stats_hash']==sha(RUN/'features.json'),name)
        check(last['stage']=='complete' and last['sha256']==sha(folder/'best.pt'),name)
        check(last['best']==min((t for t in log if 'epoch' in t),key=lambda t:rank(t['val']))['epoch'],'epoch')
        with np.load(folder/'validation.npz') as z:
            raw,off,c=z['raw'],z['ablated'],z['city']
            check(np.array_equal(y,z['obs'],equal_nan=True) and raw.shape==off.shape==(191,5000,3),'validation keys')
        group=[]
        for w,p in itertools.product([0,.05,.1,.2,.35,.5,.75,1.],[.65,.85,1.,1.15,1.3,1.5]):
            m=score(y,calibrated(raw,c,w,p))
            group.append(dict(name=name,epoch=last['best'],weight=w,power=p,objective=rank(m),**m))
        trials.extend(group)
        b=min(group,key=lambda d:d['objective'])
        args=c,b['weight'],b['power']
        pred=calibrated(raw,*args)
        win=(slots>=68)&(slots<80)
        results[name]=dict(best=b,sha256=last['sha256'],validation_sha=sha(folder/'validation.npz'),
            no_context=score(y,calibrated(off,*args)),high_load=score(np.where(y>=75,y,np.nan),pred),
            evening=score(y[win],pred[win]),residual=np.nanquantile(y.astype('d')-pred,[.05,.95]).tolist())
        print(name,results[name],flush=True)
    with (RUN/'trials.csv').open('x',encoding='utf8',newline='') as f:
        wr=csv.DictWriter(f,fieldnames=trials[0].keys());wr.writeheader();wr.writerows(trials)
    winner=min(trials,key=lambda d:d['objective'])
    pick=results[winner['name']]
    save(RUN/'selection.json',dict(at=datetime.now(timezone.utc).isoformat(),hashes=hashes,
         stats_sha=sha(RUN/'features.json'),trial_sha=sha(RUN/'trials.csv'),trials=len(trials),
         rule='WAPE + .012 * RMSE + .2 * city_WAPE',candidates=results,selected=winner,
         weight_file=winner['name']+'/best.pt',sha256=pick['sha256'],residual=pick['residual']))
    print('LOCKED',winner)
if __name__=='__main__':main()