"""Train DWS-only Swin-MoE candidates. No test loader here."""
import sys,time,json,os,math
from datetime import datetime,timezone
import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from v6_data import CACHE,RUN,OUT,ids,channels,save,sha,read_json,check,HERE,PANEL,switch
from swin5 import SwinLoad,layout,predict,calibrated,score,rank
from network import TopKMoE

OPTIONS={
 'smooth':dict(seed=12291,lr=.00025,space_lr=.000065,epochs=16,warm=26,drop=.12,aux=.05,tail=.11,lag=.045),
 'context':dict(seed=73129,lr=.00043,space_lr=.000095,epochs=16,warm=16,drop=.10,aux=.018,tail=.38,lag=.11),
 'peak':dict(seed=4127,lr=.00036,space_lr=.000075,epochs=18,warm=19,drop=.16,aux=.035,tail=.75,lag=.06)}
def log(folder,**kw):
    line=json.dumps(kw,allow_nan=False)
    print(line,flush=True)
    with (folder/'progress.jsonl').open('a') as f:print(line,file=f)
class Router(TopKMoE):
    def forward(self,x):
        logits=F.linear(x.float(),self.router.weight,self.router.bias).float()
        prob=(logits/1.15).softmax(-1)
        v,ix=prob.topk(2,dim=-1)
        v=v/v.sum(-1,keepdim=True).clamp_min(1e-8)
        result=torch.zeros_like(x)
        for i,expert in enumerate(self.ffns):
            active=ix.eq(i)
            mask=active.any(-1)
            weight=(active.float()*v).sum(-1)[mask].unsqueeze(-1)
            result[mask]+=(expert(x[mask])*weight).to(result.dtype)
        load=F.one_hot(ix,4).float().mean((0,1,2))
        self.last_load=load.detach()
        balance=4*(load*prob.mean((0,1))).sum()
        return result,balance+.03*torch.logsumexp(logits,-1).square().mean()
class V6(SwinLoad):
    def __init__(self,regions,n,cfg):
        super().__init__(regions,n)
        self.local=nn.Sequential(nn.Linear(n,256),nn.SiLU(),nn.Dropout(.075),nn.Linear(256,128),nn.SiLU())
        self.gate=nn.Linear(4,3)
        nn.init.zeros_(self.gate.weight);nn.init.zeros_(self.gate.bias)
        self.mix=nn.Linear(128,1)
        nn.init.zeros_(self.mix.weight);nn.init.zeros_(self.mix.bias)
        for i,b in enumerate(self.blocks):
            b.drop=cfg['drop']*i/23
            if b.expert:b.ff=Router(512,4,2,0.)
    def forward(self,x,warm=False,ablate=False):
        mask=2*torch.sigmoid(self.gate(x[...,-4:]))
        u=torch.cat([x[...,:3]*mask[...,0:1],x[...,3:52]*mask[...,1:2],
                     x[...,52:82]*mask[...,2:3],x[...,82:]],-1)
        local=self.local(u)
        aux=x.new_zeros(())
        if warm or ablate:ctx=torch.zeros_like(local)
        else:
            b=x.shape[0]
            geo=x.new_zeros(b,1024,128).index_add_(1,self.regions,local.float())
            z=self.patch((geo/self.counts[None,:,None]).transpose(1,2).reshape(b,128,32,32)).permute(0,2,3,1)
            for block in self.blocks:
                z,loss=block(z);aux=aux+.25*loss
            g=self.decode(z.permute(0,3,1,2)).flatten(2).transpose(1,2)
            ctx=self.norm(g.float())[:,self.regions]*(.21*torch.sigmoid(self.mix(local)))
        raw=self.head(torch.cat([local,ctx],-1)).float()
        return (raw.clamp(-6,6)+1.).exp(),aux
def loss(raw,y,aux,cfg):
    mu,med,cars=raw.unbind(-1)
    kw,n=y.unbind(-1)
    def masked(v,target):
        keep=target.isfinite()
        return (v*keep).sum()/keep.sum().clamp_min(1)
    k=kw.nan_to_num()
    weight=1+cfg['tail']*torch.sigmoid((k.detach()-75)/22)
    # Keep the smooth median robust, focus the mean branch on high-load errors.
    er=med-k
    main=(er.square()+.09).sqrt()+.5*weight*(mu-k).square()/(mu.detach()+8)
    return masked(main,kw)+.52*masked((cars-n.nan_to_num()).square()/(cars.detach()+1),n)+cfg['aux']*aux
def normalize(x,mu,sd,cfg):
    z=((x-mu)/sd).clamp(-4.5,4.5)
    z[...,:83]*=cfg['lag']
    z[...,-16:-4]*=.07
    z[...,83+34:83+37]*=.1
    z[...,-4:]*=.12
    return z
def data(stats,cfg):
    x=torch.empty(478,5000,len(stats['mean']),device='cuda')
    y=torch.empty(478,5000,2,device='cuda')
    mu=torch.tensor(stats['mean'],device='cuda')
    sd=torch.tensor(stats['sd'],device='cuda')
    cities=[];j=0
    for i in range(2,7):
        a=np.load(CACHE/f'x{i}.npy',mmap_mode='r')
        for k in range(0,len(a),12):
            chunk=torch.tensor(a[k:k+12],device='cuda')
            x[j+k:j+k+len(chunk)]=normalize(chunk,mu,sd,cfg)
        with np.load(CACHE/f'y{i}.npz') as f:
            y[j:j+len(a)]=torch.tensor(f['y'],device='cuda')
            if i>4:cities.append(f['city'])
        j+=len(a)
    check(j==478 and y[:287,:,0].isfinite().sum().item()==stats['train_n'] and y[287:,:,0].isfinite().sum().item()==stats['validation_n'],'split')
    return x,y,np.vstack(cities),mu,sd
