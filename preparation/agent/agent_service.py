"""Read-only CPW tools. All business values must come from a verified gateway response."""
import re
import time
import os
import httpx

if __package__:
    from .selection import selected, choice, label, versions
else:
    from selection import selected, choice, label, versions

if __package__:
    from .history import HistoryAgent, fmt
    from .outlook_query import answer_outlook
    from .resolver import QueryError, need, window
else:
    from history import HistoryAgent, fmt
    from outlook_query import answer_outlook
    from resolver import QueryError, need, window


BASE = "http://127.0.0.1:" + str(int(os.getenv("CPW_GATEWAY_PORT", "8320"))) + "/api/v1/"
DEMO = os.getenv("CPW_AGENT_STREAM") == "continuous_demo"


class Gateway:
    def __init__(self):
        self.calls = []
        self.deadline = time.monotonic() + 9
        self.sql = None
        self.template = None
        self.allow_model = False
        self.generation = None
        self.degraded = False
        self.definition = None
        self.insights = []

    async def read(self, path, **params):
        forecast = path.startswith("forecast/")
        experimental = forecast and choice() == "full82"
        if forecast and selected.get():
            params["model"] = choice()
        async with httpx.AsyncClient(base_url=BASE, trust_env=False, timeout=8) as client:
            response = await client.get(path, params=params)
        if response.status_code == 409 and path.endswith("/outlook"):
            raise QueryError("预测发布版本发生冲突，请重新核对版本后再查。")
        if response.status_code == 404:
            raise QueryError("没有找到对应日期或网格的数据。", "empty")
        response.raise_for_status()
        payload = response.json()
        meta, data = payload["meta"], payload["data"]
        mode = ("ods_replay" if path == "realtime/current" or
                path == "heatmap" and params.get("source") == "realtime" else
                "historical_replay" if path.startswith("forecast/") else "historical_ads")
        if mode == "ods_replay" and DEMO:
            mode = "continuous_demo"
        if experimental:
            mode = "experimental_replay"
        source = "forecast_archive" if experimental or path.endswith("/outlook") else "mysql"
        states = ("running", "stale", "ok") if mode in ("ods_replay","continuous_demo") else ("ok",)
        if source == "forecast_archive":
            states = ("ok", "partial", "missing")
        elif mode in ("ods_replay","continuous_demo"):
            states = (*states, "waiting")
        if (meta.get("source") != source or meta.get("source_mode") != mode
                or meta.get("placeholder") is not False or meta.get("status") not in states
                or (forecast and meta.get("model_version") != versions[choice()])
                or (experimental and (meta.get("scenario") is not True or not meta.get("release_id")))
                or (mode == "continuous_demo" and meta.get("demo") is not True)
                or meta.get("data_unavailable") or not isinstance(data, dict)
                or data.get("placeholder") or not meta.get("provenance")):
            raise QueryError("网关未提供可核验的正式数据，已停止查询。")
        if forecast and selected.get():
            if not meta.get("release_id") or any(
                call["meta"].get("release_id") != meta["release_id"] for call in self.calls
                if call["meta"].get("model_version") in versions.values()
            ):
                raise QueryError("模型发布版本变化，请重新查询。", "unavailable")
        self.calls.append({"request": "GET " + str(response.request.url), "meta": meta})
        if meta["status"] == "waiting":
            raise QueryError("等待数据，尚无回放窗口。", "empty")
        if meta["status"] == "missing":
            if path.endswith("/outlook") and params.get("slot") == 96:
                raise QueryError("所有预测目标均超出当日回放范围，没有次日预测。", "empty")
            raise QueryError("没有找到相关数据，目标时段缺测或超出回放日。", "empty")
        return data


