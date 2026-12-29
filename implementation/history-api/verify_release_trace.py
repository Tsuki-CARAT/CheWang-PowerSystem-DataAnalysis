"""Check three reproducible P4 traces against read-only MySQL, API and frozen files."""
from pathlib import Path
import random
import json

import httpx
import numpy as np

from database import reader
from forecast import dws_release as release

E = Path(__file__).resolve().parent / "evidence"
DAY = "2026-09-07"


def main():
    traces = []
    rng = random.Random(176)
    r = release.report()
    f = release.ROOT / "forecast.npz"
    assert release.sha(f) == r["arrays"]["forecast.npz"]
    with httpx.Client(base_url="http://127.0.0.1:8320/api/v1/forecast/", timeout=20, trust_env=False) as c:
        spec = c.get("release").raise_for_status().json()["data"]
        assert spec["release_id"] == release.RELEASE and len(spec["channels"]) == 82
        with np.load(f, allow_pickle=False) as z, reader() as q:
            ids = z["grid_id"].tolist()
            pred = z["pred"]
            assert pred.shape == (96,5000)
            for lo, hi in [(1,68),(69,80),(81,96)]:
                slot = rng.randint(lo,hi)
                i = rng.randrange(len(ids))
                grid = ids[i]
                row, = q("""SELECT grid_id,data_date,slot,time_idx,horizon,charge_load_kw,
                    actual_kw,scored,model_version,source,placeholder,updated_at
                    FROM ads_forecast WHERE grid_id=%s AND data_date=%s AND slot=%s AND horizon=1""",
                    grid,DAY,slot)
                result = c.get("grids/"+grid,params={"dt":DAY}).raise_for_status().json()
                point = result["data"]["points"][slot-1]
                meta = result["meta"]
                assert row["charge_load_kw"] == point["pred_kw"] == float(pred[slot-1,i])
                assert row["model_version"] == meta["model_version"] == release.MODEL
                assert row["time_idx"] == point["time_idx"] == 575+slot
                assert row["actual_kw"] == point["actual_kw"] and row["scored"] == point["scored"]
                assert not row["placeholder"] and row["updated_at"] == r["evaluated_at"]
                assert meta["release_id"] == spec["release_id"] and meta["input_schema"] == spec["input_schema"]
                assert meta["provenance"][0] == dict(table="cpw_app.ads_forecast",partition="20260907")
                traces.append(dict(**row, input_time_idx=row["time_idx"]-1,
                    input_dt="20260906" if slot==1 else "20260907", input_slot=slot-1 or 96,
                    schema=meta["input_schema"], release_id=meta["release_id"],
                    dataset_id=meta["dataset_id"], source_view=r["source"],
                    api_trace_id=meta["trace_id"], provenance=meta["provenance"]))
        for name, response in [
            ("dws-release", spec),
            ("dws-response-example", c.post("predict",json=json.loads(
                (E/"dws-request-example.json").read_text(encoding="utf-8"))).raise_for_status().json()),
            ("dws-gateway-openapi", c.get("http://127.0.0.1:8320/openapi.json").raise_for_status().json()),
            ("dws-worker-openapi", c.get("http://127.0.0.1:8014/openapi.json").raise_for_status().json()),
            ("dws-traces", dict(passed=True,seed=176,traces=traces))]:
            (E/(name+".json")).write_text(json.dumps(response,ensure_ascii=False,indent=2,
                default=str,allow_nan=False)+"\n",encoding="utf-8")
    for row in traces:
        print(row["grid_id"],row["slot"],row["charge_load_kw"],row["source"])


if __name__ == "__main__":
    main()
