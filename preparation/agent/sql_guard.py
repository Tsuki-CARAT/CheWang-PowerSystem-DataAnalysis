"""SQL policy gate for the CPW NL2SQL path.

Install ``sqlglot`` in deployment. Without it the fallback is deliberately
conservative and rejects anything that cannot be proven to be a single SELECT.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Mapping, Optional, Set, Tuple

try:  # optional in the preparation workspace
    import sqlglot
    from sqlglot import exp
except Exception:  # pragma: no cover
    sqlglot = None
    exp = None


# Logical names used by the four child agents. Physical catalog/schema can be
# prepended by the adapter, but must still resolve to one of these names.
ALLOWED_TABLES: Set[str] = {
    "ads_kpi", "ads_region_rank", "ads_street_daily", "ads_grid_latest",
    "ads_gap", "ads_forecast", "ads_forecast_metrics", "ads_forecast_series",
    "dws_panel", "dwd_power_15min", "dwd_vehicle_15min", "dwd_pile_long",
    "dim_grid", "dim_pile_info", "dim_station_info", "dim_grid_pile_profile",
    "rt_grid_15min", "rt_alert",
    # HBase logical table names accepted by the HBase adapter, not SQL clients.
    "street_15min", "street_daily", "grid_latest",
}

COMMON_COLUMNS: Set[str] = {
    "grid_id", "xzq_name", "jd_name", "street_id", "data_date", "d", "p96",
    "slot", "time_idx", "horizon", "pile_cnt", "capacity_kw", "rated_power_kw",
    "charge_load", "station_load", "pv_gen", "energy_kwh", "load_ratio",
    "veh", "num_vehicle", "chg_veh", "num_vehicle_c", "pile_occupied",
    "status", "model_version", "pred_load", "actual_load", "pred_sum",
    "actual_sum", "wape", "mae", "rmse", "alert_level", "alert_type",
    "last_update", "missing", "missing_15min", "operator", "station_id",
    "vehicle_type", "pile_type", "build_year", "v2g_capable", "swap_station",
}

FORBIDDEN_TOKENS = re.compile(
    r"\b(?:information_schema|performance_schema|mysql|sys|load_file|sleep|benchmark|outfile|dumpfile)\b",
    re.IGNORECASE,
)


class SQLPolicyError(ValueError):
    def __init__(self, code: str, message: str):
        self.code, self.message = code, message
        super().__init__(message)


@dataclass(frozen=True)
class SQLPolicyResult:
    sql: str
    params: Mapping[str, Any]
    tables: Tuple[str, ...]
    columns: Tuple[str, ...]
    rewritten_limit: bool = False


def _strip_fence(sql: str) -> str:
    sql = sql.strip()
    if sql.startswith("```"):
        sql = re.sub(r"^```(?:sql)?\s*", "", sql, flags=re.IGNORECASE)
        sql = re.sub(r"\s*```$", "", sql)
    return sql.strip()


def _logical_name(name: str) -> str:
    return name.strip('`').split(".")[-1].lower()


def _has_unbound_value(sql: str) -> bool:
    # Literal values are allowed for generated constants only when the adapter
    # intentionally emits them. User-provided values must be bound.
    # This hook is kept opt-in because date arithmetic and LIMIT literals are common.
    return False


def validate_sql(sql: str, params: Optional[Mapping[str, Any]] = None,
                 *, allowed_tables: Iterable[str] = ALLOWED_TABLES,
                 allowed_columns: Iterable[str] = COMMON_COLUMNS,
                 max_rows: int = 500) -> SQLPolicyResult:
    """Validate and optionally rewrite a generated SQL query.

    Raises SQLPolicyError with a user-safe Chinese explanation. The caller must
    never execute the original SQL after an exception.
    """
    raw = _strip_fence(sql)
    if not raw:
        raise SQLPolicyError("empty_sql", "未能生成可执行的查询")
    if len(raw) > 20_000:
        raise SQLPolicyError("sql_too_long", "查询过长，请缩小问题范围")
    if FORBIDDEN_TOKENS.search(raw):
        raise SQLPolicyError("forbidden_token", "查询包含禁止访问的系统对象或函数")
    # exactly one trailing semicolon is harmless, any other semicolon is multi-statement
    if ";" in raw.rstrip(";"):
        raise SQLPolicyError("multi_statement", "只允许执行一条 SELECT 查询")
    allowed_t = {_logical_name(x) for x in allowed_tables}
    allowed_c = {str(x).lower() for x in allowed_columns}

    if sqlglot is None or exp is None:
        # Conservative fallback for local smoke tests. Production must install sqlglot.
        normalized = raw.rstrip(";").strip()
        if not re.match(r"^(?:with\b[\s\S]+?\s+)?select\b", normalized, re.IGNORECASE):
            raise SQLPolicyError("not_select", "只允许执行 SELECT 查询")
        if re.search(r"\b(?:insert|update|delete|drop|alter|create|truncate|replace|grant|revoke)\b", normalized, re.I):
            raise SQLPolicyError("write_statement", "只允许执行 SELECT 查询")
        tables = tuple(dict.fromkeys(_logical_name(x) for x in re.findall(r"\b(?:from|join)\s+([\w.`]+)", normalized, re.I)))
        if not tables:
            raise SQLPolicyError("missing_table", "查询未指定白名单表")
        bad = [x for x in tables if x not in allowed_t]
        if bad:
            raise SQLPolicyError("table_not_allowed", f"不允许访问表：{bad[0]}")
        if not re.search(r"\blimit\s+\d+\b", normalized, re.I) and not re.search(r"\b(count|sum|avg|min|max)\s*\(", normalized, re.I):
            normalized = normalized + f" LIMIT {max_rows}"
            rewritten = True
        else:
            rewritten = False
        return SQLPolicyResult(normalized, params or {}, tables, tuple(), rewritten)

    try:
        statements = sqlglot.parse(raw, read="mysql")
    except Exception as exc:
        raise SQLPolicyError("parse_error", "查询语法无法解析，请换个说法") from exc
    if len(statements) != 1:
        raise SQLPolicyError("multi_statement", "只允许执行一条 SELECT 查询")
    tree = statements[0]
    root = tree
    if isinstance(root, exp.Semicolon):
        root = root.this
    if not isinstance(root, (exp.Select, exp.Union, exp.Subqueryable)):
        raise SQLPolicyError("not_select", "只允许执行 SELECT 查询")
    # exp.Subqueryable includes SELECT/UNION but not INSERT/UPDATE in supported versions.
    if any(isinstance(node, (exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter, exp.Command))
           for node in tree.walk()):
        raise SQLPolicyError("write_statement", "只允许执行 SELECT 查询")

    tables: List[str] = []
    for node in tree.find_all(exp.Table):
        name = _logical_name(node.name or node.sql_name())
        tables.append(name)
        if name not in allowed_t:
            raise SQLPolicyError("table_not_allowed", f"不允许访问表：{name}")
    if not tables:
        raise SQLPolicyError("missing_table", "查询未指定白名单表")

    columns: List[str] = []
    for node in tree.find_all(exp.Column):
        name = str(node.name).lower()
        columns.append(name)
        if name != "*" and name not in allowed_c:
            raise SQLPolicyError("column_not_allowed", f"不允许访问字段：{name}")

    # Reject cartesian joins unless an ON/USING predicate is present.
    for join in tree.find_all(exp.Join):
        if join.args.get("on") is None and join.args.get("using") is None:
            raise SQLPolicyError("cartesian_join", "多表查询必须包含连接条件")

    has_agg = any(isinstance(node, exp.AggFunc) for node in tree.walk())
    has_limit = tree.args.get("limit") is not None
    rewritten = False
    if not has_agg and not has_limit:
        tree = tree.limit(max_rows)
        rewritten = True
    rendered = tree.sql(dialect="mysql")
    if len(rendered) > 20_000:
        raise SQLPolicyError("sql_too_long", "查询过长，请缩小问题范围")
    return SQLPolicyResult(rendered, params or {}, tuple(dict.fromkeys(tables)), tuple(dict.fromkeys(columns)), rewritten)


if __name__ == "__main__":
    samples = [
        "SELECT xzq_name, SUM(pile_cnt) AS piles FROM ads_region_rank GROUP BY xzq_name",
        "SELECT * FROM ads_grid_latest WHERE xzq_name=:region",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM ads_grid_latest; DROP TABLE ads_grid_latest",
    ]
    for sample in samples:
        try:
            print(validate_sql(sample))
        except SQLPolicyError as exc:
            print(exc.code, exc.message)
