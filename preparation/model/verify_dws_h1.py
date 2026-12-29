"""Guard the temporal boundary and export training-ready indices without duplicating dense frames."""
from unittest.mock import patch
import csv
import numpy as np
import demand as dm
import swin5 as sw
from dws_dataset import OUT,PANEL,HERE,V5,check,read_json,save,days,splits,sha,ids,channels
from dws_eval import switch,inputs,labels,summary
def main():
    switch(PANEL)
    m=read_json(OUT/'metrics.json')
    manifest=read_json(OUT/'manifest.json')
    stats=read_json(OUT/'train_normalization.json')
    check(stats['days']==days[1:4] and stats['n']==manifest['labels']['train'],'normalization')
    check(sha(V5/'best.pt')==m['sha256'],'changed weights')
    report={}
    for split in ['train','validation','test']:
        times=[];ys=[];aux=[]
        for i,d in enumerate(days):
            if splits[d]!=split:continue
            with np.load(PANEL/(d+'-h1.npz')) as z:
                ix=z['target_time_idx']
                check(np.array_equal(ix-1,z['input_time_idx']),'horizon')
                check(np.all([splits[days[(t-1)//96]]==split and splits[days[t//96]]==split for t in ix]),'split')
                times.extend(ix.tolist())
                y=z['target_kw'][ix%96]
                ys.append(y)
                aux.append(np.where(np.isfinite(y),dm.fields(i+1)[2][ix%96],np.nan))
                check(not np.any(np.isfinite(y)&(z['dirty'][ix%96]|z['missing_power'][ix%96]|z['missing_pile'][ix%96])),'invalid labels')
        target=np.array(times,dtype=np.int32)
        kw=np.concatenate(ys)
        valid=np.isfinite(kw)
        check(np.all(np.diff(target)==1) and valid.sum()==manifest['labels'][split],'split gaps')
        filename=OUT/(split+'.npz')
        np.savez_compressed(filename,grid_id=np.array(ids),channels=np.array(channels),target_time_idx=target,
                            input_time_idx=target-1,valid=valid,charge_load_kw=kw,charging_vehicle=np.concatenate(aux))
        with np.load(filename,allow_pickle=False) as z:
            check(np.array_equal(z['charge_load_kw'],kw,equal_nan=True) and np.array_equal(z['grid_id'],ids),'readback')
        report[split]={'frames':len(times),'valid':int(valid.sum()),'midnight_pairs':int((target%96==0).sum()),
                       'sha256':sha(filename)}
    # Perturb every feature at and after 18:00 without writing to disk. No 18:00 forecast input may change.
    x,c,_,slots=inputs(7)
    orig=dm.read
    touched=set()
    def guarded(day):
        if not day<7:raise ValueError('history requested current or future data')
        touched.add(day)
        return orig(day)
    with patch.object(dm,'read',guarded):
        hist,city=sw.history(7)
    check(touched==set(range(1,7)) and np.array_equal(c,city[slots]),'history')
    del hist,city
    def modified(day):
        a,b=orig(day)
        if day==7:
            a=a.copy();b=b.copy()
            a[72:]=1234
            b[72:]=False
        return a,b
    with patch.object(sw,'read',modified),patch.object(dm,'read',modified):
        xx,cc,_,_=inputs(7)
    check(np.array_equal(x[slots<=72],xx[slots<=72]) and np.array_equal(c,cc),'lookahead')
    check(not np.array_equal(x[slots==73],xx[slots==73]),'invalid perturbation')
    with np.load(OUT/'test_h1.npz',allow_pickle=False) as z:
        valid=z['scored']
        check(np.array_equal(z['actual'],labels(7)[1:],equal_nan=True),'test indexing')
        check(np.array_equal(z['target_slot'],np.arange(2,97)) and np.array_equal(z['input_slot'],np.arange(1,96)),'slots')
        for field,name in [('pred','test'),('old_pred','old_on_common'),('baseline','test_base')]:
            result=summary(z['actual'],z[field])
            check(all(abs(result[k]-v)<1e-10 for k,v in m[name].items()),name)
    report['future_perturbation']={'target_slot':73,'unchanged_through_slot':73,'changed_at':74,
        'history_days':sorted(touched),'input_channels':int(x.shape[2])}
    report['weights_unchanged']=True
    report['metrics_readback']=True
    save(OUT/'verified.json',report)
    print(report,flush=True)
if __name__=='__main__':main()
