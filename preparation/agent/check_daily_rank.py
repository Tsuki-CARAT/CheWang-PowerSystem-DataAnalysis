"""Verify daily district rankings against the equipment register and independent daily queries."""
import asyncio
import csv
from collections import Counter
from decimal import Decimal

from cpw_agent import SupervisorAgent
from domain import ROOT, DISTRICTS
from query_requirements import DAYS


def register_counts():
    def records(filename):
        with (ROOT / "01-数据" / "dim" / filename).open(encoding="utf-8-sig", newline="") as stream:
            yield from csv.DictReader(stream)

    grids = {r["grid_id"]: r["xzq_name"] for r in records("sh_grid_500m.csv")}
    seen, totals, normal = set(), Counter(), Counter()
    for row in records("pile_info.csv"):
        assert row["pile_id"] and row["pile_id"] not in seen
        seen.add(row["pile_id"])
        district = grids[row["grid_id"]]
        totals[district] += 1
        if row["status"] == "正常":
            normal[district] += 1
    assert sorted(totals) == DISTRICTS
    print("档案去重桩数", len(seen), "正常桩数", normal.total())
    return {"桩数": totals, "正常桩数": normal}


async def check():
    agent = SupervisorAgent(allow_model=False)

    async def ask(q):
        result = await agent.turn("daily-check", q)
        assert result["status"] == "ok", (q, result["answer"])
        assert result["meta"]["placeholder"] is False and result["trace"]["read_only"]
        assert len(result["trace"]["requests"]) == 1
        return result

    counts = register_counts()
    query = "查询2026年9月1号到9月5号各天充电桩数量最多的5个区"
    result = await ask(query)
    print(result["answer"], result["sql"], result["trace"]["daily_rank"])
    assert result["scope"]["date_range"] == [DAYS[0], DAYS[4]]
    assert not result["scope"]["dt"] and not result["link"]
    assert len(result["rows"]) == 25
    assert result["trace"]["daily_rank"]["read_rows"] == 5 * len(DISTRICTS)
    assert result["trace"]["partitions"] == [day.replace("-", "") for day in DAYS[:5]]
    assert any("档案" in note for note in result["insights"])
    daily = await ask("充电桩数量最多的5个区，补充条件：补充字段：date，2026-09-05")
    assert len(daily["rows"]) == 5
    assert all(r["xzq_name"] in daily["answer"] for r in daily["rows"])
    assert daily["rows"] == [{"xzq_name": r["xzq_name"], "桩数": r["桩数"]} for r in result["rows"][-5:]]
    for label in ("桩数", "正常桩数", "kWh"):
        metric = "日充电量" if label == "kWh" else label
        week = await ask(f"课程7天每天各区{metric}排名")
        assert len(week["rows"]) == len(DAYS) * len(DISTRICTS)
        for day in DAYS:
            rows = [r for r in week["rows"] if r["dt"] == day]
            assert [r["名次"] for r in rows] == list(range(1, len(DISTRICTS) + 1))
            if label in counts:
                assert {r["xzq_name"]: r[label] for r in rows} == counts[label]
                assert [r[label] for r in rows] == sorted(counts[label].values(), reverse=True)
            else:
                single = await ask(f"{day}全市各区日充电量排名")
                assert [(r["xzq_name"], r[label]) for r in rows] == [
                    (r["xzq_name"], r[label]) for r in single["rows"]]
            if day in DAYS[:5] and label == "桩数":
                assert [r for r in result["rows"] if r["dt"] == day] == rows[:5]
        print(metric, len(week["rows"]), "条区日记录一致")
    selected = await ask("9月2日至4日每天杨浦区充电桩数量")
    assert [r["dt"] for r in selected["rows"]] == DAYS[1:4]
    assert all(r["桩数"] == counts["桩数"]["杨浦区"] for r in selected["rows"])
    for label in ("最高", "最低"):
        result = await ask(f"哪一天的电量{label}，补充条件：补充字段：date_range，课程7天，补充条件：补充字段：location，嘉定区")
        ordered = sorted(result["rows"],key=lambda r:r["kWh"],reverse=label=="最高")
        first, second = ordered[:2]
        assert result["link"]["dt"] == first["dt"]
        assert all(t in result["answer"] for t in (first["dt"],"嘉定区",label,"kWh"))
        gap = abs(Decimal(str(first["kWh"])) - Decimal(str(second["kWh"])))
        assert second["dt"] in result["insights"][0]
        assert f"{gap:,.4f}".rstrip("0").rstrip(".") in result["insights"][0]
    chain = await ask_chain(agent)
    assert chain["source_results"][0]["link"]["dt"] == chain["source_results"][1]["scope"]["dt"]
    assert len(chain["rows"]) == 96
    print("嘉定区最高日、最低日、极值日下钻验证通过")


async def ask_chain(agent):
    result = await agent.turn("daily-check","9月1日到5日嘉定区哪天电量最高，再看那天全天负荷曲线")
    assert result["status"] == "ok" and len(result["sqls"]) == 2
    assert all(step["scope"]["district"] == "嘉定区" for step in result["source_results"])
    return result


if __name__ == "__main__":
    asyncio.run(check())
