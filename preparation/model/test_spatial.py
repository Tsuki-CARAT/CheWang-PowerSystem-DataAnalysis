"""Tests for the authoritative model and its evaluation rules."""
import torch
import numpy as np
from windows import history,loss_fn
from spatial import SpatialFusion
from score_spatial import metrics,calibrate,fit_baseline


def test_history_uses_prior_observations_only():
    a = np.arange(100,dtype='f')[:,None]
    a[94] = np.nan
    expected = np.mean([92,93,95])
    m,s,c = history(a,4)
    assert abs(m[0,0]-expected)<1e-5 and c[0,0]==.75
    a[96:] = 100000
    assert history(a,4)[0][0,0]==m[0,0]
    assert history(a,96)[0][0,0]==np.nanmean(a[:96])


def test_baseline_never_uses_validation():
    actual = np.ones((576,3),dtype='f')
    actual[288:] = 999
    data = dict(actual=actual,valid=np.ones_like(actual,bool))
    data['valid'][:288:96,0] = False
    np.testing.assert_array_equal(fit_baseline(data),np.ones((96,3)))


def test_error_sign_and_invalid_exclusion():
    a = np.array([[3.,4.,99.]])
    b = np.array([[1.,2.,np.nan]])
    band = calibrate(a,b,np.isfinite(b))
    assert band['grid']==[2.,2.] and band['city']==[4.,4.]
    assert metrics([0.,2.],[0.,1.])['WAPE']==.5


def test_spatial_backward_and_mask():
    net = SpatialFusion(torch.tensor([0,1,500,1023]),96,dim=16,depth=5)
    p,aux = net(torch.randn(2,4,96))
    assert p.shape==(2,4,82)
    y = torch.randn_like(p)
    y[:,2,:] = torch.nan
    p.retain_grad()
    loss_fn(p,y,aux).backward()
    assert (p.grad[:,2,:]==0).all()
    assert torch.isfinite(net.blocks[4].ff.router.weight.grad).all()
    assert net.blocks[1].mask.min()<0
    assert net.blocks[0].mask.min()==0


def test_alarm_boundaries():
    from predictor import risk
    assert risk(90,8,100,10)['risk_level']=='normal'
    assert risk(91,8,100,10)['risk_level']=='critical'
    assert risk(90,9,100,10)['risk_level']=='warning'
    assert risk(90,9,100,10,.95)['risk_level']=='normal'
    assert risk(np.nan,0,100,10)['status']=='missing'


def test_forecast_invalid_or_offline(tmp_path,monkeypatch):
    import forecast_api as api
    from fastapi.testclient import TestClient
    monkeypatch.setattr(api,'RUN',tmp_path)
    client = TestClient(api.app)
    url = '/api/forecast/predict'
    body = dict(data_date='2026-09-07',slot=1,horizon=1,features=[[0]*82],grid_ids=['100_119'],
                model_version='cpw-spatial-v3')
    assert client.post(url,json=body).status_code==503
    for bad in [dict(slot=0),dict(slot=97),dict(horizon=2),dict(features=[[0]*81]),
                dict(features=[[0]*83]),dict(grid_ids=['a','b'])]:
        assert client.post(url,json={**body,**bad}).status_code==422
