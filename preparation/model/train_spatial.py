"""Full spatial run. Write a recoverable training state and never read the test day."""
import argparse
import hashlib
import json
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
import torch
import numpy as np
from spatial import SpatialFusion
from windows import HERE, DATA, RUN, VAL, prepare, loss_fn

SEED = 20260907


def save(obj,name):
    tmp = RUN/(name+'.tmp')
    torch.save(obj,tmp)
    os.replace(tmp,RUN/name)


def log(**values):
    line = json.dumps(values,allow_nan=False)
    with (RUN/'progress.jsonl').open('a',encoding='utf8') as f:
        print(line,file=f)
    print(line,flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--resume',action='store_true')
    args = ap.parse_args()
    RUN.mkdir(parents=True,exist_ok=True)
    if not args.resume and (RUN/'last.pt').exists():
        raise SystemExit('Use --resume to continue the current run')
    torch.manual_seed(SEED)
    assert torch.cuda.is_bf16_supported()
    data = prepare(6,device='cuda')
    net = SpatialFusion(data['regions'],96).cuda()
    opt = torch.optim.Adam(net.parameters(),lr=.001,fused=True)
    meta = dict(seed=SEED,model_version='cpw-spatial-v3',feature_schema='model-input-v1',
                train=['20260902','20260903','20260904'],validation=['20260905','20260906'],
                test=['20260907'],batch=2,grad_accum=2,lr=.001,epochs=100,patience=10,
                depth=24,embed=512,heads=4,window=8,decoder=128,amp='bf16',
                params=sum(p.numel() for p in net.parameters()),torch_version=str(torch.__version__),
                git=subprocess.check_output(['git','rev-parse','HEAD'],cwd=HERE,text=True).strip(),
                hashes={k:hashlib.sha256((HERE/k).read_bytes()).hexdigest() for k in
                        ['train_spatial.py','spatial.py','network.py','windows.py','aligned.py','prepare_dataset.py','feature_contract.json']},
                channels=data['meta']['channels'],stats=data['stats'],
                n_train=int(data['valid'][:288].sum()),n_val=int(data['valid'][VAL].sum()))
    best, stale, start, best_epoch = float('inf'),0,1,0
    if args.resume:
        ck = torch.load(RUN/'last.pt',map_location='cpu',weights_only=True)
        if ck['meta'] != meta:
            raise ValueError('Run metadata changed')
        net.load_state_dict(ck['net'])
        opt.load_state_dict(ck['opt'])
        start,best,stale,best_epoch = ck['epoch']+1,ck['best'],ck['stale'],ck['best_epoch']
        del ck
    (RUN/'config.json').write_text(json.dumps(meta,indent=2,ensure_ascii=False),encoding='utf8')
    log(start=start,device=torch.cuda.get_device_name(),params=meta['params'])
    for epoch in range(start,101):
        if stale>=10:
            break
        now = time.monotonic()
        torch.manual_seed(SEED+epoch)
        net.train()
        total = 0.
        for step,idx in enumerate(torch.randperm(288,device='cuda').reshape(-1,2),1):
            with torch.autocast('cuda',dtype=torch.bfloat16):
                p,aux = net(data['x'][idx])
            loss = loss_fn(p,data['y'][idx],aux)
            (loss/2).backward()
            total += loss.detach()
            if step%2==0:
                torch.nn.utils.clip_grad_norm_(net.parameters(),1.,error_if_nonfinite=True)
                opt.step()
                opt.zero_grad(set_to_none=True)
            if step in (2,48,96,144) and epoch==start:
                log(epoch=epoch,step=step,loss=float(total/step),seconds=time.monotonic()-now)
        net.eval()
        score,ae,den = 0.,0.,0.
        with torch.no_grad():
            for t in range(288,480,4):
                sl = slice(t,t+4)
                with torch.autocast('cuda',dtype=torch.bfloat16):
                    p,aux = net(data['x'][sl])
                score += loss_fn(p,data['y'][sl],aux)
                base = data['base'][sl]
                y = base+data['scale']*data['y'][sl,:,0]
                pred = (base+data['scale']*p[:,:,0]).clamp_min(0)
                ae += torch.nansum((y-pred).abs())
                den += torch.nansum(y.abs())
        value = float(score/48)
        if not np.isfinite(value):
            raise FloatingPointError('Invalid validation loss')
        if best-value>1e-6:
            best,stale,best_epoch = value,0,epoch
            save(dict(net=net.state_dict(),meta=meta,epoch=epoch,
                      trained_at=datetime.now(timezone.utc).isoformat()),'best.pt')
        else:
            stale += 1
        save(dict(net=net.state_dict(),opt=opt.state_dict(),epoch=epoch,meta=meta,
                  best=best,stale=stale,best_epoch=best_epoch),'last.pt')
        log(epoch=epoch,train=float(total/144),validation=value,val_wape=float(ae/den),
            seconds=round(time.monotonic()-now,2),best_epoch=best_epoch,stale=stale)
    (RUN/'finished.json').write_text(json.dumps(dict(best_epoch=best_epoch,best_loss=best,stale=stale)))
    log(finished=True,best_epoch=best_epoch)


if __name__ == '__main__':
    main()
