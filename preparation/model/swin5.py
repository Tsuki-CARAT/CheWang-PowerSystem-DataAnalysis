"""Single spatial Swin-MoE with a local skip and a conditional load decoder."""
import json
import numpy as np
import torch
from torch import nn
from demand import HERE, DATA, build, read, truth, score
from spatial import SpatialFusion

RUN = HERE/'runs'/'swin-v5'


def layout():
    info = json.loads((DATA/'panel.json').read_text(encoding='utf8'))
    xy = np.array([list(map(int,g.split('_'))) for g in info['ids']])
    ij = (xy-xy.min(0))*32//(xy.max(0)-xy.min(0)+1)
    return torch.as_tensor(ij[:,1]*32+ij[:,0]),info


def frame(day):
    x,bad = read(day)
    return np.where(bad[:,:,None],np.nan,x)


def assemble(hist,lag):
    # One completed 82-channel frame, followed by prior-day summaries.
    a = np.log1p(np.nan_to_num(lag).clip(0))
    missing = np.isnan(lag).mean(-1,keepdims=True,dtype='f')
    return np.concatenate([a,missing,hist],axis=-1)


def history(day):
    a,city = build(day,True)
    x = a.reshape(96,-1,a.shape[1])
    # Saturate observation-count covariates at the training history length.
    x[:,:,34:36] = np.minimum(x[:,:,34:36],np.log(4))
    return x,city


def batch(day):
    a,city = history(day)
    lag = np.concatenate([frame(day-1)[-1:],frame(day)[:-1]])
    return assemble(a,lag),city


class SwinLoad(SpatialFusion):
    def __init__(self,regions,n,dim=512):
        super().__init__(regions,128,dim=dim,depth=24)
        self.local = nn.Sequential(nn.Linear(n,192),nn.SiLU(),nn.Linear(192,128),nn.SiLU())
        self.head = nn.Sequential(nn.Linear(256,96),nn.SiLU(),nn.Linear(96,3))
        self.norm = nn.LayerNorm(128)

    def forward(self,x,warm=False,ablate=False):
        b = x.size(0)
        local = self.local(x)
        aux = x.new_zeros(())
        if warm:
            ctx = torch.zeros_like(local)
        else:
            geo = x.new_zeros(b,1024,128).index_add_(1,self.regions,local.float())
            geo = geo/self.counts[None,:,None]
            z = self.patch(geo.transpose(1,2).reshape(b,128,32,32)).permute(0,2,3,1)
            for block in self.blocks:
                z,cost = block(z)
                aux = aux+cost*.25
            ctx = self.decode(z.permute(0,3,1,2)).flatten(2).transpose(1,2)
            ctx = self.norm(ctx.float())[:,self.regions] * .15
            if ablate:
                ctx = torch.zeros_like(ctx)
        raw = self.head(torch.cat([local,ctx],-1)).float()
        return (raw.clamp(-6,7)+1.).clamp(max=7).exp(),aux


def normalize(x,mu,sd):
    z = ((x-mu)/sd).clamp(-5,5)
    # Lag features are noisier than prior-day aggregates in this short panel.
    z[...,:83] *= .15
    return z


def objective(raw,y,aux):
    mu,med,cars = raw.unbind(-1)
    kw,n = y.unbind(-1)
    def masked(v,target):
        ok = target.isfinite()
        return (v*ok).sum()/ok.sum().clamp_min(1)
    k = kw.nan_to_num()
    loss = masked(((med-k).square()+.09).sqrt()+.48*(mu-k).square()/(mu.detach()+5),kw)
    return loss + .6*masked((cars-n.nan_to_num()).square()/(cars.detach()+1),n)+.03*aux


def calibrated(out,city,w,power):
    mu,med = out[...,0],out[...,1]
    pred = w*mu+(1-w)*med
    mean = pred.mean(-1,keepdims=True)
    scale = pred.clip(.001)**power
    delta = (city-mean)*scale/scale.mean(-1,keepdims=True)
    v = (pred+delta).clip(0)
    return v*city/v.mean(-1,keepdims=True).clip(.0001)


def rank(m):
    return m['WAPE'] + .012*m['RMSE'] + .2*m['city_WAPE']


@torch.no_grad()
def predict(net,x,ablate=False):
    net.eval()
    with torch.autocast('cuda',dtype=torch.bfloat16,enabled=x.is_cuda):
        return torch.cat([net(z,ablate=ablate)[0] for z in x.split(12)]).cpu().numpy()


def load_model(device='cuda'):
    ck = torch.load(RUN/'best.pt',map_location='cpu',weights_only=True)
    regions,info = layout()
    if info['ids']!=ck['ids'] or info['channels']!=ck['channels']:
        raise ValueError('Panel changed')
    net = SwinLoad(regions,len(ck['mu']))
    net.load_state_dict(ck['state'])
    return net.to(device).eval(),ck
