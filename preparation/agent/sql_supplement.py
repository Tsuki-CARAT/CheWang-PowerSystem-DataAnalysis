"""Bounded NL2SQL for non-template intraday statistics, with a rule fallback."""
import json
import re

if __package__:
    from . import deepseek
    from .domain import GRAINS
    from .resolver import QueryError
    from .sql_guard import SQLPolicyError, validate_sql
    from .sql_schema import ALLOWED
else:
    import deepseek
    from domain import GRAINS
    from resolver import QueryError
    from sql_guard import SQLPolicyError, validate_sql
    from sql_schema import ALLOWED

STATISTICS = {
    "MAX": ("最大值", r"最大值?|峰值|最高值?|峰谷"),
    "MIN": ("最小值", r"最小值?|谷值|最低值?|峰谷"),
    "AVG": ("有效时段均值", r"均值|平均值|平均|均负荷"),
}
DEFINITIONS = {
    "dt": "日期 yyyyMMdd", "scope": "区域层级 city/district", "region_key": "市为空串，区为区名",
    "xzq_name": "行政区", "jd_name": "街道", "grid_id": "网格编号", "slot": "15分钟时段 1–96",
    "charge_load_kw": "区域分时充电负荷 kW", "charge_load": "网格分时充电负荷 kW",
    "load_ratio": "负载率，0.01 表示 1%", "avg_load_kw": "日均负荷 kW，日功率和÷96",
    "energy_kwh": "日电量 kWh，功率和×0.25",
}


def context_for(table):
    # Avoid sending rows, values or an entire database dictionary to the model.
    names = list(dict.fromkeys([table, "ads_grid_15min", "ads_street_series", "ads_region_series",
                               "ads_kpi", "ads_district_supply"]))
    return {name: {"粒度": GRAINS[name], "字段": {k: v for k, v in DEFINITIONS.items()
                                             if k in ALLOWED[name] and not (
                                                 k == "charge_load" and name != "ads_grid_15min")}}
            for name in names[:5]}


def statistic_names(text):
    return [key for key, (_, pattern) in STATISTICS.items() if re.search(pattern, text)]


def verify_candidate(candidate, baseline, params, table):
    """A SELECT can be valid SQL but answer a different question. Enforce both."""
    provided = validate_sql(candidate, params, allowed_tables={table})
    reference = validate_sql(baseline, params, allowed_tables={table})
    if provided.rewritten_limit or provided.sql != reference.sql:
        raise SQLPolicyError("scope_mismatch", "生成的查询与指标、日期或区域约束不一致。")
    return provided.sql


async def statistics(query, question, link, area, allow_model):
    s = query.s
    stats = statistic_names(question)
    if s["grid"]:
        table, field = "ads_grid_15min", "charge_load"
        query.eq("grid_id", s["grid"])
    elif s["street"]:
        table, field = "ads_street_series", "charge_load_kw"
        query.area()
    else:
        table, field = "ads_region_series", "charge_load_kw"
        query.eq("scope", "district" if s["areas"] else "city")
        query.eq("region_key", link["focus"])
    expressions = [f"{func}({field}) AS {func.lower()}_kw" for func in stats]
    expressions.append(f"COUNT({field}) AS samples")
    suffix = f"FROM {table} WHERE {' AND '.join(query.where)} LIMIT :n"
    query.params["n"] = 1
    rule = f"SELECT {', '.join(expressions)} {suffix}"
    sql, method = rule, "规则"
    if allow_model:
        prompt = (
            "生成单条 MySQL SELECT。只输出包含 sql 字符串的 JSON 对象。仅支持日内充电负荷统计。"
            "按问题选择 MAX、MIN、AVG，顺序固定，分别命名 AS max_kw、min_kw、avg_kw。"
            "峰谷指 MAX 和 MIN。最后必须附 COUNT(相同字段) AS samples，缺测不填零。"
            "仅使用指定分时表的负荷字段。不要加入其他列、常量、注释、分号或额外条件。"
            "必须原样使用以下 FROM、WHERE 和 LIMIT 后缀及绑定变量：" + suffix +
            "。字段词典：" + json.dumps(context_for(table), ensure_ascii=False))
        parsed, source = await deepseek.request_json(question, prompt, 320)
        if isinstance(parsed, dict) and set(parsed) == {"sql"} and isinstance(parsed["sql"], str) and parsed["sql"].strip():
            try:
                sql = verify_candidate(parsed["sql"], rule, query.params, table)
                method = source
            except SQLPolicyError as exc:
                if exc.code != "parse_error":
                    raise
    query.api.generation = method
    query.api.degraded = method == "规则"
    query.api.definition = "分时网侧充电负荷，忽略缺测，均值分母为有效时段数"
    rows = await query.run(table, sql)
    point = rows[0]
    if not point["samples"]:
        raise QueryError("没有找到相关数据，当日负荷均缺测。", "empty")
    result = {STATISTICS[k][0] + "(kW)": point[k.lower() + "_kw"] for k in stats}
    result["有效时段数"] = point["samples"]
    summary = "，".join(f"{STATISTICS[k][0]} {point[k.lower() + '_kw']:,.2f} kW" for k in stats)
    return [result], "table", f"{s['dt']} {area}充电负荷，{summary}，共 {point['samples']} 个有效时段。", link
