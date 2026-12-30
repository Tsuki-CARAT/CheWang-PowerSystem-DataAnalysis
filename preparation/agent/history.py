"""Natural language slots → bound MySQL templates → verified chart facts."""
from datetime import date, timedelta

if __package__:
    from .domain import FIRST, LAST, METRICS, DISTRICTS, DAILY_METRICS, PILE_METRICS, STATIC_ARCHIVE_METRICS
    from .resolver import QueryError, need, window
    from .sql_engine import select
    from .sql_supplement import statistics
    from .reporting import fmt, energy_text, daily_energy, compare_areas, rank_note, curve_note, amount, metric_name
else:
    from domain import FIRST, LAST, METRICS, DISTRICTS, DAILY_METRICS, PILE_METRICS, STATIC_ARCHIVE_METRICS
    from resolver import QueryError, need, window
    from sql_engine import select
    from sql_supplement import statistics
    from reporting import fmt, energy_text, daily_energy, compare_areas, rank_note, curve_note, amount, metric_name

OPS = {op: op for op in (">", "<", ">=", "<=", "=")}


def empty(reason):
    raise QueryError("没有找到相关数据，" + reason, "empty")


def rank_answer(prefix, metric, by_street, rows, requested):
    """Describe the population, ordering and unit, using only the actual result rows."""
    item = METRICS[metric]
    key, noun = ("jd_name", "街镇") if by_street else ("xzq_name", "区")
    name = {"pile_count": "充电桩", "normal_pile_count": "正常充电桩",
            "station_cnt": "充电站"}.get(metric, item.title)
    order = "最多" if item.unit in ("根", "个") else "最高"
    if requested == 1:
        row = rows[0]
        verb = "共" if order == "最多" else "为"
        return f"{prefix}{name}{order}的{noun}是{row[key]}，{verb} {amount(metric,row[item.label])}。"
    listing = "、".join(f"{r[key]}（{amount(metric,r[item.label])}）" for r in rows)
    if len(rows) < requested:
        return f"{prefix}只有 {len(rows)} 个{noun}有有效数据，按{name}从高到低依次为{listing}。"
    return f"{prefix}{name}{order}的 {requested} 个{noun}依次是{listing}。"


def displayed(metric, value):
    return value * 100 if metric == "load_ratio" and value is not None else value


def scalar(metric, value, prefix, link):
    if value is None:
        empty("该范围的指标缺测或分母为零。")
    item = METRICS[metric]
    value = displayed(metric, value)
    if item.unit in ("个", "根"):
        subject = {"grid_count":"网格", "grid_with_pile_count":"有充电桩的网格"}.get(metric,item.title)
        answer = f"{prefix}共有 {amount(metric,value)}{subject}。"
    else:
        answer = f"{prefix}的{item.title}为 {amount(metric,value)}。"
    return [{item.label: value}], "single", answer, link


class DailyQuery:
    """Only trusted field/table identifiers and fixed fragments are interpolated."""
    def __init__(self, api, slots):
        self.api = api
        self.s = slots
        self.params = {"dt": slots["dt"].replace("-", "")}
        self.where = ["dt = :dt"]
        if slots["slot"]:
            self.eq("slot", slots["slot"])

    def eq(self, column, value):
        self.where.append(f"{column} = :{column}")
        self.params[column] = value

    def area(self, district_column="xzq_name"):
        areas = self.s["areas"]
        if len(areas) == 2:
            self.where.append(f"{district_column} IN (:area_a, :area_b)")
            self.params.update(area_a=areas[0], area_b=areas[1])
        elif areas:
            self.eq(district_column, areas[0])
        if self.s["street"]:
            self.eq("jd_name", self.s["street"])

    async def fetch(self, table, fields, *, order="", limit=1):
        self.params["n"] = limit
        sort = " ORDER BY " + order if order else ""
        sql = f"SELECT {fields} FROM {table} WHERE {' AND '.join(self.where)}{sort} LIMIT :n"
        return await self.run(table, sql)

    async def run(self, table, sql):
        rows = await select(self.api, table, sql, self.params, [self.params["dt"]])
        if not rows:
            empty("该日期、区域或网格没有匹配记录。")
        return rows


