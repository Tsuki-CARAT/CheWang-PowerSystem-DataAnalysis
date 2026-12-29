"""Serve v4 for the course replay day, with a fresh one-step lag update."""
import json
from datetime import timedelta
import numpy as np
import torch
from demand import OUT, DATA, read, build, network
from predictor import START
from select_demand import balance, digest
from rolling_demand import rolling_pick


def verify():
    issued = json.loads((OUT/'issued.json').read_text())
    cfg = json.loads((OUT/'h1.json').read_text())
    for name,h in issued['hashes'].items():
        if digest(OUT/name)!=h:
            raise ValueError('Inconsistent day-ahead artifacts')
    for tag,h in cfg['hashes'].items():
        if digest(OUT/f'{tag}.pt')!=h:
            raise ValueError('Inconsistent rolling weights')
    return cfg


class DemandPredictor:
    def __init__(self):
        cfg = verify()
        self.weight = rolling_pick(cfg)['lag_weight']
        self.info = json.loads((DATA/'panel.json').read_text(encoding='utf8'))
        self.index = {g:i for i,g in enumerate(self.info['ids'])}
        with np.load(OUT/'forecast.npz') as z:
            self.cars = z['charging_vehicle']
            assert z['grid_id'].tolist()==self.info['ids']
        self.blind = np.load(OUT/'blind.npy')
        self.a,self.city = build(7,False)
        self.models = []
        for tag in cfg['tags']:
            ck = torch.load(OUT/f'{tag}.pt',map_location='cpu',weights_only=True)
            net = network(len(ck['mu']),ck['width'])
            net.load_state_dict(ck['net'])
            self.models.append((net.eval(),ck['mu'],ck['sd']))

    @torch.inference_mode()
    def rollout(self,t,indices,updates,steps=4):
        i = t+1-576
        if not 0<=i<96:
            raise ValueError('Date unavailable')
        x,bad = read(t//96+1)
        source = np.where(bad[t%96,:,None],np.nan,x[t%96])
        source[indices] = updates
        a = self.a.reshape(96,5000,-1)[i]
        lag = np.log1p(np.nan_to_num(source).clip(0))
        batch = torch.from_numpy(np.column_stack((a,lag)))
        outputs = []
        for net,mu,sd in self.models:
            pred = net(((batch-mu)/sd).clamp(-6,6)).clamp(-5,7).exp()
            outputs.append(pred.numpy().T[:,None,:])
        z = balance(np.mean(outputs,axis=0),self.city[i:i+1],'median',0)[0]
        p = self.blind[i]*(1-self.weight)+self.weight*z
        if not np.isfinite(p).all():
            raise FloatingPointError('Invalid load')
        # Do not read future frames to populate warning leads 2-4.
        rows = []
        for j in range(i,min(96,i+steps)):
            load = p if j==i else self.blind[j]
            rows.append((START+timedelta(minutes=15*(576+j)),load[indices],self.cars[j,indices]))
        return rows
