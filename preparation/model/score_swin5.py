"""Single frozen v5 evaluation. No v4 predictions in the model or calibration."""
import json
from datetime import datetime,timezone
import hashlib
import numpy as np
import torch
from swin5 import RUN,HERE,load_model,batch,normalize,predict,calibrated,truth,score,read
from demand import mean
from score_demand import evaluate,series


def main():
    if (RUN/'metrics.json').exists():
        raise FileExistsError('Already scored')
    torch.set_float32_matmul_precision('high')
    cfg = json.loads((RUN/'config.json').read_text())
    pick = json.loads((RUN/'selected.json').read_text())
    for name,h in cfg['hashes'].items():
        assert hashlib.sha256((HERE/name).read_bytes()).hexdigest()==h
    assert hashlib.sha256((RUN/'best.pt').read_bytes()).hexdigest()==pick['sha256']
    net,ck = load_model()
    assert ck['epoch']==pick['epoch']
    a,city = batch(7)
    x = normalize(torch.tensor(a,device='cuda'),ck['mu'].cuda(),ck['sd'].cuda())
    raw = predict(net,x)
    pred = calibrated(raw,city,pick['weight'],pick['power'])
    assert pred.shape==(96,5000) and np.isfinite(raw).all() and pred.min()>=0
    np.save(RUN/'issued.npy',pred)
    obs = truth(7)
    train = np.stack([truth(i) for i in (2,3,4)])
    base = np.where(np.isfinite(train).any(0),mean(train),np.nanmean(train))
    ids = np.array(ck['ids'])
    with np.load(RUN.parent/'spatial-v3/forecast.npz') as old:
        assert np.array_equal(ids,old['grid_id'])
        r = evaluate(obs,pred,base,old)
    with np.load(RUN.parent/'demand-v4/forecast.npz') as other:
        assert np.array_equal(ids,other['grid_id'])
        assert np.array_equal(obs,other['actual'],equal_nan=True)
        r['v4'] = score(obs,other['pred'])
    lo,hi = [np.maximum(0,pred+offset) for offset in pick['grid']]
    ok = np.isfinite(obs)
    r.update(model_version='cpw-swin-v5',date='2026-09-07',horizon=1,placeholder=False,
             trained_at=ck['trained_at'],evaluated_at=datetime.now(timezone.utc).isoformat(),
             train_n=cfg['n_train'],best_epoch=ck['epoch'],expected=pred.size,available=pred.size,
             scored=int(ok.sum()),only_prediction=int((~ok).sum()),feature_schema='panel-v2/82',
             validation=pick['metrics'],error_band=dict(method='validation actual - pred P05/P95',
             grid=pick['grid'],city=pick['city']),interval_coverage=float(((obs[ok]>=lo[ok])&(obs[ok]<=hi[ok])).mean()))
    series(RUN/'series.csv',obs,pred,base,pick['city'])
    np.savez_compressed(RUN/'forecast.npz',grid_id=ids,pred=pred,actual=obs,scored=ok,dirty=read(7)[1],
                        baseline=base,lower=lo,upper=hi,charging_vehicle=raw[...,2],missing_rate=a[...,82])
    body = json.dumps(r,indent=2,allow_nan=False)
    (RUN/'metrics.json').write_text(body)
    print(body)


if __name__=='__main__':
    main()
