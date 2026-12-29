"""Day-ahead charging demand. Only load files strictly before the issue date."""
from pathlib import Path
import json
import csv
import numpy as np
import torch
from torch import nn

HERE = Path(__file__).resolve().parent
DATA = HERE/'runs'/'panel-v2'
OUT = HERE/'runs'/'demand-v4'


def read(d):
    x = np.load(DATA/f'2026090{d}.npy', mmap_mode='r')
    dirty = np.load(DATA/f'2026090{d}-dirty.npy')
    return x, dirty


def truth(d):
    x, bad = read(d)
    return np.where(bad, np.nan, x[:,:,0])


def mean(x, axis=0):
    n = np.isfinite(x).sum(axis, dtype='f')
    return np.nansum(x, axis=axis) / n.clip(1)


def fields(d):
    x, bad = read(d)
    y = np.where(bad, np.nan, x[:,:,0])
    vehicles = x[:,:,52::5].copy()
    # Absent categories contribute zero only when the vehicle side reported.
    ok = np.isfinite(vehicles).any(2)
    def cars(a):
        return np.where(ok, np.nansum(a, axis=-1), np.nan)
    features = [y, cars(vehicles), cars(x[:,:,55::5]), cars(x[:,:,53::5]),
                cars(x[:,:,54::5])]
    features += [np.where(ok,np.nan_to_num(v),np.nan) for v in vehicles.transpose(2,0,1)]
    occupied = x[:,:,4:51:4]
    features += [np.where(bad,np.nan,a) for a in
                 [occupied.sum(2), occupied[:,:,4], occupied[:,:,:4].sum(2),
                  occupied[:,:,5:].sum(2),x[:,:,2]]]
    return features


def static():
    meta = json.loads((DATA/'panel.json').read_text(encoding='utf8'))
    ids = {g:i for i,g in enumerate(meta['ids'])}
    types = [k[6:-2] for k in meta['channels'][3:51:4]]
    counts = np.zeros((12,len(ids)),dtype='f')
    with (HERE.parents[1]/'01-数据/dim/grid_pile_profile.csv').open(encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            counts[types.index(r['pile_type']),ids[r['grid_id']]] += int(r['pile_cnt'])
    assert np.all(counts.sum(0)==meta['pile_count'])
    return counts


def build(target, extended=True):
    if target not in range(2,8):
        raise ValueError('Outside course week')
    data = [fields(d) for d in range(1,target)]
    # Normalize historical weekend observations to a weekday level.
    # Validation forecasts use a fixed scenario for Saturday and Sunday.
    weekend = target in (5,6)
    factors = np.array([.82,.85,.83,.85,.85]+[.85]*6+[.86,.88,.75,.8,1.],dtype='f')
    def series(j):
        a = np.stack([row[j] for row in data])
        a[4:] /= factors[j]
        return a
    loads = series(0)
    traffic = series(1)
    y = mean(loads)
    f = mean(traffic)
    counts = static()
    ac = counts[4]
    total = counts.sum(0)
    slow = ac + counts[0] + counts[5]
    slot = np.arange(96)[:,None]
    night = (slot < 24) | (slot >= 92)
    city = np.nanmedian(np.nanmean(loads[:4],axis=2),axis=0)[:,None]
    gf = mean(traffic,(0,1))
    gy = mean(loads,(0,1))
    cf = mean(traffic,(0,2))[:,None]
    expected = gf * cf / gf.mean()
    trend = gy * city / gy.mean()
    features = [night, slot, np.sin(slot*2*np.pi/96)+1, np.cos(slot*2*np.pi/96)+1,
                city, cf, total, ac, slow, counts[:4].sum(0), *counts[:4], *counts[5:9],
                gf, gy, gy/(gf+1), expected, trend, f, y,
                f/(1+expected), y/(1+trend), y/(1+f), f/(1+ac), f/(1+slow), f/total,
                gy/(1+ac), gf/total, mean(loads[:,24:92],(0,1)),mean(loads[:,:24],(0,1)),
                np.isfinite(loads).sum(0),np.isfinite(traffic).sum(0)]
    for j in range(len(factors)):
        a = series(j)
        avg = mean(a)
        if j>=2:
            features.append(avg)
        if j<=2 or 5<=j<=10:
            positive = np.where(a>0,a,np.nan)
            features.extend([mean(positive),np.nan_to_num(a).max(0),
                             mean(np.where(np.isfinite(a),a>0,np.nan))])
        if j in (0,1,2,7,11):
            features.extend([np.sqrt(mean((a-avg)**2)),mean(a,(0,1)),avg/(1+ac)])
        if 5<=j<=10:
            features.append(mean(a,(0,1))/(gf+1))
    if extended:
        # Operational pile counts, as distinct from nameplate counts.
        observed = np.nan_to_num(read(1)[0][:,:,3:51:4]).max(0).T
        active = np.where(observed.sum(0)>0,observed,counts)
        features.extend([*active[:9],active.sum(0),f/(1+active[4])])
        # Grid-specific response in three operating regimes.
        for lo,hi in [(0,10),(10,27),(27,100)]:
            k = ((city>=lo)&(city<hi)).ravel()
            a = loads[:,k]
            features += [mean(a,(0,1)),mean(a**2,(0,1))**.5,
                         mean(traffic[:,k],(0,1)), mean(series(11)[:,k],(0,1))]
        for j in (0,1,2,7,11,13,14):
            a = series(j)
            base = mean(a,(0,1))
            features.extend([base,mean(a)/(1+base),np.nan_to_num(a).max((0,1))])
        features.extend([mean(series(2))/(1+f), mean(series(11))/(1+f),
                         mean(series(2))/(1+active[4]),f/(1+gf)])
    X = np.stack(np.broadcast_arrays(*features),axis=-1).astype('f')
    assert np.isfinite(X).all()
    return np.log1p(X.clip(0)).reshape(y.size,-1), city * (.82 if weekend else 1)


def network(n, width=128):
    return nn.Sequential(nn.Linear(n,width), nn.SiLU(), nn.Linear(width,width),
                         nn.SiLU(),nn.Linear(width,64),nn.SiLU(),nn.Linear(64,5))


def output(net, x):
    return torch.exp(net(x).float().clamp(-5,7))


def train(features, labels, last, seed, epochs=16, width=128):
    torch.manual_seed(seed)
    X = torch.cat([features[d] for d in range(2,last+1)])
    y = torch.cat([labels[d] for d in range(2,last+1)])
    keep = y.isfinite()
    X, y = X[keep], y[keep]
    mu, sd = X.mean(0), X.std(0).clamp_min(.15)
    X = ((X-mu)/sd).clamp(-6,6)
    net = network(X.shape[1],width).cuda()
    opt = torch.optim.AdamW(net.parameters(),lr=.003,fused=True)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt,epochs,eta_min=.00012)
    tilt = torch.tensor([0.,.1,.2,.4],device='cuda')
    for epoch in range(epochs):
        for ids in torch.randperm(len(y),device='cuda').split(8192):
            out = output(net,X[ids])
            pred = out[:,0]
            actual = y[ids]
            # Detached scale weights the conditional mean loss without changing
            # its optimum. The second output targets a smoothed median.
            residual = actual[:,None]-out[:,1:]
            loss = ((pred-actual).square()/(pred.detach()+5)).mean() + 2*(
                (residual.square()+.09).sqrt()+residual*tilt).mean()
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(),5.)
            opt.step()
        sched.step()
        if epoch in (2,7,epochs-1):
            print('seed',seed,'epoch',epoch+1,'batch loss',round(loss.item(),4),flush=True)
    return dict(net=net.cpu().state_dict(),mu=mu.cpu(),sd=sd.cpu(),width=width,
                n=int(len(y)),seed=seed,epochs=epochs,last=last)


