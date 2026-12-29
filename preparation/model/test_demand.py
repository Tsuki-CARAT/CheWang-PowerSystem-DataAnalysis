import json
import sqlite3
import numpy as np
import pytest
import demand
from demand import OUT, score, read
from select_demand import roll, balance
from rolling_demand import lagged


def test_no_lookahead():
    x = np.arange(24,dtype='f').reshape(4,3,2)
    prev = np.ones_like(x)
    z = lagged(prev,x)
    assert np.allclose(z[0],np.log(2))
    x[2:] = 999
    assert np.array_equal(lagged(prev,x)[:3],z[:3])
    y = np.arange(12,dtype='f').reshape(4,3)
    p = np.ones_like(y)
    a = roll(p,y,2,.1)
    y[2:] = 999
    assert np.array_equal(a[:3],roll(p,y,2,.1)[:3])


def test_city_total_and_mask():
    raw = np.arange(1,31,dtype='f').reshape(5,2,3)
    for method in ('median','quantile'):
        p = balance(raw,np.array([[10],[20]]),method,.2)
        np.testing.assert_allclose(p.mean(1),[10,20])
    y = np.array([[1.,np.nan],[3.,1.]])
    q = score(y,np.array([[2.,300.],[2.,2.]]))
    assert q['n']==3 and q['city_WAPE']==.2 and q['WAPE']==.6


@pytest.mark.skipif(not (OUT/'issued.json').exists(),reason='Local GPU results required')
def test_blind_replay(monkeypatch):
    import torch
    from select_demand import predict
    def guarded(d):
        assert d<7
        return read(d)
    monkeypatch.setattr(demand,'read',guarded)
    if torch.cuda.is_available():
        torch.set_float32_matmul_precision('high')
        np.testing.assert_allclose(predict(7),np.load(OUT/'blind.npy'),rtol=2e-5,atol=2e-4)
    else:
        # CPU and CUDA TF32 use different matmul precision.
        p = predict(7,'cpu')
        ref = np.load(OUT/'blind.npy')
        assert np.mean(abs(p-ref))<.05 and np.corrcoef(p.ravel(),ref.ravel())[0,1]>.9999


@pytest.mark.skipif(not (OUT/'metrics.json').exists(),reason='Local results required')
def test_demand_api():
    from fastapi.testclient import TestClient
    from forecast_api import app
    client = TestClient(app)
    version = 'cpw-demand-v4'
    with np.load(OUT/'forecast.npz') as z:
        ids,p = z['grid_id'],z['pred']
    for i in (0,72,95):
        x,bad = read(6 if i==0 else 7)
        j = int(np.flatnonzero(~bad[i-1]&np.isfinite(x[i-1,:,0]))[0])
        frame = np.nan_to_num(x[i-1,j]).tolist()
        body = dict(data_date='2026-09-06' if not i else '2026-09-07',slot=i or 96,
                    horizon=1,features=[frame],grid_ids=[str(ids[j])],model_version=version)
        result = client.post('/api/forecast/predict',json=body)
        assert result.status_code==200,result.text
        row = result.json()['predictions'][0]
        assert abs(row['charge_load_kw']-p[i,j])<.05
        assert len(row['alerts'])==min(4,96-i)
        q = client.get('/api/forecast/series',params=dict(date='2026-09-07',grid_id=ids[j],
                                                          model_version=version)).json()
        assert q['model_version']==version and q['points'][i]['pred']==p[i,j]
    body['slot']=96
    assert client.post('/api/forecast/predict',json=body).status_code==503


@pytest.mark.skipif(not (OUT/'ads.sqlite').exists(),reason='Local export required')
def test_export():
    r = json.loads((OUT/'metrics.json').read_text())
    with sqlite3.connect(OUT/'ads.sqlite') as db:
        assert db.execute('select count(*),sum(scored),count(actual_kw) from ads_forecast').fetchone()==(
            r['expected'],r['scored'],r['scored'])
        assert db.execute('select count(*) from ads_forecast_series').fetchone()==(96,)
        assert db.execute('select wape from ads_forecast_metrics').fetchone()==(r['model']['WAPE'],)
