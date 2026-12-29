"""Build dense time x grid x channel values, preserving missingness before imputation."""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from prepare_dataset import (FEATURE_NAMES, PILE_TYPES, load_power, load_pile, load_vehicle,
                             vehicle_wide, grid_and_capacity, find_day_file, full_index)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1] / '01-数据'
OUT = HERE / 'runs' / 'panel-v2'


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    contract = json.loads((HERE / 'feature_contract.json').read_text(encoding='utf8'))
    assert FEATURE_NAMES == sum((contract['groups'][g] for g in ('power','pile','vehicle')), [])
    ids, cap = grid_and_capacity(ROOT, None)
    assert len(ids) == len(set(ids)) == 5000
    idx = full_index(ids)
    info = pd.read_csv(ROOT/'dim/pile_info.csv')
    rated = info.groupby('pile_type').rated_power_kw.max().reindex(PILE_TYPES).to_numpy()
    counts = info.groupby('grid_id').size().reindex(ids)
    assert np.isfinite(rated).all() and counts.min() > 0
    stats = []
    for day in range(1,8):
        date = f'2026090{day}'
        def source(group, filename):
            return find_day_file(ROOT, group, date, filename+'_15min.csv')
        power, _ = load_power(source('power','power'),set(ids))
        pile, _ = load_pile(source('pile','charge'),set(ids))
        vehicle, _ = load_vehicle(source('vehicle','vehicle'),set(ids),500000)
        frame = pd.concat([power.reindex(idx).add_prefix('power__'),
                           pile.reindex(idx).add_prefix('pile__'),
                           vehicle_wide(vehicle,idx).add_prefix('vehicle__')],axis=1)
        assert set(frame) == set(FEATURE_NAMES)
        x = frame[FEATURE_NAMES].to_numpy(dtype='float32',copy=True)
        plugs = x[:,3:51].reshape(-1,12,4)
        total, busy, free, kw = plugs.transpose(2,0,1)
        amplified = (kw > busy*rated+0.5).any(1)
        negative = np.isnan(kw).any(1) & np.isfinite(total).all(1)
        imbalance = (total != busy+free).any(1) & np.isfinite(plugs[:,:,:3]).all((1,2))
        mismatch = np.abs(kw.sum(1)-x[:,0]) > 0.5
        dirty = amplified | negative | imbalance | mismatch
        # Exclude suspect observations from learning and history. Preserve raw observations
        # separately so test metrics can also include all nonnegative recorded labels.
        audit = pd.DataFrame(dict(over_rating=amplified,invalid_pile=negative,
                                  imbalance=imbalance,discrepancy=mismatch),index=idx)
        audit[dirty].to_csv(OUT/f'dirty-{date}.csv')
        spatial = x.reshape(len(ids),96,82).transpose(1,0,2).copy()
        np.save(OUT/f'{date}.npy',spatial)
        np.save(OUT/f'{date}-dirty.npy',dirty.reshape(len(ids),96).T)
        stats.append(dict(date=date,dirty=int(dirty.sum()),missing_power=int(np.isnan(x[:,0]).sum()),
                          **{k:int(v) for k,v in audit.sum().items()}))
        print(stats[-1],flush=True)
    meta = dict(ids=ids,channels=FEATURE_NAMES,days=stats,capacity=cap.tolist(),pile_count=counts.tolist())
    (OUT/'panel.json').write_text(json.dumps(meta,ensure_ascii=False),encoding='utf8')


if __name__ == '__main__':
    build()
