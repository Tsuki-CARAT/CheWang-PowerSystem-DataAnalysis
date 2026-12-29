"""Score the validation-locked single Swin-MoE. No training or model selection."""
import csv
from datetime import datetime,timezone
import numpy as np
import torch
from v6_data import RUN,HERE,OUT,check,sha,save,read_json,ids,generate
from dws_eval import summary,baseline,frozen_hash
from swin5 import predict,calibrated
from select_v6 import SOURCES

def restore():
    lock=read_json(RUN/'selection.json')
    b=lock['selected']
    folder=RUN/b['name']
    cfg=read_json(folder/'config.json')
    for p,h in lock['hashes'].items():check(sha(HERE/p)==h,p)
    check(sha(RUN/'trials.csv')==lock['trial_sha'],'trials')
    check(lock['sha256']==sha(folder/'best.pt') and lock['weight_file']==b['name']+'/best.pt','checkpoint')
    check(sha(RUN/'features.json')==cfg['stats_hash']==lock['stats_sha'],'features')
    check(cfg['source_hash']==lock['hashes'][SOURCES[b['name']]],'source')
    stats=read_json(RUN/'features.json')
    torch.set_float32_matmul_precision('high')
    if b['name']=='smooth':import train_v6_smooth as mod
    else:import train_v6 as mod
    net,ck=mod.load(folder)
    check(ck['epoch']==b['epoch'] and cfg==ck['cfg'] and cfg['params']==sum(p.numel() for p in net.parameters()),'config')
    for k,f in [('mu','mean'),('sd','sd')]:
        check(ck[k].shape==(314,) and torch.equal(torch.tensor(stats[f]),ck[k]),f)
    def infer(a,c):
        x=mod.normalize(torch.tensor(a,device='cuda'),ck['mu'].cuda(),ck['sd'].cuda(),cfg)
        raw=predict(net,x)
        p=calibrated(raw,c,b['weight'],b['power'])
        check(np.isfinite(p).all() and (p>=0).all() and np.isfinite(raw).all(),'forecast')
        return p,raw
    return lock,stats,infer

def compare(y,s,p):
    ok=np.isfinite(y)
    ps={'baseline':baseline()[s],'v6':p}
    files={}
    with np.load(OUT/'test_h1.npz') as z:
        check(np.array_equal(z['grid_id'],ids) and np.array_equal(z['target_slot'],s+1),'v5 index')
        check(np.array_equal(z['actual'],y,equal_nan=True) and np.array_equal(z['scored'],ok),'v5 labels')
        check(np.allclose(z['baseline'],ps['baseline']),'baseline')
        ps.update(v5=z['pred'],v5_old=z['old_pred'])
    common=ok.copy()
    for name,folder in [('v4','demand-v4'),('v3','spatial-v3')]:
        f=HERE/'runs'/folder/'forecast.npz'
        with np.load(f) as z:
            use=ok&z['scored'][s]
            check(np.array_equal(z['grid_id'],ids) and np.array_equal(z['actual'][s][use],y[use]),name)
            if name=='v4':check(np.array_equal(ok,use),'v4 coverage')
            ps[name]=z['pred'][s]
            common&=use
        files[folder]=sha(f)
    files['dws-h1']=sha(OUT/'test_h1.npz')
    return ps,common,files

def main():
    check(not (RUN/'metrics.json').exists(),'existing score')
    lock,stats,infer=restore()
    frozen_hash()
    for name,h in read_json(OUT/'manifest.json')['files'].items():
        if name.startswith('panel/'):check(sha(OUT/name)==h,name)
    print('Model and panel verified',lock['weight_file'])
    a,t,c,s,names=generate(7)
    check(a.shape==(95,5000,314) and names==stats['extras'] and np.array_equal(s,np.arange(1,96)),'test shape')
    y=t[:,:,0];ok=np.isfinite(y)
    check(ok.sum()==read_json(OUT/'verified.json')['test']['valid'],'test labels')
    p,raw=infer(a,c)
    miss=a[:,:,82].copy()
    del a
    ps,common,files=compare(y,s,p)
    def group(mask):
        return {k:summary(np.where(mask,y,np.nan),v) for k,v in ps.items() if k!='v3'}
    full=group(ok)
    print('Full',full)
    fault=(s>=68)&(s<80)
    groups={k:group(v) for k,v in [('fault',fault[:,None]),('outside',~fault[:,None]),('high',y>=75),
            ('all_masked',miss==1),('some_observed',miss<1)]}
    lo,hi=[np.maximum(0,p.astype('d')+q) for q in lock['residual']]
    cover=(y>=lo)&(y<=hi)
    diff=np.where(ok,p.astype('d')-y,0.)
    j,i=np.unravel_index(np.argmax(abs(diff)),diff.shape)
    city_error=diff.sum(-1)/1000
    report=dict(at=datetime.now(timezone.utc).isoformat(),selection_sha=sha(RUN/'selection.json'),
           source_sha=sha(HERE/'score_v6.py'),references=files,selected=lock['selected'],full=full,
           common={k:summary(np.where(common,y,np.nan),v) for k,v in ps.items()},groups=groups,
           charging_vehicle=summary(t[:,:,1],raw[:,:,2]),coverage=float(cover[ok].mean()),
           residual=lock['residual'],improvement_pp={k:100*(v['WAPE']-full['v6']['WAPE']) for k,v in full.items()},
           relative_pct={k:100*(1-full['v6']['WAPE']/v['WAPE']) for k,v in full.items()},
           city_error_1800_mw=float(city_error[s==72].item()),
           maximum_abs_grid_error=dict(grid=ids[i],slot=int(s[j]+1),actual=float(y[j,i]),pred=float(p[j,i])),
           error_quantiles_kw=np.quantile(abs(diff[ok]),[.5,.9,.95,.99]).tolist())
    print('Common',report['common'],'Diagnostics', {k:v['v6'] for k,v in groups.items()})
    np.savez_compressed(RUN/'forecast.npz',grid_id=np.array(ids),target_slot=s+1,input_slot=s,
          target_time_idx=576+s,actual=y,pred=p,scored=ok,baseline=ps['baseline'],common=common,
          lower=lo,upper=hi,charging_vehicle=raw[:,:,2],missing_rate=miss)
    with (RUN/'series.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['target_slot','time','fault','valid','actual_kw','v6_kw','v5_kw','v4_kw','base_kw',
                                   'v6_minus_actual_mw','wape','mae','rmse','coverage'])
        for j,r in enumerate(s):
            good=ok[j];m=summary(y[j:j+1],p[j:j+1])
            w.writerow([r+1,f'{r//4:02}:{r%4*15:02}',int(fault[j]),m['n'],
                *[z[j,good].sum(dtype='d') for z in (y,p,ps['v5'],ps['v4'],ps['baseline'])],
                city_error[j],m['WAPE'],m['MAE'],m['RMSE'],cover[j,good].mean()])
    report['outputs']={n:sha(RUN/n) for n in ('forecast.npz','series.csv')}
    save(RUN/'metrics.json',report)
    print('Saved',report['improvement_pp'],report['coverage'],report['city_error_1800_mw'])
if __name__=='__main__':main()