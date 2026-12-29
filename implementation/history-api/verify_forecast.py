"""Reconcile the complete local P4 release through the integration web proxy."""
from collections import Counter
import csv
import json
import time
from pathlib import Path

import httpx
import numpy as np
from forecast import ROOT, MODEL, DAY


def main():
    with np.load(ROOT / "forecast.npz", allow_pickle=False) as z:
        ids, pred = z["grid_id"].tolist(), z["pred"]
    with (ROOT / "alerts.csv").open(encoding="utf-8-sig") as f:
        refs = {(int(r["input_time_idx"])-575, int(r["target_slot"]), r["grid_id"]):
                (r["risk_level"], float(r["charge_load_kw"]), float(r["pred_charging_vehicle"]))
                for r in csv.DictReader(f)}
    assert len(refs) == 22974
    times = []
    counts = Counter()
    with httpx.Client(base_url="http://127.0.0.1:8197/api/v1/", timeout=10, trust_env=False) as c:
        def get(route, **args):
            r = c.get(route, params=dict(dt=DAY, **args))
            r.raise_for_status()
            body = r.json()
            assert body["meta"]["model_version"] == MODEL and body["meta"]["placeholder"] is False
            return body["data"]
        for slot in range(97):
            if slot:
                start = time.perf_counter()
                pts = get("heatmap", source="forecast", metric="charge_load", slot=slot)["points"]
                times.append(1000 * (time.perf_counter()-start))
                assert [r["id"] for r in pts] == ids
                assert np.array_equal([r["value"] for r in pts], pred[slot-1])
            events = get("forecast/alerts", slot=slot, horizon=4)
            assert events["total"] == sum(w["count"] for w in events["windows"])
            for r in events["items"]:
                level,kw,cars = refs.pop((slot,r["slot"],r["grid_id"]))
                assert r["level"] == {"critical":"overload","warning":"queue"}[level]
                assert r["pred_kw"] == kw and r["pred_veh"] == cars
                assert r["horizon"] == r["slot"]-slot
                counts[r["horizon"]] += 1
        assert not refs
        trial = []
        for queue in [.8,.95,.8]:
            trial.append(get("forecast/alerts",slot=72,queue=queue,mode="trial" if queue!=.8 else "official")["total"])
        assert trial[0] == trial[2] > trial[1]
        result = dict(date=DAY, version=MODEL, matched_predictions=int(pred.size), matched_alerts=sum(counts.values()),
                      by_horizon=dict(counts), slot72_queue_80_95_80=trial,
                      map_p95_ms=round(float(np.percentile(times,95))), map_max_ms=round(max(times)),passed=True)
        print(result)
        Path(__file__).with_name("forecast_verified.json").write_text(json.dumps(result,indent=2),encoding="utf8")


if __name__ == "__main__":
    main()