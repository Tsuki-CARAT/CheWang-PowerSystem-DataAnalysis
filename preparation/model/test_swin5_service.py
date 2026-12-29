import json
import numpy as np
import sqlite3
import pytest
from fastapi.testclient import TestClient
from serve_swin5 import VERSION, RUN, previous
from forecast_api import app

pytestmark = pytest.mark.skipif(not (RUN/'best.pt').exists(),reason='Local v5 required')
client = TestClient(app)
date = '2026-09-07'


def test_swin_api():
    assert client.get('/health').json()['model_version']==VERSION
    with np.load(RUN/'forecast.npz') as z:
        grids,kw,actual = z['grid_id'],z['pred'],z['actual']
    for k in (0,72,95):
        lag = previous(np.array([k]))[0]
        i = int(np.flatnonzero(np.isfinite(lag[:,0])&(kw[k]>4)&(kw[k]<35))[0])
        body = dict(data_date=date if k else '2026-09-06',slot=k or 96,horizon=1,
                    grid_ids=[str(grids[i])],features=[np.nan_to_num(lag[i]).tolist()])
        res = client.post('/api/forecast/predict',json=body)
        assert res.status_code==200,res.text
        item = res.json()['predictions'][0]
        assert abs(item['charge_load_kw']-kw[k,i])<2
        assert len(item['alerts'])==min(4,96-k)
        assert item['alerts'][0]['target'].startswith(date)
        points = client.get('/api/forecast/series',params=dict(date=date,grid_id=grids[i])).json()['points']
        assert len(points)==96 and points[k]['pred']==kw[k,i]
        assert all((p['actual'] is None)==np.isnan(y) for p,y in zip(points,actual[:,i]))
    assert client.post('/api/forecast/predict',json={**body,'slot':96}).status_code==503
    assert client.post('/api/forecast/predict',json={**body,'features':[[0]*81]}).status_code==422


def test_alerts_city():
    opts = dict(date=date,slot=73,limit=10)
    call = lambda **kw: client.get('/api/forecast/alerts',params={**opts,**kw})
    a,b = call().json()['steps'],call(queue=.95).json()['steps']
    assert len(a)==4 and a[0]['queue']>b[0]['queue']
    assert a[0]['overload']==b[0]['overload']
    assert call(queue=2).status_code==422 and len(call(slot=96).json()['steps'])==1
    city = client.get('/api/forecast/city',params=dict(date=date)).json()
    assert len(city['points'])==96 and city['points'][72]['n_scored']==4132
    assert sum(p['fault'] for p in city['points'])==12


def test_database():
    with sqlite3.connect((RUN/'ads.sqlite').as_uri()+'?mode=ro',uri=True) as db:
        assert db.execute('select count(*),sum(scored),count(actual_kw),min(source) from ads_forecast').fetchone()==(
            480000,462735,462735,'local_ods/panel-v2')
        assert db.execute('select count(*) from ads_forecast_series').fetchone()==(96,)
        w = db.execute('select sum(abs(charge_load_kw-actual_kw))/sum(actual_kw) from ads_forecast where scored=1').fetchone()[0]
        assert abs(w-json.loads((RUN/'metrics.json').read_text())['model']['WAPE'])<1e-8
