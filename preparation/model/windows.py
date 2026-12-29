"""Causal features keyed by the target time. No future availability flags enter X."""
import json
from pathlib import Path
import numpy as np
import torch

HERE = Path(__file__).resolve().parent
DATA = HERE/'runs'/'panel-v3'
RUN = HERE/'runs'/'spatial-v3'
TRAIN = slice(0,288)
VAL = slice(288,480)
TEST = slice(480,576)


def history(a, width):
    def sums(z):
        acc = np.vstack([np.zeros((1,a.shape[1])),np.cumsum(z,axis=0,dtype='float64')])
        return acc[96:-1]-acc[96-width:-1-width]
    count = sums(np.isfinite(a))
    clean = np.nan_to_num(a)
    mean = sums(clean)/count.clip(1)
    sd = np.sqrt(np.maximum(0,sums(clean*clean)/count.clip(1)-mean**2))
    return mean.astype('f'),sd.astype('f'),(count/width).astype('f')


def prepare(days, stats=None, device='cpu'):
    meta = json.loads((DATA/'panel.json').read_text(encoding='utf8'))
    fn = json.loads((HERE/'feature_contract.json').read_text(encoding='utf8'))
    assert meta['channels'] == sum([fn['groups'][k] for k in ('power','pile','vehicle')],[])
    ids = meta['ids']
    xy = np.array([list(map(int,g.split('_'))) for g in ids])
    xy = (xy-xy.min(0))*32//(xy.max(0)-xy.min(0)+1)
    regions = torch.tensor(xy[:,1]*32+xy[:,0],dtype=torch.long)
    raw = np.concatenate([np.load(DATA/f'2026090{i}.npy') for i in range(1,days+1)])
    dirty = np.concatenate([np.load(DATA/f'2026090{i}-dirty.npy') for i in range(1,days+1)])
    actual = raw[96:,:,0].copy()
    raw[dirty] = np.nan
    a = raw[:,:,0]
    if stats is None:
        assert days == 6
        fit = raw[96:384]
        mean = np.nanmean(fit,axis=(0,1),dtype='float64').astype('f')
        std = np.nanstd(fit,axis=(0,1),dtype='float64').astype('f')
        std[std < .001] = 1.
        stats = dict(mean=mean.tolist(),std=std.tolist(),fit_split='train')
    mean, std = [np.array(stats[k],dtype='f') for k in ('mean','std')]
    source = raw[95:-1]
    m4,s4,c4 = history(a,4)
    m96,s96,c96 = history(a,96)
    lag96 = a[:-96]
    lag4 = a[92:-4]
    missing = np.isnan(source).mean(-1,dtype='f')
    # Whole-side missingness is distinct from sparse individual vehicle types.
    masks = []
    for i in range(1,days+1):
        with np.load(DATA/f'quality-2026090{i}.npz') as quality:
            masks.append(quality['missing_15min'])
    available = ~np.concatenate(masks)[95:-1] & ~dirty[95:-1]
    base = .5*m96+.25*m4+.25*np.where(np.isfinite(lag96),lag96,m96)
    base = np.where(c4>0,base,m96)
    ti = np.arange(96,len(raw))[:,None]
    phase = ti*2*np.pi/96
    x = np.empty((*a[96:].shape,96),dtype='f')
    x[:,:,:82] = (source-mean)/std
    for i,arr in enumerate((lag4/std[0],lag96/std[0],m4/std[0],s4/std[0],c4,m96/std[0],
                            s96/std[0],c96,missing,np.isfinite(source[:,:,0]),np.sin(phase),
                            np.cos(phase),((ti//96+1)%7>=5),base/std[0])):
        x[:,:,82+i] = arr
    np.nan_to_num(x,copy=False)
    np.clip(x,-20,20,out=x)
    y = (raw[96:]-mean)/std
    y[:,:,:3] = (raw[96:,:,:3]-np.nan_to_num(source[:,:,:3],nan=0))/std[:3]
    y[:,:,0] = (raw[96:,:,0]-base)/std[0]
    valid = available & np.isfinite(y[:,:,0])
    y[~valid] = np.nan
    return dict(x=torch.from_numpy(x).to(device),y=torch.from_numpy(y).to(device),
                base=torch.from_numpy(base).to(device),scale=float(std[0]),actual=actual,
                valid=valid,available=available,source=source,dirty=dirty[96:],regions=regions,
                missing=missing,stats=stats,meta=meta,lag96=lag96)


def loss_fn(pred,y,aux):
    mask = y.isfinite()
    err = (pred-y.nan_to_num()).square()*mask
    def group(start,end):
        return err[:,:,start:end].sum()/mask[:,:,start:end].sum().clamp_min(1)
    return group(0,1)+.05*(group(1,3)+group(3,52)+group(52,82))+.01*aux


@torch.no_grad()
def forecast(net,data,span,full=False):
    net.eval()
    out = []
    for t in range(span.start,span.stop,4):
        idx = slice(t,min(span.stop,t+4))
        with torch.autocast('cuda',dtype=torch.bfloat16,enabled=data['x'].is_cuda):
            pred,_ = net(data['x'][idx])
        pred = pred.float()
        pred[:,:,0] = (data['base'][idx]+pred[:,:,0]*data['scale']).clamp_min(0)
        out.append((pred if full else pred[:,:,0]).cpu().numpy())
    result = np.concatenate(out)
    if not np.isfinite(result).all():
        raise FloatingPointError('Non-finite output')
    result[~data['available'][span]] = np.nan
    return result