class RealtimeAgent:
    name = "realtime"

    async def query(self, api, q, s):
        if s["areas"] or s.get("grid"):
            need("目前只支持全市最新回放窗口和告警汇总。")
        current = await api.read("realtime/current")
        start, end = current["window_start"], current["window_end"]
        if s.get("explicit_dt") and start[:10] != s["dt"] or s.get("slot") and s["slot"] != current["slot"]:
            need("实时统计仅提供最后一个回放窗口，请取消指定日期和时段。")
        realtime = current["realtime"]
        stale = api.calls[-1]["meta"]["status"] == "stale"
        label = ("回放已断流，最后保存的窗口为" if stale else "课程回放窗口为") + f" {start[:10]} {start[11:16]}–{end[11:16]}"
        if DEMO:
            label = "隔离演示 · " + label
        link = dict(dt=start[:10], slot=current["slot"])
        if s.get("tool") == "alerts" or (not s.get("tool") and ("告警" in q or "预警" in q)):
            if re.search("数量|几条|多少|总数|条数", q) and not s["top"]:
                return [{"告警数":realtime["alert_count"]}], "single", f"{label}，上海全市共有 {realtime['alert_count']} 条告警。", link
            alert_limit = s["top"] or len(current["alerts"])
            rows = [{k: alert[k] for k in ("rule_id", "grid_id", "level", "metric_value", "threshold")}
                    for alert in current["alerts"][:alert_limit]]
            if rows:
                grids = {r["grid_id"] for r in rows if r["grid_id"]}
                city = sum(not r["grid_id"] for r in rows)
                api.insights.append(f"列出的 {len(rows)} 条告警涉及 {len(grids)} 个不同网格，"
                                    f"其中全市级告警 {city} 条。")
            return rows, "table", f"{label}，上海全市共有 {realtime['alert_count']} 条告警，本次列出 {len(rows)} 条。", link
        if s.get("metric") not in ("charge_load", None):
            need("实时窗口当前支持负荷或告警查询。")
        value = realtime["charge_load"]
        rows = [{"窗口负荷(kW)": value, "离线负荷(kW)": (current.get("offline") or {}).get("charge_load"),
                 "差值(kW)": current["delta"]["charge_load"]}]
        offline = rows[0]["离线负荷(kW)"]
        if value is None:
            raise QueryError("该窗口充电负荷缺测。", "empty")
        if offline is not None:
            api.insights.append(f"同一窗口的离线负荷为 {fmt(offline)} kW，" +
                                ("与回放值一致。" if value == offline else f"与回放值相差 {abs(value-offline):,.6g} kW。"))
        else:
            api.insights.append("同一窗口缺少离线负荷，无法核对差值。")
        return rows, "table", f"{label}，上海全市充电负荷为 {fmt(value)} kW。", link


