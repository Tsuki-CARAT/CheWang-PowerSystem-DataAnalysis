"""Single-checkpoint spatial Swin-MoE, one ordered 82-vector per grid and H1."""
import numpy as np
import torch
from torch import nn
from spatial import SpatialFusion
from full82_data import info,check

def regions():
    xy=np.asarray([list(map(int,g.split("_"))) for g in info()["ids"]])
    uv=(xy-xy.min(0))*32//(xy.max(0)-xy.min(0)+1)
    return torch.as_tensor(uv[:,1]*32+uv[:,0])


class Full82(SpatialFusion):
    def __init__(self,stats,index=None,dim=512,depth=24):
        super().__init__(regions() if index is None else index,128,dim=dim,depth=depth)
        self.local=nn.Sequential(nn.Linear(230,192),nn.SiLU(),nn.Linear(192,128),nn.SiLU())
        self.norm=nn.LayerNorm(128)
        self.hidden=nn.Sequential(nn.Linear(256,128),nn.SiLU())
        self.head=nn.Linear(128,82)
        self.extra=nn.Sequential(nn.Linear(82,96),nn.SiLU(),nn.Linear(96,81))
        nn.init.zeros_(self.extra[-1].weight)
        nn.init.zeros_(self.extra[-1].bias)
        for k in ["x_mean","x_sd","y_log_mean","y_log_sd"]:
            self.register_buffer(k,torch.tensor(stats[k],dtype=torch.float32))
        # Learn retention of the previous observation, initialized by domain.
        keep=torch.full((81,),.1)
        keep[0:2]=.85
        keep[2:50:4]=.98
        keep[4:50:4]=.85
        self.persistence=nn.Parameter(torch.logit(keep))
        self.register_buffer("soc",torch.arange(82).remainder(5).eq(1)&(torch.arange(82)>=56))

    def forward(self,x,warm=False):
        # x contains log(1+lag) and causal statistics. Internal imputation is never output as an observation.
        z=((x-self.x_mean)/self.x_sd).clamp(-5,5)
        local=self.local(torch.cat([.15*z[...,:83],z[...,83:]],-1))
        aux=x.new_zeros(())
        if warm:
            ctx=torch.zeros_like(local)
        else:
            b=x.size(0)
            geo=x.new_zeros(b,1024,128).index_add_(1,self.regions,local.float())
            geo=geo/self.counts[None,:,None]
            a=self.patch(geo.transpose(1,2).reshape(b,128,32,32)).permute(0,2,3,1)
            for block in self.blocks:
                a,cost=block(a)
                aux=aux+cost*.25
            ctx=self.decode(a.permute(0,3,1,2)).flatten(2).transpose(1,2)
            ctx=.15*self.norm(ctx.float())[:,self.regions]
        out=self.head(self.hidden(torch.cat([local,ctx],-1))).float()
        other=out[...,1:]+self.extra(z[...,:82]).float()
        # Dedicated per-channel scales in physical log space; residuals anchor static/slow channels to lag.
        m=self.y_log_mean[1:]
        prev=x[...,1:82]
        log_other=m+self.persistence.sigmoid()*(prev-m)+other*self.y_log_sd[1:]
        log_kw=out[...,:1]+1.0
        return torch.cat([log_kw,log_other],-1),aux

    def physical(self,raw):
        kw=torch.exp(raw[...,:1].clamp(-6,7))
        others=torch.expm1(raw[...,1:].clamp(0,13))
        out=torch.cat([kw,others],-1)
        return torch.where(self.soc,out.clamp_max(100),out)


def objective(raw,y,aux,sd):
    mask=y.isfinite()
    truth=y.nan_to_num()
    kw=raw[...,0].clamp(-6,7).exp()
    delta=kw-truth[...,0]
    a=(delta.square()+.09).sqrt()+.16*delta.square()/(kw.detach()+6)
    load=(a*mask[...,0]).sum()/mask[...,0].sum().clamp_min(1)
    err=(raw[...,1:]-torch.log1p(truth[...,1:]))/sd[1:]
    ok=mask[...,1:]
    values=(err.square()+.04).sqrt()-.2
    axis=tuple(range(values.ndim-1))
    channel=(values*ok).sum(axis)/ok.sum(axis).clamp_min(1)
    # Give each side explicit weight; a dense type cannot drown out the sparse types.
    return load+1.1*channel[:2].mean()+1.8*channel[2:51].mean()+1.3*channel[51:].mean()+.03*aux


def calibrate(p,city,blend,power):
    """Nonnegative city reconciliation uses prior-day summaries only."""
    base=p.astype("d")
    if blend==0:return base
    delta=(city-base.mean(-1,keepdims=True))*blend
    scale=base.clip(.001)**power
    v=(base+delta*scale/scale.mean(-1,keepdims=True)).clip(0)
    return v*(base.mean(-1,keepdims=True)+delta)/v.mean(-1,keepdims=True).clip(.0001)


def apply_public_mask(pred,lag):
    check(pred.shape==lag.shape and pred.shape[-1]==82,"output shape")
    return np.where(np.isfinite(lag),pred,np.nan)


@torch.no_grad()
def infer(net,x,batch=8):
    net.eval()
    output=[]
    for k in range(0,len(x),batch):
        chunk=x[k:k+batch]
        if not isinstance(chunk,torch.Tensor):
            chunk=torch.tensor(chunk,device=net.x_mean.device)
        with torch.autocast("cuda",dtype=torch.bfloat16,enabled=chunk.is_cuda):
            raw,_=net(chunk)
        output.append(net.physical(raw).cpu().numpy())
    return np.concatenate(output)
