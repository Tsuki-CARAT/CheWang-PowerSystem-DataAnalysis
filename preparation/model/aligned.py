"""Local, audited ODS -> 12-row pile detail -> pile-led joins -> DWS panel."""
from pathlib import Path
import json
import numpy as np
import pandas as pd

from prepare_dataset import (PILE_TYPES,PILE_CHANNELS,VEHICLE_TYPES,VEHICLE_METRICS,
                             POWER_CHANNELS,FEATURE_NAMES,find_day_file,grid_and_capacity)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]/'01-数据'
OUT = HERE/'runs'/'panel-v3'
KEY = ['grid_id','slot']


def vehicles(path,date,valid,ids,stats):
    df = pd.read_csv(path,dtype={k:'category' for k in ['start_time_15min','vehicle_type','grid_id']})
    stats['vehicle_rows'] = len(df)
    dup = df.duplicated(['start_time_15min','grid_id','vehicle_type'],keep='last')
    bad = ~df.grid_id.isin(valid)
    stats.update(vehicle_duplicate=int(dup.sum()),bad_id=int(bad.sum()),bad_after_dedup=int((bad&~dup).sum()))
    df[dup|bad].assign(duplicate=dup,bad_grid_id=bad).to_csv(OUT/f'vehicle-errors-{date}.csv',index_label='source_index')
    df = df[~dup & ~bad & df.grid_id.isin(ids)].copy()
    t = pd.to_datetime(df.start_time_15min.astype(str),format='%Y-%m-%d %H:%M')
    assert t.dt.normalize().eq(pd.Timestamp(date)).all() and (t.dt.minute%15==0).all()
    df['slot'] = t.dt.hour*4+t.dt.minute//15+1
    assert df.vehicle_type.isin(VEHICLE_TYPES).all()
    n,d,p,c,s = [df[k] for k in VEHICLE_METRICS]
    problem = ((d+p+c>n)|(df[VEHICLE_METRICS[:4]]<0).any(axis=1)|
               (s.notna()&~s.between(0,100)))
    stats['invalid_vehicle'] = int(problem.sum())
    df[problem].to_csv(OUT/f'vehicle-dirty-{date}.csv',index=False)
    df.loc[problem,VEHICLE_METRICS] = np.nan
    df.loc[n<=0,'avg_soc'] = np.nan
    # ODS contains one 15-minute mean per type after de-duplication.
    # Preserve its own SOC, never average six type means with equal weights.
    wide = df.set_index(KEY+['vehicle_type'])[VEHICLE_METRICS].unstack('vehicle_type')
    wide.columns = [f'vehicle__{typ}__{m}' for m,typ in wide.columns]
    return wide


def keyed(path,kind,date,day,ids,stats):
    df = pd.read_csv(path)
    stats[kind+'_rows'] = len(df)
    df = df[df.grid_id.isin(ids)].copy()
    assert df.slot.between(1,96).all()
    assert (df.time_idx==(day-1)*96+df.slot-1).all()
    dt = 'd' if kind=='pile' else 'data_date'
    assert set(df[dt]) == {pd.Timestamp(date).strftime('%Y-%m-%d')}
    clock = pd.date_range('2026-09-01',periods=96,freq='15min').strftime('%H:%M')
    assert (df.p96.to_numpy()==clock.to_numpy()[df.slot-1]).all()
    stats[kind+'_duplicates'] = int(df.duplicated(KEY).sum())
    return df.drop_duplicates(KEY,keep='last').set_index(KEY)


def long_pile(pile,ids,rated,date,stats):
    n = len(pile)
    # Coded dimensions are persisted in the same archive as the long columns.
    detail = pile[PILE_CHANNELS[:-1]].to_numpy(dtype='f').reshape(n*12,4)
    g = pd.Index(ids).get_indexer(pile.index.get_level_values(0))
    slot = pile.index.get_level_values(1).to_numpy('u1')
    assert (g>=0).all()
    typ = np.tile(np.arange(12,dtype='u1'),n)
    t,o,f,p = detail.T
    np.savez_compressed(OUT/f'dwd_pile_long-{date}.npz',grid_ids=np.array(ids),types=np.array(PILE_TYPES),
                        grid_index=np.repeat(g.astype('u2'),12),slot=np.repeat(slot,12),type_index=typ,
                        pile_total=t,pile_occupied=o,pile_free=f,pile_power=p)
    flags = pd.DataFrame(dict(negative_pile=(p<0).reshape(n,12).any(1),
                              imbalance=(t!=o+f).reshape(n,12).any(1),
                              over_rating=(p>rated[typ]*o+.5).reshape(n,12).any(1)),index=pile.index)
    stats.update(long_rows=n*12,**{k:int(v) for k,v in flags.sum().items()})
    return flags,detail.reshape(n,12,4)[:,:,3].sum(1,dtype='float64')