class ForecastAgent:
    name = "forecast"

    async def query(self, api, q, s):
        if s.get("intent") == "outlook_details":
            return await answer_outlook(api, s)
        name = "实验 full82" if choice() == "full82" else "v5"
        day, grid, slot = s["dt"], s.get("grid"), s.get("slot")
        if re.search(r"模型版本|预测版本|版本号", q) and not re.search(r"评估|误差|负荷|电量|指标|曲线|预测值", q):
            contract = await api.read("forecast/release")
            version = contract.get("model_version")
            if not version:
                raise QueryError("正式预测发布契约未提供模型版本，未返回推测值。", "unavailable")
            return ([{"模型版本": version}], "table", f"{label()} 发布版本为 {version}。", dict(dt=None, slot=0))
        if s["areas"] or day != "2026-09-07":
            need("正式预测回放仅支持 2026-09-07 全市或指定网格。")
        link = dict(dt=day, slot=slot or 0)
        if s.get("tool") == "metrics" or (not s.get("tool") and re.search("误差|评估|精度|准确|指标|WAPE|MAE|RMSE", q, re.I)):
            if grid or slot:
                need("预测评估目前支持全市全天汇总。")
            scores = (await api.read("forecast/metrics", dt=day))["metrics"]
            row = {"WAPE(%)": scores["wape"] * 100, "MAE(kW)": scores["mae_kw"], "RMSE(kW)": scores["rmse_kw"]}
            names = {"WAPE": f"加权绝对百分比误差（WAPE）为 {row['WAPE(%)']:.4f}%",
                     "MAE": f"平均绝对误差（MAE）为 {scores['mae_kw']:,.4f} kW",
                     "RMSE": f"均方根误差（RMSE）为 {scores['rmse_kw']:,.4f} kW"}
            selected = [v for k,v in names.items() if k in q.upper()] or list(names.values())
            api.insights.append(f"评估使用全市全天 {scores['n']:,} 个可评分样本。")
            return [row], "table", f"{day} 上海市 {name} 负荷预测的" + "，".join(selected) + "。", link
        if s.get("metric") not in ("charge_load", None) or re.search("预警|告警|full82|车辆", q, re.I):
            need(f"目前支持{label()} 预测负荷和全市误差指标。")
        outlook = bool(re.search("下一时段|下一步|下个时段|下一窗口",q)) or (s.get("tool") == "outlook" if s.get("tool") else bool(re.search("未来|接下来|四步|下一个|后续|之后", q)))
        if outlook and grid and slot is not None:
            data = await api.read(f"forecast/grids/{grid}/outlook", dt=day, slot=slot)
            s["outlook_origin"] = True
            link["grid"] = grid
        elif outlook:
            need("四步回放请提供网格编号和最后输入时段，例如网格 100_119、slot 72。")
        else:
            path = f"forecast/grids/{grid}" if grid else "forecast/series"
            data = await api.read(path, dt=day)
            if grid:
                link["grid"] = grid
        if s.get("paired"):
            if (data.get("date") != day or data.get("horizon") != 1 or data.get("grid_id") != grid):
                raise QueryError("预测日期、网格或步长与请求不一致。")
            rows = []
            for p in data["points"]:
                if slot and p["slot"] != slot:
                    continue
                count = p["scored"] if grid else p["n_scored"]
                if count and p["actual_kw"] is not None and p["pred_kw"] is not None:
                    rows.append({"slot": p["slot"], "预测(kW)": p["pred_kw"], "实测(kW)": p["actual_kw"],
                                 "可评分样本": count})
            if not rows:
                raise QueryError("没有找到可同时评分的预测和实测值。", "empty")
            if len({r["slot"] for r in rows}) != len(rows):
                raise QueryError("预测目标时段不唯一。")
            api.definition = f"{name} 一步预测与同目标时段可评分样本实测值，排除不可评分记录"
            return rows, "table", f"{day} {grid or '全市'} {name} 同样本对照，共 {len(rows)} 个有效时段。", link
        rows = [{"slot": p["slot"], "kW": p["pred_kw"]} for p in data["points"]
                if p["slot"] is not None and (outlook or not slot or p["slot"] == slot)]
        if outlook and re.search(r"下一个|下一时段|下一步|下个时段|下一窗口", q):
            rows = rows[:1]
        if not rows:
            raise QueryError("没有找到预测记录。", "empty")
        if not any(r["kW"] is not None for r in rows):
            raise QueryError("没有找到相关数据，目标时段的预测缺测。", "empty")
        link["slot"] = rows[0]["slot"] if outlook else slot or 0
        valid = [r for r in rows if r["kW"] is not None]
        prefix = f"{day} " + (f"网格 {grid}" if grid else "上海全市") + f" 的 {name} 负荷预测"
        extra = "，超出回放日的时段无数据" if outlook and slot + 4 > 96 and "下一个" not in q else ""
        if outlook or len(rows) == 1:
            values = "、".join(window(r["slot"]) + ("缺测" if r["kW"] is None else f"为 {fmt(r['kW'])} kW") for r in rows)
            answer = f"{prefix}，{values}{extra}。"
            if outlook:
                api.insights.append(f"以{window(slot) if slot else '前日末窗'}为最后输入时段，后续每一步对应 15 分钟。")
        else:
            peak = max(r["kW"] for r in valid)
            times = "、".join(window(r["slot"]) for r in valid if r["kW"] == peak)
            answer = f"{prefix}中，{times}的预测负荷最高，为 {fmt(peak)} kW。"
            api.insights.append(f"共返回 {len(rows)} 个目标时段，{len(valid)} 个有有效预测值。")
        return rows, "line" if len(rows) > 1 else "table", answer, link
