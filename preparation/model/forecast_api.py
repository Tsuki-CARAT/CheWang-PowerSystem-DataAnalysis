"""Local P4 service. Use Uvicorn with --app-dir preparation/model."""
import json
import datetime as dt
import os
from functools import lru_cache
from typing import Literal
import numpy as np
from fastapi import FastAPI,HTTPException,Query
from pydantic import BaseModel,Field,FiniteFloat,model_validator
from predictor import Predictor,START,risk
from windows import RUN
from score_spatial import metrics
from demand import OUT
from demand_predictor import DemandPredictor, verify

from serve_swin5 import VERSION, RUN as V5, checked, signature, service
import csv
import logging

app = FastAPI(title='CPW P4',version='5')


class Request(BaseModel):
    data_date: dt.date
    slot: int = Field(ge=1,le=96,strict=True)
    horizon: Literal[1]
    grid_ids: list[str] = Field(min_length=1,max_length=5000)
    features: list[list[FiniteFloat]] = Field(min_length=1,max_length=5000)
    model_version: str = VERSION

    @model_validator(mode='after')
    def sizes(self):
        if len(set(self.grid_ids))!=len(self.features) or len(self.grid_ids)!=len(self.features):
            raise ValueError('Expected one row per unique grid')
        if any(len(row)!=82 for row in self.features):
            raise ValueError('Expected exactly 82 channels')
        x = np.asarray(self.features)
        if (x<0).any() or (x>np.finfo('f').max).any() or (x[:,56::5]>100).any():
            raise ValueError('Invalid channel value')
        return self


def unavailable():
    raise HTTPException(503,detail=dict(status='unavailable',data_unavailable=True,placeholder=False))


def report(version=VERSION):
    if version==VERSION:
        try:
            return checked(signature())[1]
        except (OSError,ValueError,KeyError):
            unavailable()
    if version=='cpw-demand-v4':
        try:
            verify()
            r = json.loads((OUT/'metrics.json').read_text(encoding='utf8'))
            if r['model_version']!=version or not (OUT/'forecast.npz').is_file():
                unavailable()
            return r
        except (OSError,ValueError,KeyError):
            unavailable()
    if version!='cpw-spatial-v3' or not all((RUN/f).is_file() for f in ['best.pt','metrics.json','forecast.npz','finished.json']):
        unavailable()
    return json.loads((RUN/'metrics.json').read_text(encoding='utf8'))


@lru_cache(maxsize=1)
def load_demand(trained_at):
    return DemandPredictor()


@lru_cache(maxsize=1)
def load(trained_at):
    model = Predictor(device=os.getenv('CPW_DEVICE','cpu'))
    if model.contract['model_version']!='cpw-spatial-v3' or model.trained_at!=trained_at:
        unavailable()
    return model


@app.get('/health')
def health(model_version:str=VERSION):
    return dict(status='ok',model_version=report(model_version)['model_version'])


@app.post('/api/forecast/predict')
def predict(body: Request,queue:float=Query(.8,gt=0,le=1)):
    if queue!=.8:
        logging.getLogger('uvicorn.error').info('queue trial predict %s/%d threshold=%s',body.data_date,body.slot,queue)
    r = report(body.model_version)
    demand = body.model_version=='cpw-demand-v4'
    t = (body.data_date-START.date()).days*96+body.slot-1
    if not 95<=t<672 or body.model_version!=r['model_version']:
        unavailable()
    v5 = body.model_version==VERSION
    if v5 and not 575<=t<=670:
        unavailable()
    try:
        model = service() if v5 else (load_demand if demand else load)(r['trained_at'])
        if not all(g in model.index for g in body.grid_ids):
            raise HTTPException(422,'Unknown grid')
        idx = [model.index[g] for g in body.grid_ids]
        rollout = model.rollout(t,idx,np.asarray(body.features,dtype='f'))
    except (OSError,ValueError,RuntimeError,FloatingPointError,KeyError,EOFError):
        unavailable()
    results = []
    q05,q95 = r['error_band']['grid']
    for j,i in enumerate(idx):
        alerts = []
        for stamp,loads,cars in rollout:
            levels = risk(loads[j],cars[j],model.info['capacity'][i],model.info['pile_count'][i],queue)
            alerts.append(dict(target=stamp,charge_load_kw=float(loads[j]),
                               pred_charging_vehicle=float(cars[j]),**levels))
        value = alerts[0]['charge_load_kw']
        results.append(dict(grid_id=body.grid_ids[j],charge_load_kw=value,lower_kw=max(0,value+q05),
                            upper_kw=max(0,value+q95),risk_level=alerts[0]['risk_level'],alerts=alerts))
    return dict(data_date=body.data_date,slot=body.slot,horizon=1,model_version=r['model_version'],
                trained_at=r['trained_at'],placeholder=False,missing_rate=0.,predictions=results,
                trace=dict(source='local_ods + request',partition=str(body.data_date),feature_schema=r['feature_schema'],
                           history_slots=576 if demand or v5 else 96,
                           steps_available=len(rollout),overload_threshold=.9,
                           method=('v5 lag-1, recursive kW + Sep 4 covariates until day end' if v5 else
                                   'lag-1 + blind, leads 2-4 blind until day end, cars historical weekday mean'
                                   if demand else 'recursive warnings, one-step intervals'),missing_rate=0.,
                           queue_threshold=queue,interval=r['error_band']['method']))


