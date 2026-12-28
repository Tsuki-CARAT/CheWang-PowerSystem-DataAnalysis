from __future__ import annotations

import os
from pathlib import Path


DEFAULT_DATA_DIR = Path(r"E:\能源电力课设\电力&能源\电力系统数据分析综合实践\01-数据")
DATA_DIR = Path(os.getenv("CPW_DATA_DIR", str(DEFAULT_DATA_DIR)))
DEFAULT_DT = os.getenv("CPW_DEFAULT_DT", "20260907")
API_VERSION = "0.1.0"


def power_path(dt: str) -> Path:
    return DATA_DIR / "ods" / "power" / f"dt={dt}" / "power_15min.csv"


def pile_path(dt: str) -> Path:
    return DATA_DIR / "ods" / "pile" / f"dt={dt}" / "charge_15min.csv"


def grid_path() -> Path:
    return DATA_DIR / "dim" / "sh_grid_500m.csv"


def pile_info_path() -> Path:
    return DATA_DIR / "dim" / "pile_info.csv"


def station_info_path() -> Path:
    return DATA_DIR / "dim" / "station_info.csv"
