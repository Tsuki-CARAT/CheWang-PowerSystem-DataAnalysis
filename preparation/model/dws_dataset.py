"""Convert the immutable DWS snapshot to v5 frame layout and split-local one-step targets."""
from pathlib import Path
import numpy as np
import polars as pl
import csv,json,hashlib

HERE=Path(__file__).resolve().parent
W=HERE.parents[1]/'implementation/data-platform/warehouse'
OUT=HERE/'runs/dws-h1'
SNAP=OUT/'snapshot'
PANEL=OUT/'panel'
OLD=HERE/'runs/panel-v2'
V5=HERE/'runs/swin-v5'
def read_json(p):return json.loads(p.read_text(encoding='utf8'))
def save(p,x):p.write_text(json.dumps(x,indent=2,ensure_ascii=False,allow_nan=False),encoding='utf8')
def sha(path):
    with path.open('rb') as f:
        h=hashlib.sha256()
        for b in iter(lambda:f.read(4<<20),b''):h.update(b)
        return h.hexdigest()
def check(ok,msg):
    if not ok:raise ValueError(msg)
meta=read_json(OLD/'panel.json')
contract=read_json(HERE/'feature_contract.json')
channels=sum([contract['groups'][s] for s in ('power','pile','vehicle')],[])
mapping=read_json(W/'dws_channels.json')
aliases=[x['hive_alias'] for x in mapping]
splits={d:k for k,v in contract['split'].items() for d in v}
days=sorted(splits)
ids=meta['ids']
flags='dirty missing_power missing_pile missing_vehicle missing_15min fault_window'.split()
def ordered(name,dt,first):
    parts=sorted((SNAP/name/f'dt={dt}').glob('*.parquet'))
    check(parts,(name,dt))
    table=pl.read_parquet(parts,hive_partitioning=False).sort(['slot','grid_id'])
    start=(int(dt[-2:])-1)*96
    ix=np.repeat(np.arange(first,97),len(ids))
    check(np.array_equal(table['slot'].to_numpy(),ix) and np.array_equal(table['time_idx'].to_numpy(),start+ix-1),'index '+name)
    # Exact key set and ordering for every frame, including absent labels.
    check(table['grid_id'].equals(pl.Series('grid_id',ids*(97-first))),'grid order '+name)
    return table
