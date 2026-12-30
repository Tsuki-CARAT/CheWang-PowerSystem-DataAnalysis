"""Read-only CPW business vocabulary. No query results or connection settings."""
import csv
import json
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLATFORM = ROOT / "implementation/data-platform"
FIRST, LAST = "2026-09-01", "2026-09-07"


@dataclass(frozen=True)
class Street:
    district: str
    name: str
    code: str


def load_streets():
    with (PLATFORM / "hbase/street_dim.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = [Street(r["xzq_name"], r["jd_name"], r["street_id"]) for r in csv.DictReader(f)]
    if (len(rows) != 226 or len({s.district for s in rows}) != 16
            or len({s.name for s in rows}) != len(rows) or len({s.code for s in rows}) != len(rows)
            or not all(re.fullmatch(r"\d{5}", s.code) and s.name for s in rows)):
        raise ValueError("街道维表不完整或重名，请核对 hbase/street_dim.csv")
    return {s.name: s for s in rows}


STREETS = load_streets()
DISTRICTS = sorted({s.district for s in STREETS.values()})


def load_grid_suggestions():
    """Load a few real grid IDs for clarification choices.

    Suggestions come from the course dimension/profile files and are only used
    as input choices. They are never treated as query results.
    """
    dim_path = ROOT / "01-数据/dim/sh_grid_500m.csv"
    profile_path = ROOT / "01-数据/dim/grid_pile_profile.csv"
    if not dim_path.exists() or not profile_path.exists():
        return []
    labels = {}
    with dim_path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            grid_id = (row.get("grid_id") or "").strip()
            if grid_id:
                labels[grid_id] = (row.get("xzq_name") or "", row.get("jd_name") or "")
    ordered = []
    with profile_path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            grid_id = (row.get("grid_id") or "").strip()
            if grid_id and grid_id in labels and grid_id not in ordered:
                ordered.append(grid_id)
    preferred = [grid_id for grid_id in ("100_119", "92_131", "103_132") if grid_id in ordered]
    ordered = preferred + [grid_id for grid_id in ordered if grid_id not in preferred]
    return [
        (grid_id, grid_id, " ".join(x for x in labels[grid_id] if x))
        for grid_id in ordered
    ]


GRID_SUGGESTIONS = load_grid_suggestions()


@dataclass(frozen=True)
class Metric:
    label: str
    title: str
    unit: str
    pattern: str
    column: str
    definition: str


# Ordered from specific to general. The parser removes matched phrases before
# checking other metrics, so '有桩网格' cannot subsequently become '桩数'.
METRICS = {
    "grid_with_pile_count": Metric("有桩网格", "有桩网格数", "个",
        r"(?:有|设有|配有|建有|拥有|装有|安装了?)(?:充电)?桩的?(?:网格|格子)|(?:网格|格子)(?:中|里)?(?:设有|有|配有|装有|安装了?)(?:充电)?桩",
        "piled_grid_cnt", "按网格去重统计 pile_cnt > 0 的网格。各日共用同一份设备档案，不表示每日新增网格数。"),
    "normal_pile_count": Metric("正常桩数", "正常充电桩", "根",
        r"正常(?:运行|使用|状态)?的?(?:充电)?桩", "normal_pile_cnt", "仅统计设备档案中状态为正常的桩。各日共用一份档案，无法据此计算每日新增或实时在线桩数。"),
    "load_ratio": Metric("负载率百分比", "负载率", "%",
        r"负载率|负荷率|容量利用率|容量负载率|load_ratio", "load_ratio", "总功率÷总额定容量，全天用日均功率，比例展示时乘100"),
    "capacity_kw": Metric("容量(kW)", "额定容量", " kW",
        r"(?:充电桩的?)?(?:总|额定|装机)*容量|capacity_kw", "capacity_kw", "全量桩额定功率之和"),
    "station_cnt": Metric("站点数", "充电站", "个", r"站点|充电站", "station_cnt", "充电站数"),
    "energy_kwh": Metric("kWh", "日充电量", " kWh",
        r"(?:充电桩)?(?:充电量|用电量|电量|耗电量?|度电|充了多少度)|energy_kwh|kwh",
        "energy_kwh", "96段网侧充电负荷之和×0.25小时"),
    "avg_load_kw": Metric("kW", "日均功率", " kW",
        r"(?:日均|平均|日平均)(?:充电)?(?:功率|负荷)", "avg_load_kw", "每日功率和÷96"),
    "charge_load": Metric("kW", "充电负荷", " kW",
        r"(?:充电)?(?:负荷|功率|负载)|曲线|charge_load|kw", "charge_load", "分时网侧功率，区域曲线为charge_load_kw，快照功率和不可作瞬时功率"),
    "pile_count": Metric("桩数", "充电桩", "根", r"(?:充电)?桩|pile_cnt", "pile_cnt", "各日共用同一份设备档案，统计正常、故障、检修和离线的全部登记桩。日期只决定读取哪天的汇总表，无法据此判断当天新增或退役了多少根桩。"),
    "grid_count": Metric("网格数", "网格数", "个",
        r"网格(?:总?数|有?多少|有?几个)|(?:几个|多少个?)网格|grid_cnt", "grid_cnt", "全量网格数量"),
}

PILE_METRICS = {"pile_count", "normal_pile_count"}
STATIC_ARCHIVE_METRICS = PILE_METRICS | {"grid_with_pile_count"}
DAILY_METRICS = PILE_METRICS | {"energy_kwh"}

# Physical tables from delivery/results.json. This is documentation and drift
# detection, never a list of permissions for model-generated SQL.
GRAINS = {
    "ads_kpi": "全市日汇总", "ads_quality": "全市分时质量", "ads_pile_structure": "桩组日汇总",
    "ads_district_supply": "区日汇总", "ads_street_daily": "街道日汇总",
    "ads_region_series": "全市或区分时", "ads_street_series": "街道分时",
    "ads_grid_heatmap": "全量网格日快照", "ads_grid_15min": "有桩网格分时", "ads_grid_gap": "网格日供需",
    "ads_forecast": "网格一步预测", "ads_forecast_series": "全市一步预测",
    "ads_forecast_metrics": "模型日评估", "rt_grid_15min": "网格窗口", "rt_window": "全市窗口",
    "rt_alert": "告警事件", "rt_progress": "回放进度", "rt_rule_config": "规则配置",
}


def catalog():
    """Inspect only the three versioned DDL files. No DB access or SQL execution."""
    inventory = json.loads((ROOT / "delivery/results.json").read_text(encoding="utf-8-sig"))["tables"]
    tables = {}
    for path in ("spark/mysql_schema.sql", "spark/forecast_schema.sql", "flink/schema.sql"):
        ddl = (PLATFORM / path).read_text(encoding="utf-8-sig")
        for name, body in re.findall(r"CREATE TABLE (?:IF NOT EXISTS )?(\w+)\s*\((.*?)\)\s*(?:ENGINE[^;]*)?;", ddl, re.S):
            fields = dict(re.findall(
                r"(?:^|,)\s*`?(\w+)`?\s+((?:BIGINT|INT|TINYINT|DOUBLE|LONGTEXT|DATETIME|DATE|VARCHAR|CHAR|DECIMAL)\b(?:\([\d,]+\))?)",
                body, re.M))
            if not fields:
                raise ValueError(f"无法读取表结构 {name}")
            tables[name] = dict(table=f"cpw_app.{name}", grain=GRAINS[name], columns=fields,
                                ddl=path, date_range=None if name.startswith("rt_") else
                                [LAST if name.startswith("ads_forecast") else FIRST, LAST])
    if set(tables) != set(inventory) or set(tables) != set(GRAINS):
        raise ValueError("建表脚本与交付表清单不一致")
    return tables
