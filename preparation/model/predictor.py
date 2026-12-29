"""Inference from a 96-step history, with no future observations during rollout."""
import json
from datetime import datetime,timedelta
from functools import lru_cache
import numpy as np
import torch
from spatial import SpatialFusion
from windows import DATA,RUN,history

START = datetime(2026,9,1)
VEH = np.arange(55,82,5)


def risk(kw,cars,capacity,piles,queue=.8):
    if not np.isfinite([kw,cars]).all():
        return dict(risk_level=None,status='missing',rules=[])
    hits = []
    if kw>capacity*.9:
        hits.append(dict(rule_id='overload',level='p0',threshold=float(capacity*.9),observed=float(kw)))
    if cars>piles*queue:
        hits.append(dict(rule_id='queue',level='p1',threshold=float(piles*queue),observed=float(cars)))
    return dict(risk_level=('critical' if kw>capacity*.9 else 'warning') if hits else 'normal',
                status='ok',rules=hits)


def features(source,loads,ti,mean,std):
    assert len(loads)==96
    # Sentinel is excluded by history(); it stands for an unobserved target.
    a = np.vstack((loads,np.full((1,loads.shape[1]),np.nan,dtype='f')))
    m4,s4,c4 = history(a,4)
    m96,s96,c96 = history(a,96)
    m4,m96 = m4[0],m96[0]
    base = np.where(c4[0]>0,.5*m96+.25*m4+.25*np.where(np.isfinite(a[0]),a[0],m96),m96)
    phase = ti*2*np.pi/96
    x = np.empty((len(source),96),dtype='f')
    x[:,:82] = (source-mean)/std
    for i,v in enumerate((a[-5]/std[0],a[0]/std[0],m4/std[0],s4[0]/std[0],c4[0],m96/std[0],
                          s96[0]/std[0],c96[0],np.isnan(source).mean(1),np.isfinite(source[:,0]),
                          np.sin(phase),np.cos(phase),((ti//96+1)%7>=5),base/std[0])):
        x[:,82+i] = v
    return np.nan_to_num(x).clip(-20,20),base


@lru_cache(maxsize=3)
def day(i):
    dt = f'2026090{i+1}'
    raw = np.load(DATA/f'{dt}.npy',mmap_mode='r')
    with np.load(DATA/f'quality-{dt}.npz') as z:
        return raw,z['dirty'],z['missing_15min']


class Predictor:
    def __init__(self,device='cpu'):
        ck = torch.load(RUN/'best.pt',map_location='cpu',weights_only=True)
        self.contract = ck['meta']
        self.trained_at = ck['trained_at']
        self.info = json.loads((DATA/'panel.json').read_text(encoding='utf8'))
        self.index = {g:i for i,g in enumerate(self.info['ids'])}
        self.mean,self.std = [np.array(self.contract['stats'][k],dtype='f') for k in ('mean','std')]
        self.device = device
        self.model = SpatialFusion(ck['net']['regions'],96)
        self.model.load_state_dict(ck['net'])
        self.model.to(device).eval()

    @torch.inference_mode()
    def rollout(self,t,indices,updates=None,steps=4):
        if not 95<=t<672 or not 1<=steps<=4:
            raise ValueError('Insufficient historical context')
        raw,dirty,missing = day(t//96)
        source = raw[t%96].copy()
        source[dirty[t%96]] = np.nan
        eligible = ~(dirty[t%96]|missing[t%96])
        previous = []
        for i in range(t-95,t):
            r,d,_ = day(i//96)
            previous.append(np.where(d[i%96],np.nan,r[i%96,:,0]))
        if updates is not None:
            source[indices] = updates
            eligible[indices] = True
        loads = np.vstack(previous+[source[:,0]])
        rows = []
        for ahead in range(1,steps+1):
            x,base = features(source,loads,t+ahead,self.mean,self.std)
            with torch.autocast('cuda',dtype=torch.bfloat16,enabled=self.device=='cuda'):
                p,_ = self.model(torch.from_numpy(x[None]).to(self.device))
            delta = p[0].cpu().numpy()*self.std
            est = delta+self.mean
            est[:,:3] = delta[:,:3]+np.nan_to_num(source[:,:3])
            est[:,0] = base+delta[:,0]
            np.maximum(est,0,out=est)
            if not np.isfinite(est).all():
                raise FloatingPointError('Non-finite forecasts')
            est[~eligible] = np.nan
            rows.append((START+timedelta(minutes=15*(t+ahead)),est[indices,0],est[indices][:,VEH].sum(1)))
            # A typed-in prediction is never replaced by the next observed row.
            est[:,3:51:4] = source[:,3:51:4]
            est[:,4:51:4] = np.minimum(est[:,4:51:4],est[:,3:51:4])
            est[:,5:51:4] = est[:,3:51:4]-est[:,4:51:4]
            est[:,56::5] = np.minimum(est[:,56::5],100)
            loads = np.vstack((loads[1:],est[:,0]))
            source = est
        return rows
