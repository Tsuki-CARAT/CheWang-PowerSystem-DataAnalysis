"""Explicit SQL authorization. Newly delivered tables/columns require review."""
if __package__:
    from .domain import PLATFORM, catalog
else:
    from domain import PLATFORM, catalog

import os
from pathlib import Path
USER = "cpw_p2_reader"
SECRET = Path(os.getenv("CPW_READER_FILE") or PLATFORM / "secrets/p2-reader.txt")
CA = Path(os.getenv("CPW_MYSQL_CA") or PLATFORM.parent / "history-api/.runtime/mysql-ca.pem")
COUNTS = "grid_cnt piled_grid_cnt pile_cnt normal_pile_cnt capacity_kw normal_capacity_kw station_cnt"
DAILY = f"dt {COUNTS} energy_kwh avg_load_kw load_ratio"
REGION = f"{DAILY} xzq_name veh_avg chg_avg veh_pile_ratio"
SERIES = "dt slot p96 charge_load_kw vehicle_count chg_veh load_ratio capacity_kw missing_power fault_window"
GRID = "dt grid_id xzq_name jd_name pile_cnt capacity_kw load_ratio"
WINDOW = "window_start window_end charge_load veh chg_veh online_piles source_mode last_update"
FIELDS = {
    "ads_kpi": f"{DAILY} peak_kw peak_load_ratio peak_slot fault_missing fault_rate_all fault_rate_piled",
    "ads_quality": "dt slot p96 missing_power missing_pile missing_vehicle missing_15min dirty fault_window",
    "ads_pile_structure": "dt pile_group pile_cnt capacity_kw count_share capacity_share",
    "ads_district_supply": REGION,
    "ads_street_daily": f"{REGION} jd_name",
    "ads_region_series": f"{SERIES} scope region_key xzq_name",
    "ads_street_series": f"{SERIES} xzq_name jd_name",
    "ads_grid_heatmap": f"{GRID} normal_pile_cnt station_cnt energy_kwh avg_load_kw veh_avg chg_avg avg_free",
    "ads_grid_15min": f"{GRID} slot p96 charge_load station_load pv_gen veh chg_veh missing_power dirty",
    "ads_grid_gap": "dt grid_id xzq_name jd_name pile_cnt avg_free gap_rank idle_rank gap_score",
    "ads_forecast": "dt grid_id slot horizon charge_load_kw actual_kw scored model_version",
    "ads_forecast_series": "dt slot horizon pred_sum actual_sum n_scored model_version",
    "ads_forecast_metrics": "dt horizon model_version wape mae rmse baseline_wape n_scored",
    "rt_grid_15min": f"{WINDOW} grid_id capacity_kw load_ratio missing_power",
    "rt_window": f"{WINDOW} missing_grids missing_ratio",
    "rt_alert": "rule_id priority grid_id window_start window_end metric_value threshold active ack_at",
    "rt_rule_config": "rule_id priority threshold updated_at",
    "rt_progress": "last_update event_ts source_mode late_events",
}


def checked_fields():
    ddl = catalog()
    if set(ddl) != set(FIELDS):
        raise ValueError("交付表与问数策略不一致")
    result = {}
    for name, fields in FIELDS.items():
        columns = frozenset(fields.split())
        if not columns <= ddl[name]["columns"].keys():
            raise ValueError(f"{name} 授权列与 DDL 不一致")
        result[name] = columns
    return result


ALLOWED = checked_fields()
