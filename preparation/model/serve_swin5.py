"""Bounded replay of the fixed September 7 course partition."""
from datetime import timedelta
from functools import lru_cache
import hashlib
import json
import os
from threading import Lock
import numpy as np
import torch
from predictor import START
from swin5 import RUN, layout, history, assemble, normalize, calibrated, predict, read, load_model

VERSION = 'cpw-swin-v5'
FILES = ('best.pt','selected.json','metrics.json','forecast.npz','config.json')
LOCK = Lock()


def signature():
    return tuple((s.st_size,s.st_mtime_ns) for s in ((RUN/f).stat() for f in FILES))


@lru_cache(maxsize=1)
def checked(key):
    cfg = json.loads((RUN/'selected.json').read_text())
    report = json.loads((RUN/'metrics.json').read_text())
    with (RUN/'best.pt').open('rb') as stream:
        h = hashlib.sha256()
        for part in iter(lambda: stream.read(2**20),b''):
            h.update(part)
    if (h.hexdigest()!=cfg['sha256'] or report['best_epoch']!=cfg['epoch']
            or report['model_version']!=VERSION or report['placeholder']
            or report['date']!='2026-09-07' or report['horizon']!=1):
        raise ValueError('Mismatch in v5 artifacts')
    return cfg,report


def previous(slots):
    # slots are zero-based targets. Use the preceding frame only.
    result = np.empty((len(slots),5000,82),dtype='f')
    for d,mask in ((6,slots==0),(7,slots>0)):
        if mask.any():
            x,bad = read(d)
            k = slots[mask]-1
            result[mask] = np.where(bad[k,:,None],np.nan,x[k])
    return result


class SwinService:
    def __init__(self,device='cpu'):
        self.cfg,r = checked(signature())
        self.net,ck = load_model(device)
        if ck['trained_at']!=r['trained_at'] or ck['epoch']!=self.cfg['epoch']:
            raise ValueError('Model version mismatch')
        self.device = device
        self.mu,self.sd = ck['mu'].to(device),ck['sd'].to(device)
        _,self.info = layout()
        self.index = {g:i for i,g in enumerate(self.info['ids'])}
        self.hist,self.city = history(7)
        # Last training weekday is available at every issue time.
        self.proxy,self.bad = read(4)

    def steps(self,slots,lag,steps=4):
        if not 1<=steps<=4 or slots.min()<0 or slots.max()+steps>96:
            raise ValueError('Outside replay horizon')
        for j in range(steps):
            k = slots+j
            a = assemble(self.hist[k],lag)
            x = normalize(torch.as_tensor(a,device=self.device),self.mu,self.sd)
            out = predict(self.net,x)
            kw = calibrated(out,self.city[k],self.cfg['weight'],self.cfg['power'])
            if not np.isfinite(kw).all() or not np.isfinite(out[...,2]).all():
                raise FloatingPointError('Nonfinite output')
            yield kw,out[...,2]
            if j+1<steps:
                lag = np.where(self.bad[k,:,None],np.nan,self.proxy[k])
                lag[:,:,0] = kw

    def rollout(self,t,indices,updates):
        i = t+1-576
        if not 0<=i<96:
            raise ValueError('No v5 data')
        slots = np.array([i])
        lag = previous(slots)
        lag[0,indices] = updates
        rows = []
        for j,(kw,cars) in enumerate(self.steps(slots,lag,min(4,96-i))):
            stamp = START+timedelta(minutes=15*(576+i+j))
            rows.append((stamp,kw[0,indices],cars[0,indices]))
        return rows


@lru_cache(maxsize=1)
def cached(key):
    return SwinService(os.getenv('CPW_DEVICE','cpu'))


def service():
    with LOCK:
        return cached(signature())
