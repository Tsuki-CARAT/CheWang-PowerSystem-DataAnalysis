"""Registered Hive/HBase business tools with shared dates, metrics and chart shapes."""
from __future__ import annotations
import re
from uuid import uuid4

try:
    from . import hive_engine
    from .domain import METRICS, STREETS, STATIC_ARCHIVE_METRICS, LAST
    from .history import fmt, scalar, displayed, rank_answer
    from .reporting import compare_areas, rank_note, curve_note
    from .resolver import QueryError, need, window
    from .cluster_adapters import HBaseAdapter
except ImportError:
    import hive_engine
    from domain import METRICS, STREETS, STATIC_ARCHIVE_METRICS, LAST
    from history import fmt, scalar, displayed, rank_answer
    from reporting import compare_areas, rank_note, curve_note
    from resolver import QueryError, need, window
    from cluster_adapters import HBaseAdapter

ORIGIN = "cpw_app TLS 只读 ADS 课程快照，未执行全量数仓重建"


def scope_link(s):
    link = dict(dt=s["dt"], focus=s["areas"][0] if s["areas"] else "", slot=s["slot"] or 0)
    if s.get("metric"):
        link["metric"] = s["metric"]
    if s.get("street"):
        link.update(street=s["street"], street_id=STREETS[s["street"]].code)
    if s.get("grid"):
        link["grid"] = s["grid"]
    return link


def record(api, source, result):
    locator = result.get("locator", {})
    meta = dict(source=source, source_mode="mysql_ads_snapshot", status="ok", placeholder=False,
                trace_id=uuid4().hex, query_ms=result["query_ms"], read_only=True,
                row_count=len(result["rows"]), origin=ORIGIN,
                provenance=[dict(table=result["table"], origin=ORIGIN, **locator,
                                 **({"partition": result["partition"]} if result.get("partition") else {}))])
    api.calls.append(dict(request=result.get("sql") or "HBase REST bounded read", meta=meta))
    if result.get("sql"):
        api.sql = result["sql"]
        api.template = result["sql"]
    return result["rows"]