@torch.no_grad()
def infer(ck, x, d):
    net = network(x.shape[1],ck['width'])
    net.load_state_dict(ck['net'])
    net.to(x.device).eval()
    z = ((x-ck['mu'].to(x.device))/ck['sd'].to(x.device)).clamp(-6,6)
    raw = torch.cat([output(net,b) for b in z.split(32768)]).cpu().numpy()
    return raw.T.reshape(5,96,-1) * (.82 if d in (5,6) else 1.)


def score(y,p):
    ok = np.isfinite(y)
    assert np.isfinite(p).all() and p.shape==y.shape and p.min()>=0
    e = np.where(ok,p.astype('d')-y,0)
    denom = np.nansum(abs(y),dtype='d')
    return dict(n=int(ok.sum()), WAPE=float(abs(e).sum()/denom),
                MAE=float(abs(e[ok]).mean()), RMSE=float(np.sqrt((e[ok]**2).mean())),
                city_WAPE=float(abs(e.sum(-1)).sum()/denom))


def reconcile(raw,city,w):
    p = raw[0]*(1-w)+raw[1]*w
    return p*(city/p.mean(1,keepdims=True))


def pilot():
    torch.set_float32_matmul_precision('high')
    xx, yy = {}, {}
    for d in range(2,7):
        a, city = build(d)
        xx[d] = torch.as_tensor(a,device='cuda')
        yy[d] = torch.as_tensor(truth(d).flatten(),device='cuda')
        print('built',d,a.shape,flush=True)
        if d==4:
            ck = train(xx,yy,3,23)
        if d>=4:
            raw = infer(ck,xx[d],d)
            for w in [0,.5,1]:
                print(d,w,score(truth(d),reconcile(raw,city,w)),flush=True)
            print('median',score(truth(d),raw[1]),flush=True)


if __name__=='__main__':
    pilot()