class HistoryAgent:
    name = "history"

    async def m01_three_objectives(self, api, day):
        """Run the three explicitly independent M01 read-only objectives."""
        partition = day.replace("-", "")
        specs = [
            ("桩数", "single", "SELECT SUM(pile_cnt) AS pile_cnt FROM ads_kpi WHERE dt = :dt",
             {"dt": partition}, "ads_kpi"),
            ("日电量最高的三个区", "bar_horizontal",
             "SELECT xzq_name, energy_kwh FROM ads_district_supply WHERE dt = :dt "
             "ORDER BY energy_kwh DESC, xzq_name LIMIT 3",
             {"dt": partition}, "ads_district_supply"),
            ("全市负荷最高的三个时段", "bar_horizontal",
             "SELECT slot, charge_load_kw FROM ads_region_series WHERE dt = :dt "
             "AND scope = :scope AND region_key = :region ORDER BY charge_load_kw DESC, slot LIMIT 3",
             {"dt": partition, "scope": "city", "region": ""}, "ads_region_series"),
        ]
        parts, sqls, records = [], [], []
        for index, (title, chart, sql, params, table) in enumerate(specs, 1):
            rows = await select(api, table, sql, params, [partition])
            if not rows:
                raise QueryError(f"{title}没有返回数据。", "empty")
            if index in (2, 3) and len(rows) != 3:
                raise QueryError(f"{title}需要3行，实际为{len(rows)}行。")
            if index == 1:
                value = rows[0].get("pile_cnt")
                if value is None:
                    raise QueryError("全市桩数汇总值缺失。")
                answer = f"上海市登记充电桩共 {int(value):,} 根。"
                display_rows = [{"指标": "全量充电桩", "数量(根)": int(value)}]
            elif index == 2:
                answer = "；".join(f"第{i}名 {r['xzq_name']}，{r['energy_kwh']:,.3f} kWh" for i, r in enumerate(rows, 1))
                display_rows = [{"名次": i, "区": r["xzq_name"], "日充电量(kWh)": r["energy_kwh"]}
                                for i, r in enumerate(rows, 1)]
            else:
                answer = "；".join(f"第{i}名 slot{r['slot']}（{window(r['slot'])}），{r['charge_load_kw']:,.2f} kW"
                                  for i, r in enumerate(rows, 1))
                display_rows = [{"名次": i, "slot": r["slot"], "时段": window(r["slot"]),
                                 "全市负荷(kW)": r["charge_load_kw"]} for i, r in enumerate(rows, 1)]
            records.append({"step_id": f"s{index}", "source": "history", "title": title, "rows": display_rows,
                            "chart_type": chart, "answer": answer, "sql": api.sql})
            parts.append({"step_id": f"s{index}", "title": title, "text": answer,
                          "rows": display_rows, "chart_type": chart,
                          "scope": {"dt": None if index == 1 else day}})
            sqls.append(api.sql)
        return records, parts, sqls

    async def compare_grid_quality(self, api, day, slot, grid_ids):
        """Classify the two explicitly named grid/slot values without losing either key."""
        if len(grid_ids) != 2 or grid_ids[0] == grid_ids[1] or not 1 <= int(slot) <= 96:
            raise QueryError("需要两个不同网格和一个有效的 15 分钟时段。")
        sql = ("SELECT grid_id, charge_load FROM ads_grid_15min "
               "WHERE dt = :dt AND slot = :slot AND grid_id IN (:grid_a, :grid_b) "
               "ORDER BY grid_id")
        rows = await select(api, "ads_grid_15min", sql,
                            {"dt": day.replace("-", ""), "slot": int(slot),
                             "grid_a": grid_ids[0], "grid_b": grid_ids[1]}, [day.replace("-", "")])
        found = {r["grid_id"]: r.get("charge_load") for r in rows}
        if set(found) != set(grid_ids):
            raise QueryError("两个网格没有都返回该时段记录，无法作完整对比。", "empty")
        result = []
        for grid in grid_ids:
            value = found[grid]
            result.append({"网格": grid, "slot": int(slot), "负荷(kW)": value,
                           "状态": "缺报" if value is None else "实报零" if value == 0 else "实报非零"})
        missing = next((r["网格"] for r in result if r["状态"] == "缺报"), None)
        zero = next((r["网格"] for r in result if r["状态"] == "实报零"), None)
        if missing is None or zero is None:
            raise QueryError("两个网格的返回状态与题目预期不符，已展示实测值但不下结论。")
        return result, (f"{day} {window(slot)}，{missing} 未上报（负荷为 NULL），"
                        f"{zero} 已上报且负荷为 0 kW。实报零与缺报是不同状态。")

    async def grid_slot_values(self, api, day, slot, grid_ids):
        """Read historical values for the exact live-ranked grid keys."""
        if not grid_ids:
            return {}
        params = {"dt": day.replace("-", ""), "slot": int(slot)}
        binds = []
        for index, grid_id in enumerate(grid_ids):
            key = f"grid_{index}"
            params[key] = grid_id
            binds.append(f":{key}")
        sql = ("SELECT grid_id, charge_load FROM ads_grid_15min "
               f"WHERE dt = :dt AND slot = :slot AND grid_id IN ({', '.join(binds)}) "
               "ORDER BY grid_id")
        rows = await select(api, "ads_grid_15min", sql, params, [day.replace("-", "")])
        return {row["grid_id"]: row.get("charge_load") for row in rows}

    async def interval_energy(self, api, day, first_slot, end_slot):
        """Integrate a half-open city interval over validated 15-minute bins."""
        sql = ("SELECT slot, charge_load_kw FROM ads_region_series "
               "WHERE dt = :dt AND scope = :scope AND region_key = :region "
               "AND slot >= :first_slot AND slot < :end_slot ORDER BY slot")
        params = {"dt": day.replace("-", ""), "scope": "city", "region": "",
                  "first_slot": first_slot, "end_slot": end_slot}
        rows = await select(api, "ads_region_series", sql, params, [day.replace("-", "")])
        expected = end_slot - first_slot
        if len(rows) != expected or [r.get("slot") for r in rows] != list(range(first_slot, end_slot)) or any(
                r.get("charge_load_kw") is None for r in rows):
            raise QueryError(f"区间需要 {expected} 个完整时段，实际读到 {len(rows)} 个。")
        value = sum(float(r["charge_load_kw"]) * 0.25 for r in rows)
        return ([{"时段数": expected, "区间电量（kWh）": value}], "single",
                f"{day} 全市第 {first_slot} 至第 {end_slot-1} 时段（半开区间）电量为 {value:,.2f} kWh，按各段平均功率乘 0.25 小时后求和。",
                {"dt": day, "district": "上海市", "slot": first_slot})

    async def query(self, api, q, s):
        metric, day, areas, street = s["metric"], s["dt"], s["areas"], s["street"]
        slot, grid, item = s["slot"] or 0, s["grid"], METRICS[metric]
        static_pile = metric in STATIC_ARCHIVE_METRICS and not s.get("week")
        area = "网格 " + grid if grid else street or "、".join(areas) or "上海市"
        link = dict(dt=None if static_pile else day, focus=areas[0] if areas else "", slot=slot)
        if metric in {"pile_count", "energy_kwh", "charge_load", "capacity_kw", "avg_load_kw", "load_ratio"}:
            link["metric"] = item.column
        if street:
            link["street"] = street
        if grid:
            link["grid"] = grid
        prefix = (area if static_pile else (f"{day} {area}" if day else area)) + (window(slot) if slot else "")
        if slot and metric not in ("charge_load", "load_ratio"):
            need("该指标仅支持全天统计，请取消时段。")
        if s.get("intent") == "quality":
            if not slot or grid or street or areas:
                need("负荷质量分类需要全市或单个区域的一个 15 分钟时段。")
            sql = ("SELECT COUNT(*) AS total_count, "
                   "SUM(charge_load IS NULL) AS missing_count, "
                   "SUM(charge_load = :zero) AS reported_zero_count, "
                   "SUM(charge_load > :zero) AS reported_nonzero_count "
                   "FROM ads_grid_15min WHERE dt = :dt AND slot = :slot")
            rows = await select(api, "ads_grid_15min", sql,
                                {"dt": day.replace("-", ""), "slot": slot, "zero": 0}, [day.replace("-", "")])
            row = rows[0]
            missing, zero, nonzero = (int(row.get(k) or 0) for k in
                                      ("missing_count", "reported_zero_count", "reported_nonzero_count"))
            if int(row.get("total_count") or 0) != missing + zero + nonzero:
                raise QueryError("质量分类存在无法归类的读数，未合并到零值或缺报。")
            classified = missing + zero + nonzero
            answer = (f"{day} {window(slot)}全市有桩网格负荷质量分类共 {classified:,} 格，"
                      f"缺报 {missing:,} 格、实报零 {zero:,} 格、实报非零 {nonzero:,} 格。"
                      "缺报按负荷为空判定，实报零与缺报分开统计。")
            return [{"缺报（格）": missing, "实报零（格）": zero,
                     "实报非零（格）": nonzero, "分类总数（格）": classified}], "table", answer, link
        if s["week"]:
            return await self.week(api, q, link, s, area)
        query_slots = dict(s, dt=(day or LAST)) if static_pile else s
        query = DailyQuery(api, query_slots)
        if s.get("statistics"):
            return await statistics(query, q, link, area, api.allow_model)
        if s["threshold"] or (not grid and metric == "charge_load" and "网格" in q and "最高" in q):
            return await self.grid_filter(query, prefix, link)
        if s["ranking"] or len(areas) == 2:
            return await self.regions(query, prefix, link)
        if grid:
            if metric in ("grid_count", "grid_with_pile_count"):
                need("单网格不支持网格计数，请查询桩数或负荷。")
            query.eq("grid_id", grid)
            table = "ads_grid_15min" if slot or metric == "charge_load" else "ads_grid_heatmap"
            field = item.column
        elif slot or metric == "charge_load":
            table = "ads_street_series" if street else "ads_region_series"
            field = "charge_load_kw" if metric == "charge_load" else "load_ratio"
            if street:
                query.area()
            else:
                query.eq("scope", "district" if areas else "city")
                query.eq("region_key", areas[0] if areas else "")
        else:
            table = "ads_street_daily" if street else "ads_district_supply" if areas else "ads_kpi"
            field = item.column
            query.area()
        geo = "xzq_name, jd_name, " if grid else ""
        if metric == "charge_load" and not slot:
            points = await query.fetch(table, f"{geo}slot, {field}", order="slot", limit=96)
            if [p["slot"] for p in points] != list(range(1, 97)):
                raise QueryError("查询未返回完整有序的 96 个时段。")
            valid = [p for p in points if p[field] is not None]
            if not valid:
                empty("全天负荷均缺测。")
            peak = max(valid, key=lambda p: p[field])
            link["slot"] = peak["slot"]
            if grid:
                link.update(focus=peak["xzq_name"], street=peak["jd_name"])
            rows = [{"slot": p["slot"], item.label: p[field]} for p in points]
            if note := curve_note(rows):
                api.insights.append(note)
            peaks = [window(p["slot"]) for p in valid if p[field] == peak[field]]
            times = "、".join(peaks[:3]) + (f"等 {len(peaks)} 个时段" if len(peaks) > 3 else "")
            coverage = "全天 96 点" if len(valid) == 96 else f"全天 96 个时段中有 {len(valid)} 个有效读数，有效时段的"
            return rows, "line", f"{day} {area}的{coverage}充电负荷峰值为 {peak[field]:,.2f} kW，出现在{times}。", link
        row = (await query.fetch(table, geo + field))[0]
        if grid:
            link.update(focus=row["xzq_name"], street=row["jd_name"])
            api.insights.append(f"网格 {grid} 位于{row['xzq_name']}{row['jd_name']}。")
        if metric == "load_ratio":
            api.insights.append(("该时段的充电负荷" if slot else "全天平均充电负荷") + "除以总额定容量，得到负载率。")
        elif metric == "energy_kwh":
            api.insights.append("日充电量由全天各 15 分钟时段的网侧充电负荷乘以 0.25 小时后累加得到。")
        return scalar(metric, row[field], prefix, link)

    async def daily_district_ranks(self, api, slots, expected):
        """Read one bounded snapshot. Check the population before taking N per day."""
        metric = slots["metric"]
        if (metric not in DAILY_METRICS or not slots.get("confirmed_city") or
                slots["areas"] or slots["rank_street"] or not 1 <= slots["top"] <= 20):
            raise QueryError("请指定全市区榜的单一指标和排名数量。")
        item = METRICS[metric]
        field = item.column
        sql = (f"SELECT dt, xzq_name, {field} FROM ads_district_supply "
               f"WHERE dt BETWEEN :start AND :end ORDER BY dt, {field} DESC, xzq_name LIMIT :n")
        params = dict(start=expected[0], end=expected[-1], n=len(expected)*len(DISTRICTS))
        points = await select(api, "ads_district_supply", sql, params, expected)
        groups = {day: [] for day in expected}
        for row in points:
            if row["dt"] not in groups or row[field] is None:
                raise QueryError("区榜日期或指标缺失，无法完整排名。")
            groups[row["dt"]].append(row)
        rows, boards = [], []
        for dt, group in groups.items():
            if sorted(p["xzq_name"] for p in group) != DISTRICTS:
                raise QueryError(f"{date.fromisoformat(dt)} 的行政区数据不完整或有重复，未用其他日期补齐。")
            board = [{"xzq_name": p["xzq_name"], item.label: p[field]} for p in group[:slots["top"]]]
            boards.append(board)
            rows.extend({"dt": date.fromisoformat(dt).isoformat(), "名次": n, **entry}
                        for n,entry in enumerate(board,1))
        first, last = slots["date_range"]
        count = len(boards[0])
        title = metric_name(metric)
        same = all(board == boards[0] for board in boards)
        if same:
            places = "第一名" if count == 1 else f"前 {count} 名"
            answer = (f"{first} 至 {last} 共 {len(boards)} 天，每天的{places}及数值均相同。"
                      + rank_answer("上海市",metric,False,boards[0],count))
        else:
            leaders = "、".join(f"{date.fromisoformat(dt)} {board[0]['xzq_name']}（{amount(metric,board[0][item.label])}）"
                               for dt,board in zip(expected,boards))
            answer = f"上海市每天按{title}取前 {count} 个区。各日第一名分别是{leaders}。"
        if count > 1 and same:
            api.insights.append(rank_note(metric,boards[0],"xzq_name"))
        if count < slots["top"]:
            answer += f"上海市共 {count} 个区，已全部列出。"
        api.definition = (f"{item.definition} 读取 {len(points)} 条区日记录，按日期分组，"
                          f"各组按{title}降序、区名升序取前 {count} 名。")
        return rows,"table",answer,None

    async def week(self, api, q, link, slots, area):
        selected = slots.get("date_range")
        if not selected or not FIRST <= selected[0] < selected[1] <= LAST:
            raise QueryError("逐日查询需要明确且有效的起止日期。")
        start, end = map(date.fromisoformat, selected)
        expected = [(start + timedelta(days=i)).strftime("%Y%m%d")
                    for i in range((end - start).days + 1)]
        metric = slots["metric"]
        if metric not in DAILY_METRICS:
            raise QueryError("不支持此逐日指标。")
        if slots["ranking"]:
            return await self.daily_district_ranks(api, slots, expected)
        item = METRICS[metric]
        params = dict(start=expected[0], end=expected[-1], n=len(expected))
        table, filters = "ads_kpi", ""
        if slots["grid"]:
            table, filters = "ads_grid_heatmap", " AND grid_id = :grid"
            params["grid"] = slots["grid"]
        elif slots["areas"]:
            table, filters = "ads_district_supply", " AND xzq_name = :district"
            params["district"] = slots["areas"][0]
            if slots["street"]:
                table = "ads_street_daily"
                filters += " AND jd_name = :street"
                params["street"] = slots["street"]
        elif not slots.get("confirmed_city"):
            raise QueryError("请先确认逐日查询的地区。")
        sql = (f"SELECT dt, {item.column} FROM {table} WHERE dt BETWEEN :start AND :end"
               f"{filters} ORDER BY dt LIMIT :n")
        points = await select(api, table, sql, params, expected)
        if not points:
            empty(f"所选日期范围和地区没有{item.title}数据。")
        if [p["dt"] for p in points] != expected or any(p[item.column] is None for p in points):
            raise QueryError("指定范围内有日期缺失或指标缺测，无法准确比较。")
        rows = [{"dt": date.fromisoformat(p["dt"]).isoformat(), item.label: p[item.column]} for p in points]
        if metric in PILE_METRICS:
            values = [row[item.label] for row in rows]
            title = "登记充电桩" if metric == "pile_count" else "正常充电桩"
            if min(values) == max(values):
                answer = f"{start} 至 {end}，{area}每天的{title}均为 {fmt(values[0])} 根，所选各天相同。"
            else:
                listing = "、".join(f"{r['dt']} 为 {fmt(r[item.label])} 根" for r in rows)
                answer = f"{area}各天{title}数量分别为{listing}。"
            return rows, "table", answer, None
        answer, winner = daily_energy(q, area, rows, api.insights)
        if not winner:
            return rows, "line", answer, None
        link["dt"] = winner
        return rows, "line", answer, link

    async def grid_filter(self, query, prefix, link):
        s = query.s
        slot, threshold = link["slot"], s["threshold"]
        if not threshold and (not slot or s["grid"] or len(s["areas"]) > 1):
            need("查询最高负荷网格时请指定一个时段和单个区域。")
        query.area()
        if threshold:
            op, bound = OPS[threshold["op"]], threshold["ratio"]
            query.params["threshold"] = bound
            fields = f"COUNT(load_ratio) AS valid_count, SUM(load_ratio {op} :threshold) AS matched"
            result = (await query.fetch("ads_grid_15min" if slot else "ads_grid_heatmap", fields))[0]
            if not result["valid_count"]:
                empty("该范围没有有效负载率读数。")
            count, valid = int(result["matched"]), int(result["valid_count"])
            relation = {">":"超过","<":"低于",">=":"不低于","<=":"不超过","=":"等于"}[op]
            basis = "" if slot else "全天"
            answer = f"{prefix}{basis}负载率{relation} {bound * 100:g}% 的网格共有 {count:,} 个。"
            query.api.insights.append(f"{valid:,} 个网格有有效负载率，其中 {count/valid:.2%} 满足条件。缺测或分母为零的网格不计入。")
            return [{"网格数": count}], "single", answer, link
        query.where.append("charge_load IS NOT NULL")
        best = (await query.fetch("ads_grid_15min", "grid_id, xzq_name, jd_name, charge_load",
                                  order="charge_load DESC, grid_id"))[0]
        link.update(grid=best["grid_id"], focus=best["xzq_name"], street=best["jd_name"])
        query.api.insights.append(f"该网格位于{best['xzq_name']}{best['jd_name']}。排名只比较这个 15 分钟时段内的有效负荷。")
        return [{"grid_id": best["grid_id"], "kW": best["charge_load"]}], "table", (
            f"{prefix}充电负荷最高的是网格 {best['grid_id']}，负荷为 {fmt(best['charge_load'])} kW。"), link

    async def regions(self, query, prefix, link):
        s = query.s
        metric, day, areas = s["metric"], s["dt"], s["areas"]
        slot, item = link["slot"], METRICS[metric]
        if metric == "charge_load" and not slot:
            need("分区负荷排名或对比请指定时段，全天可查询日均功率。")
        by_street = s["rank_street"]
        if slot:
            table = "ads_street_series" if by_street else "ads_region_series"
            field = "charge_load_kw" if metric == "charge_load" else "load_ratio"
            if not by_street:
                query.eq("scope", "district")
        else:
            table = "ads_street_daily" if by_street else "ads_district_supply"
            field = item.column
        query.area("region_key" if slot and not by_street else "xzq_name")
        key = "jd_name" if by_street else "xzq_name"
        names = "xzq_name, jd_name" if by_street else "xzq_name"
        query.where.append(f"{field} IS NOT NULL")
        items = await query.fetch(table, f"{names}, {field}", order=f"{field} DESC, {names}",
                                  limit=2 if len(areas) == 2 else s["top"])
        if len(areas) == 2 and {p[key] for p in items} != set(areas):
            empty("对比区域中存在缺测。")
        link.update(focus=items[0]["xzq_name"])
        if by_street:
            link["street"] = items[0][key]
        rows = [{key: p[key], item.label: displayed(metric, p[field])} for p in items]
        if len(areas) == 2:
            when = "" if metric in STATIC_ARCHIVE_METRICS else day + (" " + window(slot) if slot else "")
            return rows, "table", compare_areas(when, metric, rows), link
        if note := rank_note(metric, rows, key):
            query.api.insights.append(note)
        return rows, "bar_horizontal", rank_answer(prefix, metric, by_street, rows, s["top"]), link
