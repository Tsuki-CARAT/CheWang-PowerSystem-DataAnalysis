"""Spatial Swin-MoE over a pooled geographic lattice, with a per-grid skip decoder."""
import torch
from torch import nn
from torch.nn import functional as F
from network import TopKMoE

SIDE = 16
WIN = 8


def tiles(x):
    b, h, w, d = x.shape
    return x.reshape(b,h//WIN,WIN,w//WIN,WIN,d).transpose(2,3).reshape(-1,64,d)


class Block(nn.Module):
    def __init__(self, d, shifted, expert, drop):
        super().__init__()
        self.shift = 4 if shifted else 0
        self.drop = drop
        self.norm1 = nn.LayerNorm(d)
        self.norm2 = nn.LayerNorm(d)
        self.qkv = nn.Linear(d,3*d)
        self.out = nn.Linear(d,d)
        self.expert = expert
        self.ff = TopKMoE(d,4,2,0.) if expert else nn.Sequential(
            nn.Linear(d,2*d), nn.GELU(), nn.Linear(2*d,d))
        self.bias = nn.Parameter(torch.zeros(225,4))
        xy = torch.stack(torch.meshgrid(torch.arange(8),torch.arange(8),indexing='ij')).flatten(1)
        dy, dx = xy[:,:,None]-xy[:,None,:]+7
        self.register_buffer('rel',dy*15+dx)
        # Mask links that would wrap across opposite edges of Shanghai.
        axis = (torch.arange(SIDE)+self.shift)//SIDE
        labels = tiles((axis[:,None]*2+axis[None,:])[None,:,:,None]).squeeze(-1)
        self.register_buffer('mask',(labels[:,None,:]!=labels[:,:,None]).float()[:,None]*-10000)

    def path(self,x):
        if not self.training or not self.drop:
            return x
        return x*x.new_empty((x.shape[0],1,1,1)).bernoulli_(1-self.drop)/(1-self.drop)

    def forward(self,x):
        b,h,w,d = x.shape
        z = self.norm1(x).roll((-self.shift,)*2,(1,2))
        q,k,v = self.qkv(tiles(z)).reshape(b,4,64,3,4,d//4).permute(3,0,1,4,2,5)
        bias = self.bias[self.rel].permute(2,0,1)+self.mask
        a = F.scaled_dot_product_attention(q,k,v,attn_mask=bias.to(q.dtype))
        z = a.transpose(-3,-2).reshape(b,2,2,8,8,d).transpose(2,3).reshape(b,h,w,d)
        x = x+self.path(self.out(z.roll((self.shift,)*2,(1,2))))
        z = self.norm2(x)
        if self.expert:
            z, balance = self.ff(z.flatten(1,2))
            z = z.reshape_as(x)
        else:
            z, balance = self.ff(z), x.new_zeros(())
        return x+self.path(z), balance


class SpatialFusion(nn.Module):
    def __init__(self, regions, n_inputs, dim=512, depth=24):
        super().__init__()
        self.register_buffer('regions',regions.long())
        self.register_buffer('counts',torch.bincount(regions,minlength=1024).clamp_min(1).float())
        self.local = nn.Sequential(nn.Linear(n_inputs,128),nn.SiLU(),nn.Linear(128,128),nn.SiLU())
        self.patch = nn.Conv2d(128,dim,2,stride=2)
        self.blocks = nn.ModuleList(Block(dim,i%2,(i+1) in (5,11,17,23),.2*i/max(1,depth-1))
                                    for i in range(depth))
        self.decode = nn.Sequential(nn.GroupNorm(1,dim),nn.ConvTranspose2d(dim,128,2,stride=2))
        self.head = nn.Sequential(nn.Linear(256,128),nn.SiLU(),nn.Linear(128,82))
        nn.init.normal_(self.head[-1].weight,std=.001)
        nn.init.zeros_(self.head[-1].bias)

    def forward(self,features):
        b = features.shape[0]
        local = self.local(features)
        lattice = features.new_zeros(b,1024,128).index_add_(1,self.regions,local.float())
        lattice = (lattice/self.counts[None,:,None]).transpose(1,2).reshape(b,128,32,32)
        z = self.patch(lattice).permute(0,2,3,1)
        balance = features.new_zeros(())
        for block in self.blocks:
            z, aux = block(z)
            balance = balance+aux
        context = self.decode(z.permute(0,3,1,2)).flatten(2).transpose(1,2)[:,self.regions]
        return self.head(torch.cat((local,context),-1)).float(), balance/4
