"""Validate saved outputs without rerunning the held-out evaluation."""
import csv
import json
import sqlite3
import torch
import numpy as np
from fastapi.testclient import TestClient
from forecast_api import app
from windows import DATA,RUN
from export_ads import export
from score_spatial import metrics


def check():
    torch.set_num_threads(4)
    r = json.loads((RUN/'metrics.json').read_text(encoding='utf8'))
    assert r['placeholder'] is False
    with np.load(RUN/'forecast.npz',allow_pickle=False) as z:
        g,y,p,mask,low,high = [z[k] for k in ('grid_id','actual','pred','scored','lower','upper')]
    assert y.shape==p.shape==(96,5000)
    assert (low[np.isfinite(p)]>=0).all() and (high[np.isfinite(p)]>=low[np.isfinite(p)]).all()
    assert (p[np.isfinite(p)]>=0).all()
    recomputed = metrics(y[mask],p[mask])
    assert recomputed['n']==r['model']['n']
    for key in ('MAE','RMSE','WAPE'):
        np.testing.assert_allclose(recomputed[key],r['model'][key],rtol=1e-12,atol=1e-12)
    assert r['model']['n']==r['fault']['model']['n']+r['outside_fault']['model']['n']==429771
    with (RUN/'series.csv').open(encoding='utf8') as f:
        rows = list(csv.DictReader(f))
        assert len(rows)==96 and sum(int(row['fault']) for row in rows)==12
    conn = sqlite3.connect(RUN/'ads.sqlite')
    for _ in range(2):
        export(conn)
        summary = conn.execute('SELECT count(*),count(charge_load_kw),sum(scored) FROM ads_forecast').fetchone()
        assert summary==(480000,r['available'],r['scored'])
        assert conn.execute('SELECT count(*) FROM ads_forecast_series').fetchone()==(96,)
        assert conn.execute('SELECT count(*) FROM ads_forecast_metrics').fetchone()==(1,)
    conn.close()
    client = TestClient(app)
    assert client.get('/health').status_code==200
    # A validation-day input for live inference, independent of the held-out replay.
    raw = np.load(DATA/'20260905.npy',mmap_mode='r')[31]
    with np.load(DATA/'quality-20260905.npz') as q:
        valid = ~q['dirty'][31] & ~q['missing_15min'][31]
    ids = np.flatnonzero(valid & np.isfinite(raw).all(1))[:3]
    assert len(ids)==3
    body = dict(data_date='2026-09-05',slot=32,horizon=1,grid_ids=g[ids].tolist(),features=raw[ids].tolist())
    answer = client.post('/api/forecast/predict',json=body)
    assert answer.status_code==200,answer.text
    preds = answer.json()['predictions']
    assert len(preds)==3 and all(len(row['alerts'])==4 and row['charge_load_kw']>=0 for row in preds)
    s = client.get('/api/forecast/series',params=dict(date=r['date'],grid_id=g[0])).json()
    assert len(s['points'])==96
    assert all((pt['pred'] is None)==bool(np.isnan(p[i,0])) for i,pt in enumerate(s['points']))
    with (RUN/'api_example.json').open('w',encoding='utf8') as f:
        json.dump(dict(request=body,response=answer.json()),f,indent=2,ensure_ascii=False)
    print('PASS',summary,'2 exports, 96 slots, 3 predictions, 4 steps each')


if __name__=='__main__':
    check()
