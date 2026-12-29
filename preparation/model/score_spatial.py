"""One held-out evaluation, including coverage, disjoint fault slices and a city series."""
import csv
import json
from datetime import datetime, timezone
import numpy as np
import torch
from spatial import SpatialFusion
from windows import RUN, HERE, prepare, forecast, TRAIN, VAL, TEST


def metrics(y,p):
    y,p = np.asarray(y,float),np.asarray(p,float)
    if not len(y) or not np.isfinite(y).all() or not np.isfinite(p).all():
        raise ValueError('Invalid evaluation population')
    e = p-y
    return dict(n=len(y),WAPE=float(abs(e).sum()/abs(y).sum()) if abs(y).sum() else None,
                MAE=float(abs(e).mean()),RMSE=float(np.sqrt(np.mean(e**2))))


def fit_baseline(data):
    train = np.where(data['valid'][TRAIN],data['actual'][TRAIN],np.nan).reshape(3,96,-1)
    n = np.isfinite(train).sum(0)
    return np.divide(np.nansum(train,axis=0,dtype='float64'),n,
                     out=np.full(n.shape,np.nanmean(train,dtype='float64')),where=n>0)


def calibrate(y,p,valid):
    # Signed actual minus prediction. Add both quantiles to the point estimate.
    residual = y[valid].astype(float)-p[valid]
    city = np.where(valid,y.astype(float)-p,0).sum(axis=1)
    return dict(method='actual - pred, validation q05/q95',n=int(valid.sum()),
                grid=np.quantile(residual,[.05,.95]).tolist(),
                city=np.quantile(city,[.05,.95]).tolist())


def main():
    done = json.loads((RUN/'finished.json').read_text())
    if (RUN/'metrics.json').exists():
        raise SystemExit('A final evaluation already exists in this run')
    ck = torch.load(RUN/'best.pt',map_location='cpu',weights_only=True)
    assert ck['epoch']==done['best_epoch']
    meta = ck['meta']
    d = prepare(7,stats=meta['stats'],device='cuda')
    net = SpatialFusion(d['regions'],96)
    net.load_state_dict(ck['net'])
    net.cuda().eval()
    assert meta['channels']==d['meta']['channels']
    baseline = fit_baseline(d)
    val = forecast(net,d,VAL)
    band = calibrate(d['actual'][VAL],val,d['valid'][VAL])
    (RUN/'calibration.json').write_text(json.dumps(band,indent=2))
    full = forecast(net,d,TEST,full=True)
    pred = full[:,:,0]
    y = d['actual'][TEST]
    ok = d['valid'][TEST]
    fault = (np.arange(1,97)[:,None]>=69)&(np.arange(1,97)[:,None]<=80)
    low,high = [np.maximum(pred+offset,0) for offset in band['grid']]
    def score(mask):
        return dict(model=metrics(y[mask],pred[mask]),grid_slot_mean=metrics(y[mask],baseline[mask]))
    report = dict(model_version=meta['model_version'],placeholder=False,trained_at=ck['trained_at'],
                  evaluated_at=datetime.now(timezone.utc).isoformat(),feature_schema=meta['feature_schema'],
                  best_epoch=ck['epoch'],train_n=meta['n_train'],grid_count=len(d['meta']['ids']),
                  date='2026-09-07',horizon=1,expected=y.size,available=int(np.isfinite(pred).sum()),
                  valid_label=int(np.isfinite(y).sum()),scored=int(ok.sum()),
                  error_band=band,validation=metrics(d['actual'][VAL][d['valid'][VAL]],val[d['valid'][VAL]]),
                  **score(ok),fault=score(ok&fault),outside_fault=score(ok&~fault),
                  including_dirty_targets=score(np.isfinite(pred)&np.isfinite(y)),
                  interval_coverage=float(((y[ok]>=low[ok])&(y[ok]<=high[ok])).mean()))
    report['relative_gain'] = 1-report['model']['WAPE']/report['grid_slot_mean']['WAPE']
    vehicle_ids = np.arange(55,82,5)
    mu,sig = [np.array(meta['stats'][k])[vehicle_ids] for k in ('mean','std')]
    cars = np.maximum(0,full[:,:,vehicle_ids]*sig+mu).sum(-1)
    np.savez_compressed(RUN/'forecast.npz',grid_id=np.array(d['meta']['ids']),actual=y,pred=pred,
                        lower=low,upper=high,baseline=baseline,scored=ok,dirty=d['dirty'][TEST],
                        charging_vehicle=cars,missing_rate=d['missing'][TEST])
    with (RUN/'series.csv').open('w',newline='',encoding='utf8') as f:
        writer = csv.writer(f)
        writer.writerow(['target_slot','p96','n_scored','n_predicted','pred_kw','actual_kw',
                         'lower_kw','upper_kw','fault','WAPE','MAE','RMSE'])
        for i,m in enumerate(ok):
            p = float(pred[i,m].sum(dtype='float64'))
            actual = float(y[i,m].sum(dtype='float64'))
            measures = metrics(y[i,m],pred[i,m])
            writer.writerow([i+1,f'{i//4:02}:{i%4*15:02}',int(m.sum()),int(np.isfinite(pred[i]).sum()),
                             p,actual,*[max(0,p+q) for q in band['city']],int(fault[i,0]),
                             measures['WAPE'],measures['MAE'],measures['RMSE']])
    results = json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)
    (RUN/'metrics.json').write_text(results,encoding='utf8')
    print(results)


if __name__=='__main__':
    main()