@app.get('/api/forecast/series')
def series(date:dt.date,grid_id:str,model_version:str=VERSION,start_slot:int=Query(1,ge=1,le=96),
           end_slot:int=Query(96,ge=1,le=96),horizon:int=Query(1,ge=1,le=1)):
    if start_slot>end_slot:
        raise HTTPException(422,'Invalid interval')
    r = report(model_version)
    if date.isoformat()!=r['date']:
        unavailable()
    run = V5 if model_version==VERSION else OUT if model_version=='cpw-demand-v4' else RUN
    with np.load(run/'forecast.npz',allow_pickle=False) as z:
        rows = np.flatnonzero(z['grid_id']==grid_id)
        if len(rows)!=1:
            raise HTTPException(422,'Unknown grid')
        sl = slice(start_slot-1,end_slot)
        data = {k:z[k][sl,rows[0]] for k in ('pred','actual','lower','upper','scored','dirty','baseline')}
        if model_version==VERSION:
            data['cars'] = z['charging_vehicle'][sl,rows[0]]
            data['missing'] = z['missing_rate'][sl,rows[0]]
    m = data['scored']
    points = []
    for j in range(len(m)):
        pt = {k:float(data[k][j]) if np.isfinite(data[k][j]) else None for k in ('pred','actual','lower','upper')}
        if model_version==VERSION:
            pt.update(baseline=float(data['baseline'][j]),pred_charging_vehicle=float(data['cars'][j]),
                      missing_rate=float(data['missing'][j]),fault=69<=start_slot+j<=80)
        points.append(dict(slot=start_slot+j,scored=bool(m[j]),dirty=bool(data['dirty'][j]),
                           data_unavailable=pt['pred'] is None,**pt))
    quality = {}
    if m.any():
        quality = metrics(data['actual'][m],data['pred'][m])
        quality['baseline_wape'] = metrics(data['actual'][m],data['baseline'][m])['WAPE']
    return dict(date=date,grid_id=grid_id,points=points,metrics=quality,horizon=horizon,placeholder=False,
                data_unavailable=all(pt['data_unavailable'] for pt in points),
                trained_at=r['trained_at'],updated_at=r['evaluated_at'],model_version=r['model_version'],
                trace=dict(source='local_ods',partition=r['date'],feature_schema=r['feature_schema'],
                           interval=r['error_band']['method']))


@app.get('/api/forecast/city')
def city(date:dt.date):
    r = report()
    if date.isoformat()!=r['date']:
        unavailable()
    try:
        with (V5/'series.csv').open(encoding='utf8') as f:
            rows = [{k:(v if k=='p96' else int(v) if k in ('target_slot','n_scored','n_predicted','fault')
                        else float(v)) for k,v in row.items()} for row in csv.DictReader(f)]
        if len(rows)!=96:
            unavailable()
        return dict(date=date,model_version=VERSION,placeholder=False,points=rows,
                    metrics=r['model'],baseline=r['grid_slot_mean'],error_band=r['error_band'])
    except (ValueError,KeyError,OSError):
        unavailable()


@app.get('/api/forecast/alerts')
def warnings(date:dt.date,slot:int=Query(ge=1,le=96),queue:float=Query(.8,gt=0,le=1),
             limit:int=Query(200,ge=1,le=5000)):
    """slot is the first target. Later leads share its issue time."""
    if queue!=.8:
        logging.getLogger('uvicorn.error').info('queue trial alerts %s/%d threshold=%s',date,slot,queue)
    r = report()
    if date.isoformat()!=r['date']:
        unavailable()
    try:
        from demand import DATA
        info = json.loads((DATA/'panel.json').read_text(encoding='utf8'))
        with np.load(V5/'warnings.npz') as z:
            kw,cars = z['load'],z['cars']
        with np.load(V5/'forecast.npz') as z:
            if z['grid_id'].tolist()!=info['ids']:
                unavailable()
            kw[0],cars[0] = z['pred'],z['charging_vehicle']
    except (OSError,KeyError,ValueError):
        unavailable()
    steps = []
    for j in range(min(4,97-slot)):
        k = slot-1+j
        a,b = kw[j,k],cars[j,k]
        valid = np.isfinite(a)&np.isfinite(b)
        overload = valid & (a>.9*np.asarray(info['capacity']))
        waiting = valid & (b>queue*np.asarray(info['pile_count']))
        hits = np.r_[np.flatnonzero(overload),np.flatnonzero(waiting&~overload)]
        alerts = [dict(grid_id=info['ids'][i],charge_load_kw=float(a[i]),pred_charging_vehicle=float(b[i]),
                       **risk(a[i],b[i],info['capacity'][i],info['pile_count'][i],queue)) for i in hits[:limit]]
        steps.append(dict(target_slot=k+1,minutes=15*(j+1),overload=int(overload.sum()),
                          queue=int(waiting.sum()),missing=int((~valid).sum()),total=len(hits),alerts=alerts))
    return dict(date=date,model_version=VERSION,placeholder=False,first_target_slot=slot,
                overload_threshold=.9,queue_threshold=queue,steps=steps)