class HiveAgent:
    name = "hive"

    async def query(self, api, q, s):
        metric = s.get("metric")
        if metric not in METRICS:
            need("Hive 查询请明确业务指标。")
        if s.get("week") or s.get("statistics") or s.get("threshold"):
            need("Hive 快照支持单日指标、区街道排名及96点负荷曲线，复杂统计请使用历史 MySQL。")
        slot, street, grid, areas = s["slot"] or 0, s.get("street"), s.get("grid"), s["areas"]
        item, link = METRICS[metric], scope_link(s)
        partition = s.get("dt") or (LAST if metric in STATIC_ARCHIVE_METRICS else None)
        if partition is None:
            need("请提供 Hive 业务快照日期。")
        filters = {"dt": partition.replace("-", "")}
        series = metric == "charge_load" or bool(slot)
        if slot and metric not in ("charge_load", "load_ratio"):
            need("该 Hive 指标只有全天口径，请取消时段。")
        if grid and series:
            need("Hive 课程快照未发布网格分时表，请查询网格全天指标或使用 MySQL 分时。")
        ranking = s.get("ranking") or len(areas) == 2
        if ranking and series and not slot:
            need("Hive 负荷排名请指定单个时段。")
        if grid:
            table, field = "ads_grid_heatmap", item.column
            filters["grid_id"] = grid
            fields = ["grid_id", "xzq_name", "jd_name", field]
        elif series:
            table = "ads_street_series" if street or s.get("rank_street") else "ads_region_series"
            field = "charge_load_kw" if metric == "charge_load" else "load_ratio"
            fields = ["slot", field]
            if table == "ads_region_series":
                filters["scope"] = "district" if areas or ranking else "city"
                if not ranking:
                    filters["region_key"] = areas[0] if areas else ""
            if ranking:
                fields = ["xzq_name", *(["jd_name"] if table == "ads_street_series" else []), field]
        else:
            table = ("ads_street_daily" if street or s.get("rank_street") else
                     "ads_district_supply" if areas or ranking else "ads_kpi")
            field = item.column
            fields = (["xzq_name", "jd_name"] if table == "ads_street_daily" else ["xzq_name"] if table == "ads_district_supply" else []) + [field]
        if street:
            filters.update(xzq_name=STREETS[street].district, jd_name=street)
        elif len(areas) == 1 and (not ranking or s.get("rank_street")):
            filters["xzq_name"] = areas[0]
        if slot:
            filters["slot"] = slot
        result = await hive_engine.select(table, fields, filters)
        data = record(api, "hive", result)
        if len(areas) == 2:
            data = [r for r in data if r["xzq_name"] in areas]
            if {r["xzq_name"] for r in data} != set(areas):
                raise QueryError("Hive 两区数据不完整。", "empty")
        if not data:
            raise QueryError("Hive 没有找到对应分区或地域记录。", "empty")
        area = grid or street or "、".join(areas) or "上海市"
        # Device inventory metrics come from a shared archive table. Keep the
        # partition date internal for query execution and provenance, while
        # omitting it from user-facing answers to avoid implying daily snapshots.
        static_archive = metric in STATIC_ARCHIVE_METRICS and not s.get("week")
        prefix = (area if static_archive else f"{s['dt']} {area}") + (window(slot) if slot else "")
        if ranking:
            if len(areas) != 2:
                expected = (sum(not areas or st.district == areas[0] for st in STREETS.values())
                            if s.get("rank_street") else 16)
                keys = [(r["xzq_name"], r.get("jd_name")) for r in data]
                if len(data) != expected or len(set(keys)) != expected:
                    raise QueryError("Hive 排名分区缺少地域或包含重复记录，未返回不完整排名。")
            count = 2 if len(areas) == 2 else s["top"]
            data = sorted((r for r in data if r[field] is not None),
                          key=lambda r: (-r[field], r.get("xzq_name", ""), r.get("jd_name", "")))[:count]
            if not data or len(areas) == 2 and len(data) != 2:
                raise QueryError("Hive 无法取得完整的有效对比值。", "empty")
            key = "jd_name" if s.get("rank_street") else "xzq_name"
            rows = [{key: r[key], item.label: displayed(metric, r[field])} for r in data]
            first = data[0]
            link["focus"] = first["xzq_name"]
            if key == "jd_name":
                link["street"] = first["jd_name"]
            if len(areas) == 2:
                when = "Hive " + s["dt"] + (" " + window(slot) if slot else "")
                return rows, "table", compare_areas(when, metric, rows), link
            answer = rank_answer("Hive " + prefix, metric, key == "jd_name", rows, count)
            if note := rank_note(metric,rows,key):
                api.insights.append(note)
            return rows, "bar_horizontal", answer, link
        if series and not slot:
            data.sort(key=lambda r: r["slot"])
            if [r["slot"] for r in data] != list(range(1, 97)):
                raise QueryError("Hive 96点曲线不完整，未返回部分曲线。")
            rows = [{"slot": r["slot"], item.label: displayed(metric, r[field])} for r in data]
            valid = [r for r in rows if r[item.label] is not None]
            if not valid:
                raise QueryError("Hive 该日曲线全部缺测。", "empty")
            peak = max(valid, key=lambda r: r[item.label])
            link["slot"] = peak["slot"]
            if note := curve_note(rows):
                api.insights.append(note)
            return rows, "line", f"Hive {prefix}负荷峰值为 {fmt(peak[item.label])} kW，位于{window(peak['slot'])}。", link
        if len(data) != 1:
            raise QueryError("Hive 查询未返回唯一业务记录。")
        if grid:
            link.update(focus=data[0]["xzq_name"], street=data[0]["jd_name"])
        return scalar(metric, data[0][field], "Hive " + prefix, link)


