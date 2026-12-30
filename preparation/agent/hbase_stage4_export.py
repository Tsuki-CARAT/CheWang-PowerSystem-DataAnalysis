"""Build the HBase stage-4 snapshot from verified read-only cpw_app ADS.

The data platform normally exports the same snapshot from Hive ORC. This
fallback is used only because the local HDFS has no ORC export batch after the
Docker restart. It reads the real MySQL ADS with the existing TLS read-only
reader and never writes MySQL.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

if __package__:
    from .sql_engine import reader
else:
    from sql_engine import reader

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "work" / "stage4-hbase-export"
DAYS = tuple(f"2026090{i}" for i in range(1, 8))


def rows(cur, sql):
    cur.execute(sql)
    return cur.fetchall()


def write_tsv(name, header, data):
    path = OUT / name / "part-00000.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    keys = ["rk", *header]
    previous = ""
    count = 0
    with path.open("w", encoding="utf-8", newline="") as f:
        out = csv.writer(f, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_NONE, escapechar="\\")
        out.writerow(keys)
        for row in data:
            values = ["" if row.get(k) is None else str(row[k]) for k in header]
            rk = str(row["rk"])
            if not rk > previous:
                raise RuntimeError(f"row key order error in {name}: {rk}")
            previous = rk
            out.writerow([rk, *values])
            count += 1
    return count


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    dim_path = ROOT / "implementation" / "data-platform" / "hbase" / "street_dim.csv"
    with dim_path.open(encoding="utf-8-sig", newline="") as f:
        dim = list(csv.DictReader(f))
    street_id = {(r["xzq_name"], r["jd_name"]): r["street_id"] for r in dim}
    if len(dim) != 226 or len(street_id) != 226:
        raise RuntimeError("street dimension is incomplete")

    with reader() as cur:
        street_series = rows(cur, """
            SELECT xzq_name,jd_name,dt,slot,p96,charge_load_kw,load_ratio,
                   vehicle_count,chg_veh,capacity_kw,fault_window,missing_power
            FROM ads_street_series
            WHERE dt BETWEEN '20260901' AND '20260907'
            ORDER BY xzq_name,jd_name,dt,slot
        """)
        street_daily = rows(cur, """
            SELECT xzq_name,jd_name,dt,energy_kwh,avg_load_kw,load_ratio,
                   capacity_kw,pile_cnt,normal_pile_cnt,normal_capacity_kw,
                   veh_avg,chg_avg,grid_cnt,piled_grid_cnt,station_cnt
            FROM ads_street_daily
            WHERE dt BETWEEN '20260901' AND '20260907'
            ORDER BY xzq_name,jd_name,dt
        """)
        grid = rows(cur, """
            SELECT grid_id,xzq_name,jd_name,dt,pile_cnt,normal_pile_cnt,
                   energy_kwh,avg_load_kw,load_ratio,capacity_kw,veh_avg,
                   chg_avg,station_cnt
            FROM ads_grid_heatmap
            WHERE dt='20260907'
            ORDER BY grid_id
        """)

    if len(street_series) != 151872 or len(street_daily) != 1582 or len(grid) != 28110:
        raise RuntimeError(f"unexpected source rows {len(street_series)} {len(street_daily)} {len(grid)}")

    dim_header = [k for k in dim[0] if k != "street_id"]
    dim_rows = [{"rk": r["street_id"], **{k: r[k] for k in dim_header}} for r in sorted(dim, key=lambda x: x["street_id"])]
    n_dim = write_tsv("street_dim", dim_header, dim_rows)

    series_header = ["street_id", "xzq_name", "jd_name", "dt", "slot", "p96", "charge_load",
                     "load_ratio", "vehicle_count", "chg_veh", "capacity_kw", "fault_window", "missing_power"]
    series_rows = []
    for r in street_series:
        sid = street_id.get((r["xzq_name"], r["jd_name"]))
        if not sid:
            raise RuntimeError(f"unknown street {r['xzq_name']} {r['jd_name']}")
        item = dict(r)
        item["charge_load"] = item.pop("charge_load_kw")
        series_rows.append({"rk": f"{sid}|{r['dt']}|{int(r['slot']):02d}", "street_id": sid, **item})
    n_series = write_tsv("street_15min", series_header, series_rows)

    daily_header = ["street_id", "xzq_name", "jd_name", "dt", "energy_kwh", "avg_load_kw",
                    "load_ratio", "capacity_kw", "pile_cnt", "normal_pile_cnt", "normal_capacity_kw",
                    "veh_avg", "chg_avg", "grid_cnt", "piled_grid_cnt", "station_cnt"]
    daily_rows = []
    for r in street_daily:
        sid = street_id.get((r["xzq_name"], r["jd_name"]))
        if not sid:
            raise RuntimeError(f"unknown street {r['xzq_name']} {r['jd_name']}")
        daily_rows.append({"rk": f"{sid}|{r['dt']}", "street_id": sid, **r})
    n_daily = write_tsv("street_daily", daily_header, daily_rows)

    grid_header = ["grid_id", "xzq_name", "jd_name", "dt", "pile_cnt", "normal_pile_cnt",
                   "energy_kwh", "avg_load_kw", "load_ratio", "capacity_kw", "veh_avg", "chg_avg", "station_cnt"]
    grid_rows = [{"rk": str(r["grid_id"]), **r} for r in grid]
    n_grid = write_tsv("grid_latest", grid_header, grid_rows)

    manifest = {"source": "cpw_app MySQL ADS via TLS read-only reader", "days": list(DAYS),
                "tables": {"street_dim": n_dim, "street_15min": n_series,
                           "street_daily": n_daily, "grid_latest": n_grid},
                "sample_street": "06004", "sample_grid": "92_131"}
    (OUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False))


if __name__ == "__main__":
    main()