def load(folder):
    ck=torch.load(folder/'best.pt',map_location='cpu',weights_only=True)
    check(ck['ids']==ids and ck['channels']==channels,'schema')
    switch(PANEL)
    net=V6(layout()[0],len(ck['mu']),ck['cfg'])
    net.load_state_dict(ck['state'])
    return net.cuda().eval(),ck
def train(name):
    cfg=OPTIONS[name]
    stats=read_json(RUN/'features.json')
    for file,h in stats['hashes'].items():check(sha(HERE/file)==h,file)
    folder=RUN/name
    folder.mkdir(exist_ok=False)
    torch.manual_seed(cfg['seed'])
    torch.set_float32_matmul_precision('high')
    switch(PANEL)
    net=V6(layout()[0],len(stats['mean']),cfg).cuda()
    cfg=dict(cfg,device=torch.cuda.get_device_name(),torch=str(torch.__version__),params=sum(p.numel() for p in net.parameters()),
             source_hash=sha(HERE/'train_v6_smooth.py'),stats_hash=sha(RUN/'features.json'),split=287,batch=12)
    save(folder/'config.json',cfg)
    x,y,city,mu,sd=data(stats,cfg)
    obs=y[287:,:,0].cpu().numpy()
    log(folder,stage='loaded',settings=cfg)
    local=[p for n,p in net.named_parameters() if n.split('.')[0] in ['local','head','gate','mix']]
    spatial=[p for p in net.parameters() if all(p is not q for q in local)]
    opt=torch.optim.AdamW(local,lr=.0022,weight_decay=.014,fused=True)
    sched=torch.optim.lr_scheduler.CosineAnnealingLR(opt,cfg['warm'],eta_min=.00018)
    flat=x[:287].flatten(0,1);tar=y[:287].flatten(0,1)
    valid=tar[:,0].isfinite().nonzero().flatten()
    for e in range(cfg['warm']):
        net.train()
        for ix in valid[torch.randperm(len(valid),device='cuda')].split(8192):
            opt.zero_grad(set_to_none=True)
            raw,aux=net(flat[ix],warm=True)
            loss(raw,tar[ix],aux,cfg).backward()
            torch.nn.utils.clip_grad_norm_(local,4.,error_if_nonfinite=True)
            opt.step()
        sched.step()
        if e in (0,7,cfg['warm']-1):
            z=predict(net,x[287:],True)
            log(folder,warm=e+1,val=score(obs,calibrated(z,city,0,1)))
    opt=torch.optim.AdamW([dict(params=local,lr=cfg['lr']),dict(params=spatial,lr=cfg['space_lr'])],
                          weight_decay=.02,fused=True)
    sched=torch.optim.lr_scheduler.CosineAnnealingLR(opt,cfg['epochs'],eta_min=.000008)
    from copy import deepcopy
    ema=deepcopy(net).eval().requires_grad_(False)
    best=float('inf')
    for e in range(1,cfg['epochs']+1):
        t=time.monotonic();net.train()
        total=0
        for step,ix in enumerate(torch.randperm(287,device='cuda').split(12)):
            opt.zero_grad(set_to_none=True)
            with torch.autocast('cuda',dtype=torch.bfloat16):raw,aux=net(x[ix])
            v=loss(raw,y[ix],aux,cfg)
            v.backward()
            if e==1 and step==0:
                log(folder,grad_attention=net.blocks[0].qkv.weight.grad.norm().item(),grad_gate=net.gate.weight.grad.norm().item(),
                    grad_routers=[b.ff.router.weight.grad.norm().item() for b in net.blocks if b.expert])
            torch.nn.utils.clip_grad_norm_(net.parameters(),2.,error_if_nonfinite=True)
            opt.step();total=total+v.detach()
            with torch.no_grad():torch._foreach_lerp_(list(ema.parameters()),[p.detach() for p in net.parameters()],.035)
        sched.step()
        z=predict(ema,x[287:])
        m=score(obs,calibrated(z,city,0,1))
        if rank(m)<best:
            best,be=rank(m),e
            torch.save(dict(state=ema.state_dict(),cfg=cfg,epoch=e,ids=ids,channels=channels,mu=mu.cpu(),sd=sd.cpu(),
                            trained_at=datetime.now(timezone.utc).isoformat()),folder/'saving.tmp')
            os.replace(folder/'saving.tmp',folder/'best.pt')
        log(folder,epoch=e,best=be,loss=float(total)/24,val=m,seconds=round(time.monotonic()-t,2),peak_mb=round(torch.cuda.max_memory_allocated()/2**20))
        if e-be>=10:break
    del ema,net,local,spatial,opt,sched,tar,flat,raw,aux,v
    net,ck=load(folder)
    z=predict(net,x[287:])
    loads=[b.ff.last_load.tolist() for b in net.blocks if b.expert]
    ablated=predict(net,x[287:],True)
    np.savez_compressed(folder/'validation.npz',raw=z,ablated=ablated,city=city,obs=obs)
    log(folder,stage='complete',best=be,sha256=sha(folder/'best.pt'),router_load_last_batch=loads)
if __name__=='__main__':train(sys.argv[1])
