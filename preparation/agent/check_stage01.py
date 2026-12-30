"""Read-only acceptance for the local release. No access to model configuration."""
import argparse
import asyncio
import csv
from decimal import Decimal
from importlib.metadata import version
import json
import math
from pathlib import Path
import subprocess
import sys

import httpx

from domain import ROOT, PLATFORM, LAST, DISTRICTS, STREETS, catalog
from test_resolver import required_questions


def csv_rows(name):
    with (PLATFORM / name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def baseline():
    if not __debug__:
        raise RuntimeError("验收不能使用 -O 关闭断言。")
    assert sys.version_info >= (3, 11), "需要 asyncio.timeout"
    for pin in Path(__file__).with_name("requirements.txt").read_text().splitlines():
        name, expected = pin.split("==")
        assert version(name) == expected, name
    if (ROOT / ".git").exists():
        def git(*args):
            return subprocess.run(["git", "--no-optional-locks", *args], cwd=ROOT, capture_output=True,
                                  check=True, text=True, encoding="utf-8").stdout.strip()
        # Path checks only. Never open a credential file.
        assert git("check-ignore", "preparation/agent/.env")
        assert not git("ls-files", "--", "preparation/agent/.env")
        print("Git", git("branch", "--show-current"), git("rev-parse", "--short", "HEAD"))
    tables = catalog()
    print("基线", sys.version.split()[0], len(tables), "张物理表",
          sum(len(t["columns"]) for t in tables.values()), "列", len(DISTRICTS), "区", len(STREETS), "街道")
    trace = csv_rows("warehouse/dws_trace_20260907.csv")
    assert [int(p["slot"]) for p in trace] == list(range(1, 97))
    assert all(Decimal(p["source_kw"]) == Decimal(p["dwd_power_kw"]) for p in trace)
    return trace


async def verify(trace):
    from cpw_agent_api import app, supervisor
    # This instance runs only inside the verifier. ASGI sends requests to the
    # actual FastAPI handlers. Historical SQL is checked against the P1 gateway.
    supervisor.allow_model = False
    async with (httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://agent.local",
                                  trust_env=False) as client,
                httpx.AsyncClient(base_url="http://127.0.0.1:8320/api/v1/", timeout=10, trust_env=False) as gateway):
        health = (await gateway.get("health")).raise_for_status().json()
        assert health["source"] == "mysql" and health["read_only"] and health["days"] == 7

        async def p1(path, **params):
            payload = (await gateway.get(path, params=dict(dt=LAST, **params))).raise_for_status().json()
            meta = payload["meta"]
            assert meta["status"] == "ok" and meta["source"] == "mysql" and meta["placeholder"] is False
            return payload["data"]

        session = (await client.post("/api/v1/chat/sessions", json={"context": {"dt": LAST}})).raise_for_status().json()
        sid = session["session_id"]

        async def ask(q, status="ok"):
            payload = (await client.post(f"/api/v1/chat/sessions/{sid}/ask", json={"question": q})).raise_for_status().json()
            assert payload["status"] == status, (q, payload["conclusion"])
            if status == "ok":
                meta, audit = payload["meta"], payload["trace"]
                assert meta["placeholder"] is False and meta["provenance"] and meta["trace_id"]
                assert audit["row_count"] == len(payload["rows"]) and audit["requests"]
                assert payload["source"] in {"mysql", "forecast_archive"}
                assert audit["path"].startswith("规则")
                assert payload["link"] and 0 <= payload["link"]["slot"] <= 96
                if meta["source_mode"] == "historical_ads":
                    assert payload["sql"].startswith("SELECT ") and "cpw_app." in payload["sql"]
                    assert audit["read_only"] and audit["policy"] == "sqlglot/mysql"
                    assert audit["sql_template"] and meta["row_count"] <= 500
                else:
                    assert payload["sql"] is None
                    assert all(call["request"].startswith("GET http://127.0.0.1:8320/api/v1/") for call in audit["requests"])
            else:
                assert not payload["rows"] and not payload["link"]
            print(status, q, payload["conclusion"], payload["trace"]["query_ms"], "ms")
            return payload

        answers = [await ask(q) for q in required_questions()]
        assert len(answers) == 9
        assert [a["chart_type"] for a in answers] == [
            "single", "single", "bar_horizontal", "bar_horizontal", "single", "single", "single", "line", "table"]
        rows = [a["rows"] for a in answers]
        dim = csv_rows("hbase/street_dim.csv")
        kpi = await p1("kpi")
        assert rows[0][0]["桩数"] == kpi["pile_count"] == sum(int(r["pile_cnt"]) for r in dim)
        assert rows[1][0]["有桩网格"] == kpi["grid_with_pile_count"] == sum(int(r["piled_grid_cnt"]) for r in dim)
        assert math.isclose(kpi["energy_kwh"], float(sum(Decimal(r["source_kw"]) for r in trace) / 4))
        pile = {a: sum(int(p["pile_cnt"]) for p in dim if p["xzq_name"] == a) for a in DISTRICTS}
        assert rows[2] == [{"xzq_name": d, "桩数": pile[d]} for d in sorted(pile, key=pile.get, reverse=True)[:5]]
        streets = (await p1("rankings/streets", limit=len(dim)))["items"]
        assert len(streets) == len(dim)
        assert rows[3] == [{"jd_name": p["jd_name"], "kWh": p["value"]} for p in streets[:10]]
        assert answers[3]["link"]["street"] == streets[0]["jd_name"]
        series = (await p1("timeseries", scope="district", id="杨浦区"))["points"]
        capacity = sum(int(p["capacity_kw"]) for p in dim if p["xzq_name"] == "杨浦区")
        assert math.isclose(rows[4][0]["负载率百分比"], sum(p["charge_load"] for p in series) / 96 / capacity * 100)
        points = (await p1("heatmap", metric="load_ratio", slot=0))["points"]
        assert len(points) == kpi["grid_count"]
        assert rows[5][0]["网格数"] == sum(p["value"] is not None and p["value"] > .01 for p in points)
        del points
        assert answers[6]["link"]["slot"] == 72
        assert math.isclose(rows[6][0]["kW"], float(trace[71]["source_kw"]))
        assert math.isclose(rows[6][0]["kW"], (await p1("kpi", slot=72))["current"]["charge_load"])
        assert len(rows[7]) == 7
        assert rows[7] == [{"dt": p["dt"], "kWh": p["kwh"]} for p in kpi["week"]]
        assert answers[7]["link"]["dt"] == max(kpi["week"], key=lambda p: p["kwh"])["dt"]
        assert {r["xzq_name"]: r["桩数"] for r in rows[8]} == {d: pile[d] for d in ("杨浦区", "浦东新区")}
        assert f"{abs(pile['浦东新区']-pile['杨浦区']):,}" in answers[8]["conclusion"]

        street = await ask("桃浦镇桩数")
        assert street["rows"][0]["桩数"] == int(next(p["pile_cnt"] for p in dim if p["jd_name"] == "桃浦镇"))
        curve = await ask("杨浦区长海路街道全天负荷曲线")
        actual = (await p1("timeseries", scope="street", id="长海路街道"))["points"]
        assert curve["rows"] == [{"slot": p["slot"], "kW": p["charge_load"]} for p in actual]
        assert curve["link"]["street"] == "长海路街道" and curve["link"]["focus"] == "杨浦区"
        await ask("杨浦区9月6日18点充电负荷")
        follow = (await ask("浦东新区呢"))["scope"]
        assert (follow["district"], follow["dt"], follow["slot"]) == ("浦东新区", "2026-09-06", 72)
        assert (await ask("全市充电电量是多少"))["rows"][0]["kWh"] == kpi["energy_kwh"]
        assert len((await ask("日充电量最高的30个街道"))["rows"]) == 20
        assert (await ask("实时负荷"))["meta"]["source_mode"] == "ods_replay"
        assert (await ask("预测误差"))["meta"]["model_version"] == "cpw-swin-v5"
        assert [r["slot"] for r in (await ask("网格100_119第72时段预测负荷"))["rows"]] == [72]
        forecast = await ask("网格100_119 slot 72 四步预测")
        assert forecast["source"] == "forecast_archive" and [r["slot"] for r in forecast["rows"]] == [73, 74, 75, 76]
        tail = await ask("网格100_119 slot 95 四步预测")
        assert [r["slot"] for r in tail["rows"]] == [96] and tail["meta"]["status"] == "partial"
        await ask("网格100_119 slot 96 四步预测", "empty")
        jump = await ask("定位到杨浦区长海路街道18点")
        assert jump["trace"]["intent"] == "jump" and jump["link"]["slot"] == 72
        assert math.isclose(jump["rows"][0]["kW"], actual[71]["charge_load"])
        filtered = await ask("杨浦区负载率不超过百分之一的网格有几个")
        data = (await p1("heatmap", slot=0, metric="load_ratio"))["points"]
        assert filtered["rows"][0]["网格数"] == sum(
            p["xzq_name"] == "杨浦区" and p["value"] is not None and p["value"] <= .01 for p in data)
        del data
        for question, status in [("9月8日全市充电量", "empty"), ("杨浦区桃浦镇桩数", "clarify"),
                                 ("不存在镇的桩数", "clarify"), ("Hive 桩数", "unavailable"), ("HBase 桩数", "unavailable")]:
            assert not (await ask(question, status))["trace"]["requests"]
        print("通过：任务书 9 题、跨源对账、联动参数、范围澄清、追问与真实回放。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="只读查询本机 MySQL 与 8320，禁用模型")
    parser.add_argument("--catalog", action="store_true", help="输出 DDL 中的物理表及字段类型")
    args = parser.parse_args()
    trace = baseline()
    if args.catalog:
        print(json.dumps(catalog(), ensure_ascii=False, indent=2))
    if args.live:
        asyncio.run(verify(trace))
