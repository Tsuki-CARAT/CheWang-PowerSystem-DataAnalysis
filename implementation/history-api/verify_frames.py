"""Replay every 15-minute load map and reconcile against the independent ADS curves."""
import json
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
import math
import httpx


def check():
    with httpx.Client(base_url="http://127.0.0.1:8197/api/v1/", timeout=10, trust_env=False) as c:
        def get(route, **params):
            resp = c.get(route, params=params)
            resp.raise_for_status()
            body = resp.json()
            if body["meta"]["source"] != "mysql" or body["meta"]["placeholder"]:
                raise ValueError(route)
            return body["data"]

        dt = "2026-09-07"
        curve = get("timeseries", dt=dt)["points"]
        if len(curve) != 96:
            raise ValueError("Expected 96 slots")
        summary = []
        grid_ids = None
        for i, obs in enumerate(curve, 1):
            start = perf_counter()
            pts = get("heatmap", source="history", metric="charge_load", dt=dt, slot=i)["points"]
            duration = round((perf_counter() - start)*1000)
            keys = {p["id"] for p in pts}
            if grid_ids is None:
                grid_ids = keys
            valid = [p["value"] for p in pts if p["value"] is not None]
            total = math.fsum(valid)
            missing = len(pts)-len(valid)
            if (obs["slot"] != i or len(pts) != 5000 or len(keys) != 5000 or grid_ids != keys
                    or any(p["missing"] != (p["value"] is None) for p in pts)
                    or obs["missing_count"] != missing or abs(total-obs["charge_load"]) > 1e-5):
                raise ValueError(("map mismatch", i))
            summary.append(dict(slot=i, missing=missing, kw=total, ms=duration))
        k = get("kpi",dt=dt)
        energy = sum(r["kw"] for r in summary)/4
        if abs(energy-k["energy_kwh"]) > .001:
            raise ValueError("energy mismatch")
        times = sorted(p["ms"] for p in summary)
        report = dict(checked_at=datetime.now(timezone.utc).isoformat(),date=dt,source="cpw_app",
                      frames=len(summary),points=5000*len(summary),energy_kwh=energy,
                      missing_power=sum(x["missing"] for x in summary),
                      p95_ms=times[math.ceil(len(times)*.95)-1],max_ms=max(times),passed=True)
        print(report)
        Path(__file__).with_name("history_verified.json").write_text(
            json.dumps({**report,"slots":summary},ensure_ascii=False,indent=2),encoding="utf-8")

if __name__=="__main__":
    check()
