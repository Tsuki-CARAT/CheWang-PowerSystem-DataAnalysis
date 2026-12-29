"""Train solely on days 2-4. Validation rows are never used for backpropagation."""
from datetime import datetime,timezone
import time
import os
import hashlib
import json
import torch
import numpy as np
from demand import fields
from swin5 import (RUN,HERE,layout,batch,truth,SwinLoad,objective,normalize,
                   rank,score,calibrated,predict,load_model)

SEED = 73129


def log(**kw):
    line = json.dumps(kw,allow_nan=False)
    print(line,flush=True)
    with (RUN/'progress.jsonl').open('a') as f:
        print(line,file=f)


def save(net,epoch,mu,sd,info):
    torch.save(dict(state=net.state_dict(),epoch=epoch,mu=mu.cpu(),sd=sd.cpu(),
                    channels=info['channels'],ids=info['ids'],
                    trained_at=datetime.now(timezone.utc).isoformat()),RUN/'saving.tmp')
    os.replace(RUN/'saving.tmp',RUN/'best.pt')


def data():
    xx,yy,city = [],[],[]
    for d in range(2,7):
        a,c = batch(d)
        xx.append(torch.as_tensor(a,device='cuda'))
        yy.append(torch.tensor(np.stack([truth(d),fields(d)[2]],-1),device='cuda'))
        city.append(c)
        log(day=d,features=list(a.shape))
    x,y = torch.cat(xx),torch.cat(yy)
    del xx,yy
    sd,mu = torch.std_mean(x[:288][y[:288,:,0].isfinite()],dim=0)
    sd = sd.clamp_min(.15)
    for t in x.split(24):
        t.copy_(normalize(t,mu,sd))
    return x,y,np.vstack(city[3:]),mu,sd


def main():
    RUN.mkdir(exist_ok=False)
    torch.manual_seed(SEED)
    torch.set_float32_matmul_precision('high')
    regions,info = layout()
    x,y,city,mu,sd = data()
    net = SwinLoad(regions,x.size(-1)).cuda()
    obs = y[288:,:,0].cpu().numpy()
    conf = dict(model='cpw-swin-v5',seed=SEED,train=[2,3,4],val=[5,6],test=[7],
                n_train=int(y[:288,:,0].isfinite().sum()),features=x.size(-1),
                depth=24,dim=512,heads=4,window=8,moe=[5,11,17,23],experts=4,top_k=2,
                params=sum(p.numel() for p in net.parameters()),device=torch.cuda.get_device_name(),
                torch=str(torch.__version__),warm_epochs=17,joint_epochs=16,batch=12,
                hashes={k:hashlib.sha256((HERE/k).read_bytes()).hexdigest() for k in
                        ['swin5.py','train_swin5.py','spatial.py','network.py','demand.py','panel.py']})
    (RUN/'config.json').write_text(json.dumps(conf,indent=2))
    log(params=conf['params'],device=conf['device'])
    local = list(net.local.parameters())+list(net.head.parameters())
    spatial = [p for p in net.parameters() if all(p is not q for q in local)]
    opt = torch.optim.AdamW(local,lr=.003,weight_decay=.01,fused=True)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt,17,eta_min=.0002)
    flat_x,flat_y = x[:288].flatten(0,1),y[:288].flatten(0,1)
    for e in range(17):
        net.train()
        for idx in torch.randperm(len(flat_x),device='cuda').split(8192):
            raw,aux = net(flat_x[idx],warm=True)
            loss = objective(raw,flat_y[idx],aux)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(local,5.)
            opt.step()
        sched.step()
        if e in (0,7,16):
            with torch.no_grad():
                z = torch.cat([net(t,warm=True)[0] for t in x[288:].split(12)]).cpu().numpy()
            log(warm_epoch=e+1,validation=score(obs,calibrated(z,city,0,1)))
    opt = torch.optim.AdamW([dict(params=local,lr=.00045),dict(params=spatial,lr=.00012)],
                            weight_decay=.01,fused=True)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt,16,eta_min=.00001)
    best,stale = float('inf'),0
    for e in range(1,17):
        start = time.monotonic()
        net.train()
        total = 0
        for idx in torch.randperm(288,device='cuda').split(12):
            opt.zero_grad(set_to_none=True)
            with torch.autocast('cuda',dtype=torch.bfloat16):
                raw,aux = net(x[idx])
            loss = objective(raw,y[idx],aux)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(),2.,error_if_nonfinite=True)
            if e==1 and isinstance(total,int):
                log(grad_patch=net.patch.weight.grad.norm().item(),
                    grad_attention=net.blocks[0].qkv.weight.grad.norm().item(),
                    grad_routers=[b.ff.router.weight.grad.norm().item() for b in net.blocks if b.expert])
            opt.step()
            total = total+loss.detach()
        sched.step()
        z = predict(net,x[288:])
        m = score(obs,calibrated(z,city,0,1))
        if best-rank(m)>1.e-6:
            best,stale,be = rank(m),0,e
            save(net,e,mu,sd,info)
        else:
            stale += 1
        log(epoch=e,train=float(total/24),val=m,best=be,seconds=round(time.monotonic()-start,1),
            peak_mb=int(torch.cuda.max_memory_allocated()/2**20))
        if stale>=10:
            break
    del net,opt,sched,local,spatial
    net,ck = load_model()
    z = predict(net,x[288:])
    ablated = predict(net,x[288:],True)
    results = []
    for w in [0,.1,.2,.35,.5,.75,1.]:
        for p in [.65,.85,1.,1.15,1.3,1.5]:
            m = score(obs,calibrated(z,city,w,p))
            results.append(dict(weight=w,power=p,metrics=m,objective=rank(m)))
    results.sort(key=lambda t:t['objective'])
    (RUN/'validation.json').write_text(json.dumps(results,indent=2))
    pick = results[0].copy()
    args = (city,pick['weight'],pick['power'])
    val = calibrated(z,*args)
    noctx = calibrated(ablated,*args)
    residual = obs.astype(float)-val
    pick.update(epoch=be,no_context=score(obs,noctx),context_effect_kw=float(abs(val-noctx).mean()),
                grid=np.nanquantile(residual,[.05,.95]).tolist(),
                city=np.quantile(np.nansum(residual,1),[.05,.95]).tolist(),
                sha256=hashlib.sha256((RUN/'best.pt').read_bytes()).hexdigest())
    (RUN/'selected.json').write_text(json.dumps(pick,indent=2,allow_nan=False))
    log(selected=pick)


if __name__=='__main__':
    main()
