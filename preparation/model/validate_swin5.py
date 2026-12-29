"""Measure lead-specific errors and warning precision/recall on observed proxies."""
import json
import numpy as np
import torch
from serve_swin5 import SwinService, previous, RUN
from demand import truth,fields,score


def counts(actual,pred,threshold):
    valid = np.isfinite(actual)
    observed = valid & (actual>threshold)
    forecast = valid & (pred>threshold)
    tp = int((observed&forecast).sum())
    n,f = int(observed.sum()),int(forecast.sum())
    return dict(observed=n,predicted=f,hits=tp,precision=tp/f if f else None,
                recall=tp/n if n else None)


def main():
    torch.set_float32_matmul_precision('high')
    model = SwinService('cuda' if torch.cuda.is_available() else 'cpu')
    pred = np.full((4,96,5000),np.nan,dtype='f')
    cars = np.full_like(pred,np.nan)
    for start in range(0,93,12):
        slots = np.arange(start,min(start+12,93))
        for j,(v,n) in enumerate(model.steps(slots,previous(slots))):
            pred[j,slots+j],cars[j,slots+j] = v,n
    for i in (93,94,95):
        slots = np.array([i])
        for j,(v,n) in enumerate(model.steps(slots,previous(slots),96-i)):
            pred[j,i+j],cars[j,i+j] = v[0],n[0]
    with np.load(RUN/'forecast.npz') as z:
        diff = np.abs(z['pred']-pred[0])
        if diff.mean()>.1:
            raise ValueError('Replay does not agree with frozen evaluation')
    cap = np.array(model.info['capacity'])
    plugs = np.array(model.info['pile_count'])
    y,vehicle = truth(7),fields(7)[2]
    result = dict(version='cpw-swin-v5',device=model.device,
                  replay_mae=float(diff.mean()),replay_max=float(diff.max()),leads=[])
    for j in range(4):
        p,c = pred[j,j:],cars[j,j:]
        result['leads'].append(dict(minutes=(j+1)*15,slots=len(p),load=score(y[j:],p),
            cars=score(vehicle[j:],c),overload=counts(y[j:],p,.9*cap),
            queue=counts(vehicle[j:],c,.8*plugs),queue_95=counts(vehicle[j:],c,.95*plugs)))
    body = json.dumps(result,indent=2,allow_nan=False)
    (RUN/'warning_metrics.json').write_text(body)
    np.savez_compressed(RUN/'warnings.npz',load=pred,cars=cars)
    print(body)


if __name__=='__main__':
    main()
