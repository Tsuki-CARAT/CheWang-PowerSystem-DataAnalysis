"""Choose on validation data, then seal day-ahead predictions without test-day reads."""
from datetime import datetime, timezone
import hashlib
import json
import numpy as np
import torch
from demand import HERE, OUT, DATA, build, infer, truth, score


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def balance(raw,city,method,weight):
    # Reconcile across all 5,000 grids. Never use the label mask to set totals.
    mu = raw[0]
    if method=='quantile':
        q = np.sort(raw[1:],axis=0)
        s = q.mean(axis=2,keepdims=True)
        p = q[0].copy()
        for j in range(3):
            frac = ((city-s[j])/(s[j+1]-s[j]).clip(.0001)).clip(0,1)
            p += frac*(q[j+1]-q[j])
    elif method=='median':
        p = raw[1]
    else:
        raise ValueError(method)
    norm = lambda z: z*(city/z.mean(1,keepdims=True).clip(.001))
    return norm(p)*(1-weight)+norm(mu)*weight


def roll(p,actual,window,gain):
    # Each row of the correction uses completed slots [t-window,t).
    if not gain:
        return p.copy()
    valid = np.isfinite(actual)
    err = np.where(valid,actual-p,0)
    def prior(a):
        cs = np.concatenate([np.zeros_like(a[:1]),np.cumsum(a,0,dtype='d')],axis=0)
        return cs[:-1]-cs[np.maximum(0,np.arange(len(a))-window)]
    offset = prior(err)/prior(valid).clip(1)
    return np.maximum(p+gain*offset,0).astype('f')


def objective(m):
    # Both grid metrics have the same denominator for every candidate.
    return m['WAPE'] + .012*m['RMSE'] + .2*m['city_WAPE']


def write(name,data):
    (OUT/name).write_text(json.dumps(data,indent=2,allow_nan=False),encoding='utf8')


def select():
    if (OUT/'selection.json').exists():
        raise FileExistsError('Selection already frozen')
    tags = list(json.loads((OUT/'training.json').read_text()))
    groups = {k:[k] for k in tags}
    groups.update({name:[k for k in tags if k.startswith(name)] for name in ('extended','compact')})
    groups['all'] = tags
    y = np.vstack([truth(d) for d in (5,6)])
    cache = {}
    for tag in tags:
        pair = [np.load(OUT/f'{tag}-{d}.npz') for d in (5,6)]
        cache[tag] = np.concatenate([z['raw'] for z in pair],axis=1)
        city = np.vstack([z['city'] for z in pair])
    results = []
    best = np.inf
    for name,group in groups.items():
        raw = np.mean([cache[t] for t in group],axis=0)
        for method in ('quantile','median'):
            for w in (0.,.2,.4,.6,.8,1.):
                p = balance(raw,city,method,w)
                metrics = score(y,p)
                val = objective(metrics)
                row = dict(name=name,tags=group,method=method,weight_mean=w,
                           objective=val,metrics=metrics)
                results.append(row)
                if val<best:
                    best, pick, pred = val,row,p
    write('leaderboard.json',sorted(results,key=lambda r:r['objective']))
    roll_results = []
    for window in (1,4,16,48):
        for gain in (0.,.01,.03,.05,.1,.2,.4):
            r = np.vstack([roll(a,b,window,gain) for a,b in
                           zip(np.split(pred,2),np.split(y,2))])
            metrics = score(y,r)
            roll_results.append(dict(window=window,gain=gain,objective=objective(metrics),
                                     metrics=metrics))
    chosen = min(roll_results,key=lambda r:r['objective'])
    write('rolling_validation.json',roll_results)
    pick['rolling'] = chosen
    print(json.dumps(pick,indent=2))
    replay = np.vstack([roll(a,b,chosen['window'],chosen['gain']) for a,b in
                        zip(np.split(pred,2),np.split(y,2))])
    for name,p in [('blind',pred),('rolling',replay)]:
        error = y.astype('d')-p
        pick[name+'_band'] = dict(grid=np.nanquantile(error,[.05,.95]).tolist(),
                                  city=np.quantile(np.nansum(error,1),[.05,.95]).tolist())
    write('selection.json',pick)


def predict(d,device='cuda'):
    choice = json.loads((OUT/'selection.json').read_text())
    raw = []
    for extended in (False,True):
        group = [t for t in choice['tags'] if t.startswith('extended')==extended]
        if not group:
            continue
        a, city = build(d,extended)
        x = torch.tensor(a,device=device)
        for tag in group:
            ck = torch.load(OUT/f'{tag}.pt',map_location='cpu',weights_only=True)
            assert ck['last']==4 and ck['extended']==extended
            raw.append(infer(ck,x,d))
    return balance(np.mean(raw,axis=0),city,choice['method'],choice['weight_mean'])


def freeze():
    if (OUT/'blind.npy').exists():
        raise FileExistsError('Already issued')
    torch.set_float32_matmul_precision('high')
    p = predict(7)
    assert p.shape==(96,5000) and np.isfinite(p).all() and p.min()>=0
    np.save(OUT/'blind.npy',p)
    grid_ids = json.loads((DATA/'panel.json').read_text(encoding='utf8'))['ids']
    write('grid_id.json',grid_ids)
    names = ['blind.npy','selection.json','grid_id.json','training.json']
    names += [t+'.pt' for t in json.loads((OUT/'selection.json').read_text())['tags']]
    write('issued.json',dict(created=datetime.now(timezone.utc).isoformat(),
                             cutoff='2026-09-06 23:45',test='2026-09-07',
                             hashes={name:digest(OUT/name) for name in names},
                             sources={name:digest(HERE/name) for name in
                                      ('demand.py','train_demand.py','select_demand.py')}))


if __name__=='__main__':
    select()
    freeze()
