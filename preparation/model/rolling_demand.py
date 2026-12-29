"""Independent horizon-one comparison. Select blending weights only on Sep 5-6."""
import json
import numpy as np
import torch
from demand import OUT, DATA, build, truth, score, train, infer, read
from select_demand import balance, objective, digest, write


def lagged(prev, current):
    # current[-1] must never enter the feature set.
    x = np.concatenate((prev[-1:],current[:-1]),axis=0)
    return np.log1p(np.nan_to_num(x).clip(0))


def inputs(d):
    a,city = build(d,False)
    def cleaned(day):
        x, bad = read(day)
        return np.where(bad[:,:,None],np.nan,x)
    lag = lagged(cleaned(d-1),cleaned(d))
    X = np.concatenate([a,lag.reshape(len(a),82)],axis=1)
    return torch.tensor(X,device='cuda'),city


def candidates():
    if (OUT/'h1.json').exists():
        raise FileExistsError('Already selected')
    torch.set_float32_matmul_precision('high')
    features, cities = {}, {}
    for d in range(2,7):
        features[d], cities[d] = inputs(d)
        print(d,features[d].shape,flush=True)
    y = {d:torch.tensor(truth(d).flatten(),device='cuda') for d in (2,3,4)}
    obs = np.vstack([truth(d) for d in (5,6)])
    tags = []
    preds = []
    for seed,width in [(14,128),(52,192),(80,128)]:
        ck = train(features,y,4,seed,24,width)
        tag = f'lag-{seed}'
        tags.append(tag)
        torch.save(ck,OUT/f'{tag}.pt')
        preds.append(np.concatenate([infer(ck,features[d],d) for d in (5,6)],axis=1))
    city = np.vstack([cities[d] for d in (5,6)])
    p = balance(np.mean(preds,axis=0),city,'median',0)
    choice = json.loads((OUT/'selection.json').read_text())
    raw = np.mean([np.concatenate([np.load(OUT/f'{tag}-{d}.npz')['raw']
                                  for d in (5,6)],axis=1) for tag in choice['tags']],axis=0)
    prior = balance(raw,city,choice['method'],choice['weight_mean'])
    results = []
    for w in [0.,.1,.25,.5,.75,1.]:
        z = prior*(1-w)+p*w
        err = obs.astype('d')-z
        m = score(obs,z)
        results.append(dict(lag_weight=w,validation=m,objective=objective(m),
                            grid=np.nanquantile(err,[.05,.95]).tolist(),
                            city=np.quantile(np.nansum(err,axis=1),[.05,.95]).tolist()))
    best = min(results,key=lambda r:r['objective'])
    write('h1.json',dict(tags=tags,selected=best,candidates=results,
                         hashes={t:digest(OUT/f'{t}.pt') for t in tags}))
    print(best,flush=True)


def rolling_pick(cfg):
    # P4 must actually update from the latest 82-channel frame.
    return min((r for r in cfg['candidates'] if r['lag_weight']>0),
               key=lambda r:r['objective'])


def forecast():
    cfg = json.loads((OUT/'h1.json').read_text())
    w = rolling_pick(cfg)['lag_weight']
    prior = np.load(OUT/'blind.npy')
    if w==0:
        return prior
    torch.set_float32_matmul_precision('high')
    features,city = inputs(7)
    raw = []
    for t in cfg['tags']:
        path = OUT/f'{t}.pt'
        assert digest(path)==cfg['hashes'][t]
        raw.append(infer(torch.load(path,map_location='cpu',weights_only=True),features,7))
    return (1-w)*prior + w*balance(np.mean(raw,axis=0),city,'median',0)


if __name__=='__main__':
    candidates()