class HBaseAgent:
    name = "hbase"

    async def query(self, api, q, s):
        metric = s.get("metric")
        if metric is not None and metric not in METRICS:
            need("HBase 查询请明确业务指标。")
        street, grid, slot = s.get("street"), s.get("grid"), s["slot"] or 0
        if s.get("ranking") or s.get("week") or s.get("threshold") or s.get("statistics"):
            need("HBase 只允许单街道、单日96点曲线或网格最新快照，请补充查询范围。")
        if not street and not grid:
            need("HBase 请指定街道全名或网格编号。")
        adapter, item, link = HBaseAdapter(), METRICS.get(metric), scope_link(s)
        if metric is None:
            table = "cpw:street_daily" if street else "cpw:grid_latest"
            key = f"{STREETS[street].code}|{s['dt'].replace('-', '')}" if street else grid
            result = await adapter.get(table, key, ("dt", "xzq_name", "jd_name", "pile_cnt", "energy_kwh", "avg_load_kw", "load_ratio", "capacity_kw"))
            row = result.rows[0]
            if str(row.get("dt")) != s["dt"].replace("-", ""):
                need("HBase 网格最新快照只覆盖9月7日，请核对日期。")
            record(api, "hbase", dict(rows=result.rows, table=result.table, query_ms=result.query_ms, locator=result.locator))
            link.update(focus=row["xzq_name"], street=row["jd_name"])
            subject = street or f"网格 {grid}（{row['xzq_name']}{row['jd_name']}）"
            facts = [f"{name} {fmt(row[k])} {unit}" for k,name,unit in (
                ("pile_cnt","登记充电桩","根"),("energy_kwh","日充电量","kWh"),
                ("avg_load_kw","日均负荷","kW"),("capacity_kw","额定容量","kW")) if row.get(k) is not None]
            if not facts:
                raise QueryError("该快照的主要指标均缺测。","empty")
            return result.rows, "table", f"HBase {s['dt']} {subject}的快照显示，" + "，".join(facts) + "。", link
        if street and metric == "charge_load":
            result = await adapter.street_series(STREETS[street].code, s["dt"])
            rows = [{"slot": r["slot"], "kW": r["charge_load"]} for r in result.rows if not slot or r["slot"] == slot]
            chart = "line" if not slot else "single"
            if not rows or not any(r["kW"] is not None for r in rows):
                raise QueryError("HBase 对应负荷缺测。", "empty")
            valid = [r for r in rows if r["kW"] is not None]
            peak = max(valid, key=lambda r: r["kW"])
            link["slot"] = peak["slot"]
            if slot:
                answer = f"HBase {s['dt']} {street}{window(slot)}的充电负荷为 {fmt(peak['kW'])} kW。"
                chart = "table"
            else:
                answer = f"HBase {s['dt']} {street}全天 {len(valid)} 个有效时段中，充电负荷峰值为 {fmt(peak['kW'])} kW，出现在{window(peak['slot'])}。"
                if note := curve_note(rows):
                    api.insights.append(note)
        else:
            if slot or metric == "charge_load":
                need("HBase 网格最新快照只有全天指标，分时负荷请查询街道曲线。")
            table = "cpw:street_daily" if street else "cpw:grid_latest"
            key = f"{STREETS[street].code}|{s['dt'].replace('-', '')}" if street else grid
            field = item.column
            allowed = {"pile_cnt", "normal_pile_cnt", "energy_kwh", "avg_load_kw", "load_ratio", "capacity_kw", "veh_avg", "chg_avg", "station_cnt"}
            if street:
                allowed |= {"grid_cnt", "piled_grid_cnt"}
            if field not in allowed:
                need("HBase 当前快照未发布此指标，请选择已登记指标。")
            result = await adapter.get(table, key, ("dt", "xzq_name", "jd_name", field))
            row = result.rows[0]
            if str(row.get("dt")) != s["dt"].replace("-", ""):
                need("HBase 网格最新快照只覆盖其记录日期，请查询9月7日或改用历史 MySQL。")
            if grid:
                link.update(focus=row["xzq_name"], street=row["jd_name"])
            rows, chart, answer, link = scalar(metric, row[field], f"HBase {s['dt']} {street or grid}", link)
        record(api, "hbase", dict(rows=result.rows, table=result.table, query_ms=result.query_ms, locator=result.locator))
        return rows, chart, answer, link
