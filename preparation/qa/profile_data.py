"""Profile local course data and emit a compact, reproducible audit report.

The script intentionally reads only the requested 15-minute partition and never
copies the raw dataset into the deliverables directory.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import pandas as pd


def line_count(path: Path) -> int:
    with path.open("rb") as f:
        return max(sum(1 for _ in f) - 1, 0)


def find_vehicle(root: Path, dt: str) -> Path:
    base = root / "ods" / "vehicle" / f"dt={dt}"
    candidates = list(base.rglob("vehicle_15min.csv"))
    if not candidates:
        raise FileNotFoundError(base)
    return candidates[0]


def profile(data_dir: Path, dt: str) -> dict:
    grid = pd.read_csv(data_dir / "dim" / "sh_grid_500m.csv", usecols=["grid_id", "xzq_name", "jd_name", "centroid_x", "centroid_y"])
    pile_info = pd.read_csv(data_dir / "dim" / "pile_info.csv", usecols=["pile_id", "grid_id", "pile_type", "rated_power_kw", "status"])
    station = pd.read_csv(data_dir / "dim" / "station_info.csv")
    power_path = data_dir / "ods" / "power" / f"dt={dt}" / "power_15min.csv"
    pile_path = data_dir / "ods" / "pile" / f"dt={dt}" / "charge_15min.csv"
    vehicle_path = find_vehicle(data_dir, dt)
    power = pd.read_csv(power_path)
    pile = pd.read_csv(pile_path)
    pile_p_cols = [c for c in pile.columns if c.endswith("_p")]
    pile_t_cols = [c for c in pile.columns if c.endswith("_t")]
    pile_o_cols = [c for c in pile.columns if c.endswith("_o")]
    pile_f_cols = [c for c in pile.columns if c.endswith("_f")]
    p_sum = pile[pile_p_cols].sum(axis=1)
    t_sum = pile[pile_t_cols].sum(axis=1)
    o_sum = pile[pile_o_cols].sum(axis=1)
    f_sum = pile[pile_f_cols].sum(axis=1)
    power_grid_slot = {(r.grid_id, int(r.slot)) for r in power.itertuples()}
    all_grids = set(grid.grid_id)
    outage_expected = len(all_grids) * 12
    outage_rows = sum((g, s) not in power_grid_slot for g in all_grids for s in range(69, 81))
    return {
        "data_dir": str(data_dir),
        "dt": dt,
        "dimensions": {
            "grid_count": int(len(grid)),
            "district_count": int(grid.xzq_name.nunique()),
            "street_count": int(grid.jd_name.nunique()),
            "pile_count": int(len(pile_info)),
            "pile_grid_count": int(pile_info.grid_id.nunique()),
            "station_count": int(len(station)),
            "normal_pile_count": int((pile_info.status == "正常").sum()),
            "capacity_kw": float(pile_info.rated_power_kw.sum()),
            "normal_capacity_kw": float(pile_info.loc[pile_info.status == "正常", "rated_power_kw"].sum()),
        },
        "partition_files": {
            "power": {"path": str(power_path), "rows": line_count(power_path), "columns": list(power.columns)},
            "pile": {"path": str(pile_path), "rows": line_count(pile_path), "columns": list(pile.columns)},
            "vehicle": {"path": str(vehicle_path), "rows": line_count(vehicle_path)},
        },
        "power": {
            "slot_count": int(power.slot.nunique()),
            "energy_kwh": float((power.charge_load.fillna(0) * 0.25).sum()),
            "avg_charge_load_kw": float(power.charge_load.fillna(0).sum() / max(power.slot.nunique(), 1)),
            "charge_load_negative_rows": int((power.charge_load < 0).sum()),
        },
        "pile": {
            "t_ne_o_plus_f_rows": int((abs(t_sum - o_sum - f_sum) > 1e-9).sum()),
            "charge_load_reconciliation_max_abs_kw": float((power.set_index(["grid_id", "slot"]).charge_load - pile.assign(_p_sum=p_sum).set_index(["grid_id", "slot"])["_p_sum"]).abs().max()) if len(power) and len(pile) else None,
        },
        "outage_window": {
            "slots": [69, 80],
            "missing_cells": outage_rows,
            "expected_cells": outage_expected,
            "missing_rate": outage_rows / outage_expected if outage_expected else None,
        },
        "training_contract": {
            "target": "charge_load_next_slot_kw",
            "horizon": 1,
            "grain": "grid_id × data_date × slot",
            "eligible_grids": int(pile_info.grid_id.nunique()),
            "slot_count": 96,
            "time_split": {"train": ["20260902", "20260904"], "validation": ["20260905", "20260906"], "test": ["20260907"]},
            "notes": ["不把无桩网格当缺测", "保留 missing_15min 与 dirty 标记", "故障窗口 slot 69-80 单独评估"],
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--dt", default="20260907")
    parser.add_argument("--out", type=Path, default=Path("data_profile.json"))
    args = parser.parse_args()
    result = profile(args.data_dir, args.dt)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
