"""Score previously issued day-ahead results and an independent P4 replay."""
from datetime import datetime, timezone
import csv
import json
import numpy as np
from demand import DATA, HERE, OUT, truth, score, mean, read, fields
from select_demand import digest, write
from rolling_demand import forecast, rolling_pick


def evaluate(y,p,baseline,old):
    fault = (np.arange(96)>=68)&(np.arange(96)<80)
    ok = np.isfinite(y)
    common = old['scored']
    assert np.all(ok[common]) and np.array_equal(y[common],old['actual'][common])
    # Keep original slot grouping for paired city sums.
    cy = np.where(common,y,np.nan)
    m = score(y,p)
    b = score(y,baseline)
    return dict(model=m,grid_slot_mean=b,relative_gain=1-m['WAPE']/b['WAPE'],
                fault=score(y[fault],p[fault]),outside_fault=score(y[~fault],p[~fault]),
                common_v3=score(cy,p),previous_v3=score(cy,np.where(common,old['pred'],0)),
                at_1800=dict(n=int(ok[72].sum()),actual_kw=float(np.nansum(y[72])),
                             pred_kw=float(p[72,ok[72]].sum(dtype='d')),
                             full_kw=float(p[72].sum(dtype='d'))))


def series(path,y,p,baseline,band):
    with path.open('w',newline='',encoding='utf8') as f:
        w = csv.writer(f)
        w.writerow(['target_slot','p96','n_scored','n_predicted','pred_kw','actual_kw',
                    'lower_kw','upper_kw','fault','WAPE','MAE','RMSE','baseline_kw','full_kw'])
        for i,ok in enumerate(np.isfinite(y)):
            s = p[i,ok].sum(dtype='d')
            m = score(y[i:i+1],p[i:i+1])
            w.writerow([i+1,f'{i//4:02}:{i%4*15:02}',m['n'],len(ok),s,
                        y[i,ok].sum(dtype='d'),*[max(0,s+v) for v in band],
                        int(68<=i<80),m['WAPE'],m['MAE'],m['RMSE'],
                        baseline[i,ok].sum(dtype='d'),p[i].sum(dtype='d')])


def main():
    if (OUT/'metrics.json').exists():
        raise FileExistsError('Already scored')
    issued = json.loads((OUT/'issued.json').read_text())
    for folder,k in ((OUT,'hashes'),(HERE,'sources')):
        for name,h in issued[k].items():
            assert digest(folder/name)==h,name
    blind = np.load(OUT/'blind.npy')
    pick = json.loads((OUT/'selection.json').read_text())
    h1 = rolling_pick(json.loads((OUT/'h1.json').read_text()))
    p = forecast()
    ids = np.array(json.loads((OUT/'grid_id.json').read_text()))
    meta = json.loads((DATA/'panel.json').read_text(encoding='utf8'))
    assert ids.tolist()==meta['ids']
    train = np.stack([truth(d) for d in (2,3,4)])
    base = np.where(np.isfinite(train).any(0),mean(train),np.nanmean(train))
    y = truth(7)
    ok = np.isfinite(y)
    with np.load(OUT.parent/'spatial-v3'/'forecast.npz') as old:
        assert np.array_equal(old['grid_id'],ids)
        results = evaluate(y,p,base,old)
        day = evaluate(y,blind,base,old)
    params = json.loads((OUT/'training.json').read_text())
    stamp = max((OUT/(tag+'.pt')).stat().st_mtime for tag in list(params)+
                json.loads((OUT/'h1.json').read_text())['tags'])
    report = dict(date='2026-09-07',model_version='cpw-demand-v4',
                  trained_at=datetime.fromtimestamp(stamp,timezone.utc).isoformat(),
                  evaluated_at=datetime.now(timezone.utc).isoformat(),feature_schema='panel-v2/82',
                  horizon=1,placeholder=False,expected=y.size,available=int(np.isfinite(p).sum()),
                  train_n=int(np.isfinite(train).sum()),scored=int(ok.sum()),only_prediction=int((~ok).sum()),
                  blind=dict(**day,validation=pick['metrics'],error_band=pick['blind_band']),
                  validation=h1['validation'],lag_weight=h1['lag_weight'],
                  error_band=dict(method='validation actual - prediction P05/P95',
                                  grid=h1['grid'],city=h1['city']),**results)
    for name,z,band,section in [('series',p,h1,report),
                               ('blind_series',blind,pick['blind_band'],report['blind'])]:
        series(OUT/(name+'.csv'),y,z,base,band['city'])
        lo,hi = [np.maximum(z+offset,0) for offset in band['grid']]
        section['interval_coverage'] = float(((y[ok]>=lo[ok])&(y[ok]<=hi[ok])).mean())
    raw,bad = read(7)
    prev,pbad = read(6)
    missing = np.vstack([np.isnan(prev[-1:]).mean(2),np.isnan(raw[:-1]).mean(2)]).astype('f')
    missing[np.vstack([pbad[-1:],bad[:-1]])] = 1.
    # Separate demand proxy for queue warnings. No test observations.
    cars = mean(np.stack([fields(d)[2] for d in (1,2,3,4)]))
    lower,upper = [np.maximum(p+offset,0) for offset in h1['grid']]
    np.savez_compressed(OUT/'forecast.npz',grid_id=ids,actual=y,pred=p,blind=blind,
                        baseline=base,lower=lower,upper=upper,scored=ok,dirty=bad,
                        charging_vehicle=cars,missing_rate=missing)
    write('metrics.json',report)
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    main()
