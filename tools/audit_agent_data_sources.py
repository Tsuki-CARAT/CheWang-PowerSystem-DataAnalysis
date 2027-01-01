"""Read-only audit through the actual dashboard chat proxy and real stores."""
from pathlib import Path
import json
import sys
import math
from datetime import datetime

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT / "preparation/agent"))
from sql_engine import reader

OUT = ROOT / "delivery/local-integration/agent-data-audit"
CASES = {
    "history":"2026-09-07 全市日充电量",
    "realtime":"全市最新实时负荷",
    "forecast":"2026-09-07 全市 v5 预测评估指标",
    "hive":"Hive 全市日充电量 2026-09-07",
    "hbase":"HBase 桃浦镇 2026-09-07 全天充电负荷曲线",
    "multi":"分别查询Hive全市 2026-09-07 日充电量，HBase桃浦镇 2026-09-07 全天充电负荷曲线，实时全市最新负荷，v5全市预测评估指标",
}


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    results={}
    with httpx.Client(trust_env=False,timeout=40) as client:
        tools=client.get("http://127.0.0.1:8198/api/v1/agent/tools").raise_for_status().json()
        for name,question in CASES.items():
            cached = OUT / f"{name}.json"
            if "--reuse" in sys.argv and cached.exists():
                results[name] = json.loads(cached.read_text(encoding="utf-8"))
                print(f"REUSED {name}", flush=True)
                continue
            session=client.post("http://127.0.0.1:8198/api/v1/chat/sessions",json={}).raise_for_status().json()
            result=client.post(f"http://127.0.0.1:8198/api/v1/chat/sessions/{session['session_id']}/ask",
                               json={"question":question}).raise_for_status().json()
            results[name]=result
            (OUT / f"{name}.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
            print(json.dumps(dict(case=name,status=result["status"],answer=result.get("answer"),
                rows=result.get("rows"),source=result.get("source"),sql=result.get("sql"),
                meta=result.get("meta"),trace=result.get("trace")),ensure_ascii=False,default=str),flush=True)
    with reader() as cur:
        direct={}
        queries={
            "history":"SELECT dt,energy_kwh,pile_cnt FROM ads_kpi WHERE dt='20260907'",
            "history_recomputed":"SELECT SUM(charge_load)*0.25 AS energy_kwh FROM ads_grid_15min WHERE dt='20260907'",
            "realtime":"SELECT window_start,window_end,charge_load,veh,chg_veh,source_mode,last_update FROM rt_window ORDER BY window_start DESC LIMIT 1",
            "forecast":"SELECT dt,horizon,model_version,wape,mae,rmse,baseline_wape,n_scored FROM ads_forecast_metrics",
            "hbase_reference":"SELECT slot,charge_load_kw FROM ads_street_series WHERE dt='20260907' AND jd_name='桃浦镇' ORDER BY slot",
        }
        for name,sql in queries.items():
            cur.execute(sql)
            direct[name]=cur.fetchall()
    checks = {}
    def close(name, actual, expected):
        assert math.isclose(float(actual), float(expected), rel_tol=1e-10, abs_tol=1e-6), (name, actual, expected)
        checks[name] = {"passed": True, "actual": actual, "expected": expected}

    for name, result in results.items():
        assert result["status"] == "ok", (name, result["status"])
        assert result["meta"]["placeholder"] is False, name
        assert result["trace"].get("tables"), name
        checks[f"{name}_actual_source"] = {"passed": True, "tables": result["trace"]["tables"]}
    daily = direct["history"][0]["energy_kwh"]
    close("history_agent_vs_mysql", results["history"]["rows"][0]["kWh"], daily)
    close("history_vs_96slot_recomputation", daily, direct["history_recomputed"][0]["energy_kwh"])
    close("hive_vs_mysql", results["hive"]["rows"][0]["kWh"], daily)
    close("realtime_vs_mysql", results["realtime"]["rows"][0]["窗口负荷(kW)"], direct["realtime"][0]["charge_load"])
    assert direct["realtime"][0]["source_mode"] == "ods_replay"
    assert results["realtime"]["meta"]["source_mode"] == "ods_replay"
    refs = {int(r["slot"]): r["charge_load_kw"] for r in direct["hbase_reference"]}
    curve = results["hbase"]["rows"]
    assert len(curve) == len(refs) == 96
    assert {int(r["slot"]) for r in curve} == set(refs)
    for row in curve:
        close(f"hbase_slot_{row['slot']}", row["kW"], refs[int(row["slot"])])
    metrics = next(r for r in direct["forecast"] if r["dt"] == "20260907" and r["model_version"] == "cpw-swin-v5" and r["horizon"] == 1)
    forecast = results["forecast"]["rows"][0]
    close("forecast_wape_percent", forecast["WAPE(%)"], metrics["wape"] * 100)
    close("forecast_mae", forecast["MAE(kW)"], metrics["mae"])
    close("forecast_rmse", forecast["RMSE(kW)"], metrics["rmse"])
    multi = results["multi"]
    assert multi["trace"]["plan"]["method"] == "deepseek-v4-flash"
    assert all(s["status"] == "completed" for s in multi["trace"]["plan"]["steps"])
    assert {s["source"] for s in multi["source_results"]} == {"hive", "hbase", "realtime", "forecast"}
    for source in multi["source_results"]:
        expected = "hive" if source["source"] == "hive" else source["source"]
        assert source["rows"] == results[expected]["rows"], source["source"]
    checks["deepseek_multisource_plan"] = {"passed": True, "method": multi["trace"]["plan"]["method"], "sources": [s["source"] for s in multi["source_results"]]}
    report=dict(checked_at=datetime.now().astimezone().isoformat(),
                status="passed",reused_http_results="--reuse" in sys.argv,checks=checks,tools=tools,direct_queries=direct,
                results={name:dict(status=r["status"],source=r.get("source"),rows=r.get("rows"),
                                   meta=r.get("meta"),sql=r.get("sql"),trace=r.get("trace")) for name,r in results.items()})
    (OUT / "summary.json").write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding="utf-8")
    print(f"PASS {len(checks)} source and value checks",flush=True)


if __name__=="__main__":
    main()
