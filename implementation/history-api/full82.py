"""Read-only full82 projection. No v5 predictions or imputation."""
from functools import lru_cache
from datetime import datetime, timezone
from uuid import uuid4
import io
import zipfile

import numpy as np
import orjson
from fastapi import HTTPException, Response

import forecast as fc
import outlook as roll

TRUTH_SHA = "43038664ea75c58287633d29d1445563500564d288669b41170f58aa911fff28"


def archive():
    try:
        return roll.source("full82")
    except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile) as exc:
        raise HTTPException(503, "full82 归档不可用，未切换模型") from exc


def output(data, meta, count, scored=False):
    if scored:
        meta["provenance"].append(dict(file="validated/forecast.npz", sha256=TRUTH_SHA,
                                       fields=["actual", "scored", "baseline", "grid_id"]))
    meta.update(source="forecast_archive", model="Swin-MoE full82", placeholder=False,
                status="ok", row_count=count, served_at=datetime.now(timezone.utc).isoformat(),
                trace_id=uuid4().hex, interval_method="网格 P05–P95 上下界分别加总 · 同样本")
    return Response(orjson.dumps(dict(data=data, meta=meta)), media_type="application/json",
                    headers={"Cache-Control": "no-store"})


def release():
    _, _, meta = archive()
    return output({k: meta[k] for k in ("release_id", "model_version", "input_schema")}, meta, 1)


def score(pred, truth, mask):
    diff = np.where(mask, pred.astype(float) - truth, 0)
    total = float(np.abs(truth[mask]).sum(dtype=float))
    n = int(mask.sum())
    fc.require(total > 0 and n > 0)
    return dict(n=n, wape=float(np.abs(diff).sum()/total), mae_kw=float(np.abs(diff).sum()/n),
                rmse_kw=float(np.sqrt(np.square(diff).sum()/n)),
                city_wape=float(np.abs(diff.sum(axis=1)).sum()/total))


@lru_cache(maxsize=1)
def evaluation(signature, release_id):
    ids, a, meta = archive()
    fc.require(meta["release_id"] == release_id)
    with np.load(io.BytesIO(fc.verified_bytes("forecast.npz", TRUTH_SHA)), allow_pickle=False) as z:
        fc.require(z["grid_id"].tolist() == list(ids))
        actual, baseline, scored = z["actual"], z["baseline"], z["scored"].astype(bool)
    load = a["load"][0]
    mask = np.isfinite(load) & scored
    fc.require(np.isfinite(actual[mask]).all() and np.isfinite(baseline[mask]).all())
    metrics = score(load, actual, mask)
    fc.require(metrics["n"] == 436371 and abs(metrics["mae_kw"] - 8.304628367548181) < 1e-8)
    summary = dict(date=fc.DAY, model_version=meta["model_version"], placeholder=False, horizon=1,
                   metrics=metrics, baseline=score(baseline, actual, mask), baseline_name="grid_slot_mean",
                   coverage=metrics["n"]/mask.size, scoring="available_prediction_and_scored_target")
    points = []
    for i, valid in enumerate(mask):
        def total(x):
            return float(x[i, valid].sum(dtype=float)) if valid.any() else None
        points.append(dict(slot=i+1, actual_kw=total(actual), pred_kw=total(load),
                           lower_kw=total(a["lower"]), upper_kw=total(a["upper"]),
                           n_scored=int(valid.sum()), n_predicted=int(np.isfinite(load[i]).sum()),
                           fault=68 <= i < 80))
    return summary, points, mask, actual


def series(kind, grid=None):
    ids, a, meta = archive()
    if grid is not None and grid not in ids:
        raise HTTPException(404, "该网格没有 full82 预测")
    summary, points, mask, truth = evaluation(fc.signature("forecast.npz"), meta["release_id"])
    if kind == "metrics":
        return output({**summary, **summary["metrics"]}, meta, 1, True)
    if grid is not None:
        j = ids[grid]
        points = []
        for i in range(96):
            p = roll.point(a, j, i, 1, .8)
            p.update(actual_kw=float(truth[i,j]) if mask[i,j] else None, scored=bool(mask[i,j]),
                     time_idx=576+i, p96=f"{i//4:02d}:{15*(i%4):02d}")
            points.append(p)
    return output(dict(**summary, points=points, grid_id=grid), meta, len(points), True)


def geometry(ids):
    geo = fc.geography()
    fc.require(ids.keys() == geo.keys(), "full82 网格维度不一致")
    return [geo[g] for g in ids]


def heatmap(slot, metric, mode):
    ids, a, meta = archive()
    points, areas = [], {}
    for g, v in zip(geometry(ids), a["load"][0, slot-1], strict=True):
        missing = not np.isfinite(v)
        value = None if missing else float(v)
        points.append(dict(g, value=value, missing=bool(missing)))
        area = areas.setdefault(g["xzq_name"], dict(id=g["xzq_name"], grid_count=0,
                                                  valid_count=0, value=None, missing=True))
        area["grid_count"] += 1
        if not missing:
            area.update(value=(area["value"] or 0.)+value, missing=False,
                        valid_count=area["valid_count"]+1)
    if mode == "district":
        points = list(areas.values())
    return output(dict(points=points, source="forecast", metric=metric, slot=slot, mode=mode,
                       horizon=1), meta, len(points))


def alerts(slot, horizon, overload, queue, mode, cfg):
    if overload != .9:
        raise HTTPException(422, "过载阈值固定 90%")
    ids, a, meta = archive()
    geo = geometry(ids)
    items, windows = [], []
    for lead in range(1, horizon+1):
        target = slot+lead
        if target > 96:
            windows.append(dict(slot=target, horizon=lead, level="missing", status="missing",
                                count=0, risk_level=None))
            continue
        kw = a["load"][lead-1, target-1].astype(float)
        cars = a["cars"][lead-1, target-1].astype(float)
        over, waiting = kw > .9*a["capacity"], cars > queue*a["piles"]
        selected = np.flatnonzero(over | waiting)
        incomplete = int((~np.isfinite(kw) | ~np.isfinite(cars)).sum())
        level = "overload" if over.any() else "queue" if waiting.any() else "missing" if incomplete else "normal"
        windows.append(dict(slot=target, horizon=lead, level=level, count=len(selected),
                            overload=int(over.sum()), queue=int(waiting.sum()), both=int((over&waiting).sum()),
                            incomplete=incomplete, status="partial" if incomplete else "ok",
                            risk_level={"overload":"critical", "queue":"warning", "normal":"normal"}.get(level)))
        for j in selected:
            g = geo[j]
            p = roll.point(a, j, slot, lead, queue)
            items.append(dict(**p, grid_id=g["id"], jd_name=g["jd_name"], xzq_name=g["xzq_name"],
                              input_time_idx=575+slot, capacity_kw=float(a["capacity"][j]),
                              pile_cnt=int(a["piles"][j])))
    if mode == "official":
        fc.policy.annotate(items, meta["release_id"], fc.DAY, slot, cfg["revision"])
    return output(dict(date=fc.DAY, slot=slot, horizon=horizon, items=items, windows=windows,
                       thresholds=dict(overload=overload, queue=queue, trial=mode=="trial", mode=mode,
                                       official_overload=.9, **cfg),
                       total=len(items), placeholder=False), meta, len(items))
