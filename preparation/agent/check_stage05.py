"""Real stage-5 acceptance checks.

The checks call the local HiveServer2, HBase REST endpoint and the existing
read-only gateway. No fixtures, monkeypatches, or business constants are used.
The JSON report records shapes, provenance and planning method without secrets.
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from cluster_probe import probe
from cpw_agent import SupervisorAgent
from source_execution import source_questions, explicit_sources


async def main():
    started = time.perf_counter()
    checks = []
    status = probe()
    checks.append({"name": "cluster-readiness", "hive": bool(status["hive"].get("ready")),
                   "hbase": bool(status["hbase"].get("ready"))})
    if not status["hive"].get("ready") or not status["hbase"].get("ready"):
        raise SystemExit(json.dumps({"status": "blocked", "checks": checks}, ensure_ascii=False))

    agent = SupervisorAgent(allow_model=False)
    sid = "stage5-acceptance"

    async def ask(question, expect="ok"):
        result = await agent.turn(sid, question)
        if result["status"] != expect:
            raise AssertionError(f"{question}: {result.get('status')} {result.get('answer')}")
        if expect == "ok":
            assert result["meta"].get("placeholder") is False
            assert result["trace"].get("read_only") is True
            assert result["rows"] or result["source_results"]
        checks.append({"name": question, "status": result["status"],
                       "source": result.get("source"), "rows": len(result.get("rows", [])),
                       "sources": [x.get("source") for x in result.get("source_results", [])],
                       "plan_method": result.get("trace", {}).get("plan", {}).get("method")})
        return result

    await ask("Hive 全市日充电量 2026-09-07")
    await ask("Hive 桃浦镇 2026-09-07 全天充电负荷曲线")
    await ask("HBase 桃浦镇 2026-09-07 全天充电负荷曲线")
    paired = await ask("Hive和HBase核对桃浦镇 2026-09-07 全天充电负荷曲线是否一致")
    assert len(paired["rows"]) == 96
    assert all(row["差值"] == 0 for row in paired["rows"] if row["差值"] is not None)
    assert paired["meta"]["sources"]

    combined = await ask("分别查询Hive全市 2026-09-07 日充电量，HBase桃浦镇 2026-09-07 全天充电负荷曲线，实时全市最新负荷，v5全市预测评估指标")
    assert {x["source"] for x in combined["source_results"]} == {"hive", "hbase", "realtime", "forecast"}

    # Same-date propagation is explicit and deterministic for multi-source turns.
    parts = source_questions("分别查询Hive全市 2026-09-07 日充电量，HBase桃浦镇全天负荷曲线",
                             explicit_sources("分别查询Hive全市 2026-09-07 日充电量，HBase桃浦镇全天负荷曲线"))
    assert all("2026-09-07" in text for text in parts.values())
    assert explicit_sources("预测v5评估指标") == ["forecast"]

    await ask("Hive 全市 2026-10-01 日充电量", expect="empty")
    await ask("Hive 网格999_999的桩数", expect="empty")
    await ask("Hive 全市桩数与实时负荷求差值", expect="clarify")
    denied = await ask("Hive 全市桩数; DROP TABLE x", expect="rejected")
    assert not denied.get("sql")

    report = {"status": "passed", "elapsed_ms": round((time.perf_counter() - started) * 1000),
              "checks": checks, "limitations": [
                  "Hive/HBase are two query surfaces over the same MySQL ADS teaching snapshot.",
                  "This acceptance validates realtime through the read-only gateway, not Kafka/Flink lifecycle; freshness follows the actual latest event.",
              ]}
    out = Path(__file__).parents[2] / "work" / "stage5-acceptance.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
