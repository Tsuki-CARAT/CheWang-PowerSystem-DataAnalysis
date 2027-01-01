"""Offline district metric boundaries. No write access required."""
from realtime import district_points
from fastapi import HTTPException
import pytest


def district(pairs, metric="load_ratio"):
    rows = [dict(xzq_name="test", charge_load=kw, capacity_kw=cap) for kw,cap in pairs]
    return district_points(rows, metric)[0]


def test_weighted():
    assert district([(10,100),(30,300)])["value"] == .1
    assert district([(10,100),(60,300)])["value"] == .175
    assert district([(10,100),(30,300)], "charge_load")["value"] == 40


def test_partial():
    d = district([(10,100),(None,300)])
    assert d["value"] == .025 and d["observed_count"] == d["missing_count"] == 1
    assert d["coverage"] == .5 and not d["missing"]


@pytest.mark.parametrize("metric", ["charge_load","load_ratio"])
def test_missing_and_zero(metric):
    r = district([(None,300)],metric)
    assert r["value"] is None and r["missing"]
    r = district([(0,300)],metric)
    assert r["value"] == 0 and not r["missing"]


def test_capacity():
    assert district([(1,0)])["value"] is None
    assert district([(-1,100)])["value"] == -.01
    for cap in (None,-1):
        with pytest.raises(HTTPException):
            district([(10,cap)])
