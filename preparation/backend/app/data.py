from __future__ import annotations

import uuid
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd

from .config import (
    DEFAULT_DT,
    grid_path,
    pile_info_path,
    pile_path,
    power_path,
    station_info_path,
)


def trace_id() -> str:
    return f"cpw-{uuid.uuid4().hex[:12]}"


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def meta(*, source: str, status: str = "ok", placeholder: bool = False,
         row_count: int = 0, provenance: list[dict[str, Any]] | None = None,
         freshness_seconds: float | None = None) -> dict[str, Any]:
    return {
        "trace_id": trace_id(),
        "source": source,
        "generated_at": now_utc(),
        "freshness_seconds": freshness_seconds,
        "status": status,
        "placeholder": placeholder,
        "row_count": row_count,
        "provenance": provenance or [],
    }


def envelope(data: Any, **kwargs: Any) -> dict[str, Any]:
    return {"data": data, "meta": meta(**kwargs)}


@lru_cache(maxsize=4)
def load_grid() -> pd.DataFrame:
    cols = ["grid_id", "xzq_name", "jd_name", "centroid_x", "centroid_y"]
    return pd.read_csv(grid_path(), usecols=cols)


@lru_cache(maxsize=2)
def load_pile_info() -> pd.DataFrame:
    cols = ["pile_id", "grid_id", "pile_type", "rated_power_kw", "status"]
    return pd.read_csv(pile_info_path(), usecols=cols)


@lru_cache(maxsize=2)
def load_station_info() -> pd.DataFrame:
    return pd.read_csv(station_info_path())


@lru_cache(maxsize=3)
def load_power(dt: str = DEFAULT_DT) -> pd.DataFrame:
    p = power_path(dt)
    if not p.exists():
        raise FileNotFoundError(f"power data not found: {p}")
    df = pd.read_csv(p)
    df["slot"] = df["slot"].astype(int)
    return df


@lru_cache(maxsize=3)
def load_pile(dt: str = DEFAULT_DT) -> pd.DataFrame:
    p = pile_path(dt)
    if not p.exists():
        raise FileNotFoundError(f"pile data not found: {p}")
    return pd.read_csv(p)


def dt_key(dt: str | None) -> str:
    return (dt or DEFAULT_DT).replace("-", "")


def overview(dt: str | None = None) -> dict[str, Any]:
    key = dt_key(dt)
    grids = load_grid()
    piles = load_pile_info()
    stations = load_station_info()
    p = load_power(key)
    energy = float((p["charge_load"].fillna(0) * 0.25).sum())
    total_power = float(p["charge_load"].fillna(0).sum() / max(p["slot"].nunique(), 1))
    capacity = float(piles["rated_power_kw"].sum())
    normal = piles[piles["status"] == "正常"]
    slot_sum = p.groupby("slot")["charge_load"].sum()
    peak_slot = int(slot_sum.idxmax()) if len(slot_sum) else None
    peak_load_kw = float(slot_sum.max()) if len(slot_sum) else 0.0
    return {
        "dt": f"{key[:4]}-{key[4:6]}-{key[6:]}",
        "grid_count": int(len(grids)),
        "grid_with_pile_count": int(piles["grid_id"].nunique()),
        "pile_count": int(len(piles)),
        "normal_pile_count": int(len(normal)),
        "station_count": int(len(stations)),
        "capacity_kw": capacity,
        "normal_capacity_kw": float(normal["rated_power_kw"].sum()),
        "energy_kwh": energy,
        "avg_charge_load_kw": total_power,
        "avg_load_kw": total_power,
        "peak_load_kw": peak_load_kw,
        "peak_slot": peak_slot,
        "peak_load_ratio": peak_load_kw / capacity if capacity else 0.0,
    }


def heatmap(dt: str | None, slot: int, metric: str) -> list[dict[str, Any]]:
    key = dt_key(dt)
    grids = load_grid()
    p = load_power(key)
    if slot == 0:
        agg = p.groupby("grid_id", as_index=False)["charge_load"].sum()
        agg["charge_load"] = agg["charge_load"].fillna(0)
    else:
        agg = p[p["slot"] == slot][["grid_id", "charge_load"]].copy()
    joined = grids.merge(agg, on="grid_id", how="left")
    joined["charge_load"] = joined["charge_load"].fillna(0)
    if metric == "charge_load":
        value = joined["charge_load"]
    elif metric == "pile_cnt":
        cnt = load_pile_info().groupby("grid_id")["pile_id"].count()
        value = joined["grid_id"].map(cnt).fillna(0)
    elif metric == "load_ratio":
        cap = load_pile_info().groupby("grid_id")["rated_power_kw"].sum()
        value = joined["charge_load"] / joined["grid_id"].map(cap).replace(0, pd.NA)
        value = value.fillna(0)
    else:
        value = joined["charge_load"]
    out = joined[["grid_id", "centroid_x", "centroid_y", "xzq_name", "jd_name"]].copy()
    out["value"] = value.astype(float)
    # p99 + sqrt mapping keeps low-volume grids visible while preventing outliers from washing out the map.
    p99 = float(out["value"].quantile(0.99)) if len(out) else 0.0
    denom = max(p99, 1e-9)
    out["normalized_value"] = (out["value"].clip(lower=0, upper=p99) / denom).pow(0.5)
    return out.rename(columns={"centroid_x": "lon", "centroid_y": "lat"}).to_dict("records")


def timeseries(dt: str | None, scope: str, scope_id: str | None) -> list[dict[str, Any]]:
    key = dt_key(dt)
    p = load_power(key)
    if scope in {"district", "street"}:
        g = load_grid()[["grid_id", "xzq_name", "jd_name"]]
        p = p.merge(g, on="grid_id", how="left")
        col = "xzq_name" if scope == "district" else "jd_name"
        if scope_id:
            p = p[p[col] == scope_id]
    grouped = p.groupby("slot", as_index=False).agg(
        charge_load=("charge_load", "sum"),
    )
    grouped["p96"] = grouped["slot"].map(lambda s: f"{(int(s)-1)//4:02d}:{((int(s)-1)%4)*15:02d}")
    return grouped.to_dict("records")


def district_ranking(dt: str | None, metric: str, limit: int) -> list[dict[str, Any]]:
    key = dt_key(dt)
    p = load_power(key).merge(load_grid()[["grid_id", "xzq_name"]], on="grid_id", how="left")
    if metric == "energy_kwh":
        p["value"] = p["charge_load"].fillna(0) * 0.25
    else:
        p["value"] = p["charge_load"].fillna(0)
    grouped = p.groupby("xzq_name", as_index=False)["value"].sum().sort_values("value", ascending=False).head(limit)
    grouped["rank"] = range(1, len(grouped) + 1)
    return grouped.to_dict("records")


def street_ranking(dt: str | None, district: str | None, metric: str, limit: int) -> list[dict[str, Any]]:
    key = dt_key(dt)
    p = load_power(key).merge(load_grid()[["grid_id", "xzq_name", "jd_name"]], on="grid_id", how="left")
    if district:
        p = p[p["xzq_name"] == district]
    p["value"] = p["charge_load"].fillna(0) * (0.25 if metric == "energy_kwh" else 1.0)
    grouped = p.groupby("jd_name", as_index=False)["value"].sum().sort_values("value", ascending=False).head(limit)
    grouped["rank"] = range(1, len(grouped) + 1)
    return grouped.to_dict("records")

