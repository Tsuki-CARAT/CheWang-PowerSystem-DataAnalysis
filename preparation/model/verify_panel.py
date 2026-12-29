"""Independent local checks against raw ODS, the saved panel and the training config."""
import csv
import json
import numpy as np
from windows import DATA, RUN, HERE, prepare
from pathlib import Path


def verify():
    cfg = json.loads((RUN/'config.json').read_text(encoding='utf8'))
    p = prepare(6)
    np.testing.assert_allclose(cfg['stats']['mean'],p['stats']['mean'])
    np.testing.assert_allclose(cfg['stats']['std'],p['stats']['std'])
    assert p['stats']['fit_split']=='train'
    acc = []
    days = p['meta']['days']
    ids = p['meta']['ids']
    assert len(ids)==len(set(ids))==5000
    assert sum(r['bad_id'] for r in days)==14457
    assert days[-1]['vehicle_duplicate']==2079
    assert days[-1]['negative_power']==23
    assert sum(r['mismatch']+r['imbalance'] for r in days)==0
    assert len(cfg['channels'])==82 and cfg['channels']==p['meta']['channels']
    prev = None
    for i,row in enumerate(days):
        dt = row['date']
        x = np.load(DATA/f'{dt}.npy',mmap_mode='r')
        assert x.shape==(96,5000,82)
        with np.load(DATA/f'quality-{dt}.npz') as q:
            bad = q['dirty']
            absent = q['missing_pile']
            assert np.isnan(x[absent]).all()
            assert (q['missing_15min']==(absent|q['missing_power']|q['missing_vehicle'])).all()
            assert q['missing_15min'].sum()==row['missing_15min']
            usable = (~q['missing_15min']) & ~bad
        with np.load(DATA/f'dwd_pile_long-{dt}.npz') as z:
            assert len(z['type_index'])==row['pile_rows']*12
            assert (z['type_index'].reshape(-1,12)==np.arange(12)).all()
            assert np.array_equal(z['pile_total'],z['pile_occupied']+z['pile_free'])
            power = z['pile_power'].reshape(-1,12)
            assert (power<0).any(1).sum()==row['negative_pile']
            n_negative = int((power<0).sum())
            if i==6:
                assert n_negative==59
        target = np.isfinite(x[:,:,0]) & ~bad
        n = None
        if prev is not None:
            valid = np.vstack([prev[-1:],usable[:-1]]) & target
            n = int(valid.sum())
            if i<6:
                sl = slice(96*(i-1),96*i)
                assert np.array_equal(valid,p['valid'][sl])
                y = p['y'][sl,:,0]*p['scale']+p['base'][sl]
                np.testing.assert_allclose(y.numpy()[valid],x[:,:,0][valid],atol=1e-4)
                # First target of each day uses the prior day's last observation.
                np.testing.assert_allclose(p['source'][sl.start,:,0],prev_load,equal_nan=True)
                np.testing.assert_allclose(p['lag96'][sl],prev_day,equal_nan=True)
        prev = usable
        prev_day = np.where(bad,np.nan,x[:,:,0])
        prev_load = prev_day[-1]
        acc.append(dict(**row,negative_fields=n_negative,eligible=n))
    assert sum(r['eligible'] for r in acc[1:4])==cfg['n_train']
    assert sum(r['eligible'] for r in acc[4:6])==cfg['n_val']
    with (HERE/'panel_audit.csv').open('w',encoding='utf8',newline='') as f:
        w = csv.DictWriter(f,fieldnames=list(acc[0]))
        w.writeheader()
        w.writerows(acc)
    print('OK',[(r['date'],r['eligible']) for r in acc])


if __name__=='__main__':
    verify()