def build():
    cfg=read_json(SNAP/'source.json')
    check(cfg['view_sha256']==hashlib.sha256((W/'dws_views.sql').read_text(encoding='utf8').encode()).hexdigest() and cfg['days']==days,'view changed')
    check(len(ids)==len(set(ids))==5000 and ids==sorted(ids),'grid key order')
    check(channels==meta['channels']==[x['channel'] for x in mapping] and [x['index'] for x in mapping]==list(range(82)),'channels')
    check(len(set(aliases))==82,'aliases')
    audit={r['dt']:r for r in csv.DictReader((W/'dws_audit.csv').open(encoding='utf-8-sig'))}
    PANEL.mkdir(exist_ok=True)
    changes=np.zeros((82,5),np.int64)
    result=[]
    for i,dt in enumerate(days):
        first=2 if not i or splits[days[i-1]]!=splits[dt] else 1
        x=ordered('x',dt,1)
        check(x.columns[5:]==aliases,'physical order')
        date=dt[:4]+'-'+dt[4:6]+'-'+dt[6:]
        check(x['data_date'].unique().to_list()==[date] and x['p96'].equals(pl.Series('p96',[f'{k//4:02}:{k%4*15:02}' for k in range(96) for _ in range(5000)])),'clock')
        a=x.select(aliases).to_numpy(order='c').astype('f').reshape(96,5000,82)
        del x
        q=ordered('quality',dt,1)
        for field in ('pile_cnt','capacity_kw'):
            col=q[field].to_numpy().reshape(96,5000)
            check((col==np.array(meta[{'pile_cnt':'pile_count','capacity_kw':'capacity'}[field]])).all(),field)
        f={k:q[k].to_numpy().reshape(96,5000).astype(bool) for k in flags}
        dirty=f['dirty']
        check(np.all(f['missing_15min']==(f['missing_pile']|f['missing_power']|f['missing_vehicle'])),'union')
        check(np.array_equal(f['fault_window'],np.broadcast_to((dt=='20260907') & np.isin(np.arange(1,97)[:,None],np.arange(69,81)),dirty.shape)),'fault')
        check(np.isnan(a[f['missing_pile']]).all() and not np.isinf(a).any(),'NULL')
        for key in flags:
            check(int(f[key].sum())==int(audit[dt]['fault_rows' if key=='fault_window' else key]),key)
        y=ordered('y',dt,first)
        check(y['split_name'].unique().to_list()==[splits[dt]] and np.array_equal(y['input_time_idx'].to_numpy(),y['time_idx'].to_numpy()-1),'split')
        label=np.full(dirty.shape,np.nan,dtype='f')
        label[first-1:]=y['target_kw'].to_numpy().reshape(-1,5000)
        expect=np.where(dirty|f['missing_power']|f['missing_pile'],np.nan,a[:,:,0])
        expect[:first-1]=np.nan
        check(np.array_equal(expect,label,equal_nan=True) and int(np.isfinite(label).sum())==int(audit[dt]['valid_targets']),'target')
        old=np.load(OLD/f'{dt}.npy',mmap_mode='r')
        oldbad=np.load(OLD/f'{dt}-dirty.npy')
        oldok=(~oldbad)&np.isfinite(old[:,:,0])
        good=np.isfinite(label)
        overlap=oldok&good
        check(np.allclose(old[:,:,0][overlap],label[overlap],atol=1e-6,rtol=0),'label drift')
        for j in range(82):
            u,v=old[:,:,j],a[:,:,j]
            b,c=np.isfinite(u),np.isfinite(v)
            changes[j]+=[b.sum(),c.sum(),(b&~c).sum(),(c&~b).sum(),(b&c&(abs(u-v)>1e-6)).sum()]
        in_ix=i*96+np.arange(first-1,96)-1
        check((in_ix>=0).all() and all(splits[days[t//96]]==splits[dt] for t in in_ix),'cross split')
        before=dirty.copy()
        if first==1:before[0]=np.load(PANEL/f'{days[i-1]}-dirty.npy')[-1]
        before[1:]=dirty[:-1]
        np.save(PANEL/f'{dt}.npy',a)
        np.save(PANEL/f'{dt}-dirty.npy',dirty)
        np.savez_compressed(PANEL/f'{dt}-h1.npz',target_kw=label,eligible=good,
            target_time_idx=in_ix+1,input_time_idx=in_ix,**f)
        m=dict(date=dt,split=splits[dt],first_slot=first,valid=int(good.sum()),old_valid=int(oldok.sum()),
               boundary_excluded=int(oldok[:first-1].sum()),common=int(overlap.sum()),
               old_only_inside=int((oldok&~good)[first-1:].sum()),new_only=int((good&~oldok).sum()),
               dirty=int(dirty.sum()),dirty_mask_changed=int((dirty!=oldbad).sum()),
               dirty_inputs_masked=int((good&before).sum()),missing_pile=int(f['missing_pile'].sum()),
               all_null_inputs=0)
        lag_empty=np.isnan(a[:,:,0]) & np.isnan(a[:,:,3])
        if first==1:lag_empty=np.concatenate([np.isnan(np.load(PANEL/(days[i-1]+'.npy'),mmap_mode='r')[-1:,:,3]),lag_empty[:-1]])
        else:lag_empty=lag_empty[:-1]
        m['all_null_inputs']=int((good[first-1:]&lag_empty).sum())
        result.append(m)
        print(m,flush=True)
    save(PANEL/'panel.json',{**meta,'days':result,'source':'cpw_dws.dws_model_82'})
    with (OUT/'channels.csv').open('w',encoding='utf-8-sig',newline='') as file:
        w=csv.writer(file);w.writerow(['index','channel','hive_alias','old_present','dws_present','old_only','dws_only','changed_gt_1e-6'])
        for j,row in enumerate(changes):w.writerow([j,channels[j],aliases[j],*row])
    with (OUT/'days.csv').open('w',encoding='utf-8-sig',newline='') as file:
        w=csv.DictWriter(file,fieldnames=list(result[0]));w.writeheader();w.writerows(result)
    summary={s:sum(r['valid'] for r in result if r['split']==s) for s in contract['split']}
    manifest=dict(daily=result,labels=summary,shape=[672,5000,82],id_order='panel.json',split=contract['split'],
                  raw_missing='NaN',source=cfg['location'],changes=changes.sum(0).tolist(),
                  files={str(p.relative_to(OUT)):sha(p) for p in [*SNAP.rglob('*.parquet'),*PANEL.glob('*')]},
                  contracts={p.name:sha(p) for p in [HERE/'feature_contract.json',W/'dws_channels.json',W/'dws_views.sql',W/'dws_audit.csv']})
    save(OUT/'manifest.json',manifest)
    print(summary,manifest['changes'])
if __name__=='__main__':build()