def build():
    OUT.mkdir(parents=True,exist_ok=True)
    valid = pd.read_csv(ROOT/'dim/sh_grid_500m.csv').grid_id
    ids,cap = grid_and_capacity(ROOT,None)
    info = pd.read_csv(ROOT/'dim/pile_info.csv')
    assert len(ids)==5000 and valid.nunique()==28110 and len(info)==56708
    assert len(pd.read_csv(ROOT/'dim/station_info.csv'))==11401
    rated = info.groupby('pile_type').rated_power_kw.max().reindex(PILE_TYPES).to_numpy()
    counts = info.groupby('grid_id').size().reindex(ids)
    assert np.isfinite(rated).all() and counts.min()>0
    skeleton = pd.MultiIndex.from_product([range(1,97),ids],names=['slot','grid_id']).swaplevel()
    records = []
    for day in range(1,8):
        date = f'2026090{day}'
        def src(group,filename):
            return find_day_file(ROOT,group,date,filename+'_15min.csv')
        stats = dict(date=date)
        veh = vehicles(src('vehicle','vehicle'),date,valid,ids,stats)
        pile = keyed(src('pile','charge'),'pile',date,day,ids,stats)
        power = keyed(src('power','power'),'power',date,day,ids,stats)
        flags,total = long_pile(pile,ids,rated,date,stats)
        negative = power.charge_load<0
        power[negative].to_csv(OUT/f'negative-power-{date}.csv')
        aligned = pile[PILE_CHANNELS].add_prefix('pile__').join(
            power[POWER_CHANNELS].add_prefix('power__'),how='left',validate='one_to_one').join(
            veh,how='left',validate='one_to_one')
        assert aligned.index.equals(pile.index)
        load = aligned.power__charge_load
        diff = (load-total).abs()
        flags['negative_power'] = load<0
        flags['mismatch'] = diff>.5
        dirty = flags.any(axis=1)
        flags[dirty].to_csv(OUT/f'dirty-{date}.csv')
        grid = aligned.reindex(skeleton)
        def absent(side):
            return (~skeleton.isin(side.index)).reshape(96,5000)
        mp,mw,mv = absent(pile),absent(power),absent(veh)
        missing = mp|mw|mv
        quality = dirty.reindex(skeleton,fill_value=False).to_numpy().reshape(96,5000)
        np.savez_compressed(OUT/f'quality-{date}.npz',missing_pile=mp,missing_power=mw,
                            missing_vehicle=mv,missing_15min=missing,dirty=quality)
        x = grid[FEATURE_NAMES].to_numpy(dtype='f',copy=True).reshape(96,5000,82)
        assert np.isnan(x[mp]).all()
        x[x<0] = np.nan
        np.save(OUT/f'{date}.npy',x)
        np.save(OUT/f'{date}-dirty.npy',quality)
        stats.update(negative_power=int(negative.sum()),matched=int(diff.count()),
                     three_sides=int((~missing).sum()),median_diff=float(diff.median()),
                     mismatch=int(flags.mismatch.sum()),dirty=int(dirty.sum()),missing_15min=int(missing.sum()),
                     missing_pile=int(mp.sum()),missing_power=int(mw.sum()),missing_vehicle=int(mv.sum()),
                     fault_power=int(mw[68:80].sum()),fault_pile=int(mp[68:80].sum()),
                     valid_load=int(np.isfinite(x[:,:,0]).sum()))
        records.append(stats)
        print(stats,flush=True)
    pd.DataFrame(records).to_csv(OUT/'audit.csv',index=False)
    meta = dict(ids=ids,channels=FEATURE_NAMES,days=records,capacity=cap.tolist(),pile_count=counts.tolist())
    (OUT/'panel.json').write_text(json.dumps(meta,ensure_ascii=False),encoding='utf8')


if __name__=='__main__':
    build()
