"""Real MySQL integration check. Run with the local agent environment."""
import asyncio
from cpw_agent import SupervisorAgent
from history import energy_text

QUESTION = "先请告诉我 9月7日桩最多的区和这个区电量前三的街镇以及第一名街镇的96点负荷和峰值"


async def check():
    agent = SupervisorAgent(allow_model=False)
    async def ask(q):
        result = await agent.turn("rank-check", q)
        print(result["status"], result["answer"])
        return result

    result = await ask(QUESTION)
    assert result["status"] == "ok"
    district, streets, series = result["source_results"]
    assert [len(s["rows"]) for s in (district, streets, series)] == [1,3,96]
    assert len(result["sqls"]) == 3
    assert district["rows"][0]["xzq_name"] == streets["link"]["focus"] == series["link"]["focus"]
    assert streets["rows"][0]["jd_name"] == series["link"]["street"]
    assert [r["slot"] for r in result["rows"]] == list(range(1,97))
    assert max(result["rows"],key=lambda r:r["kW"])["slot"] == result["link"]["slot"]
    assert abs(sum(r["kW"] for r in result["rows"])*0.25 - streets["rows"][0]["kWh"]) < 1e-6
    assert result["trace"]["initial_scope"] == {"district":"上海市","dt":district["scope"]["dt"]}
    assert [s["scope"]["district"] for s in (district,streets,series)] == [
        "上海市",district["rows"][0]["xzq_name"],district["rows"][0]["xzq_name"]]
    assert not streets["scope"]["street"] and series["scope"]["street"] == streets["rows"][0]["jd_name"]
    plan = result["trace"]["plan"]["steps"]
    assert [p["depends_on"] for p in plan] == [[],["s1"],["s2"],["s1","s2","s3"]]
    assert all(p["status"]=="completed" for p in plan)
    assert [p.get("rows") for p in plan] == [1,3,96,None]
    assert [c["step_id"] for c in result["trace"]["requests"]] == ["s1","s2","s3"]
    assert [s["sql"] for s in result["source_results"]] == result["sqls"]
    assert [p["text"] for p in result["answer_parts"]] == result["answer"].splitlines()
    assert all(row["jd_name"] in result["answer_parts"][1]["text"] for row in streets["rows"])
    assert energy_text(streets["rows"][0]["kWh"]) in result["insights"][1]
    assert energy_text(streets["rows"][0]["kWh"]-streets["rows"][1]["kWh"]) in result["insights"][0]
    assert not any(series["link"]["street"] in p["label"] for p in plan)
    assert [e["step_id"] for e in result["trace"]["events"]] == ["s1","s1","s2","s2","s3","s3","s4","s4"]
    assert district["link"]["metric"] == "pile_cnt" and streets["link"]["metric"] == "energy_kwh"
    assert series["link"]["metric"] == "charge_load"

    unclear = QUESTION.replace("这个区","")
    clarify = await ask(unclear)
    assert clarify["clarification"]["missing"] == ["street_scope"] and not clarify["trace"]["requests"]
    city = await ask(unclear + "，补充条件：补充字段：street_scope，全市街镇")
    assert city["trace"]["plan"]["steps"][1]["depends_on"] == []
    assert city["source_results"][1]["scope"]["district"] == "上海市"
    assert "xzq_name =" not in city["sqls"][1]
    assert city["link"]["street"] == city["source_results"][1]["rows"][0]["jd_name"]
    inside = await ask(unclear + "，补充条件：补充字段：street_scope，排名第一的区内")
    assert inside["rows"] == result["rows"]
    assert inside["sqls"] == result["sqls"]
    pair = await ask("比较9月6日和9月7日杨浦区的充电量")
    assert len(pair["answer_parts"]) == 2 and pair["insights"]
    assert all(not isinstance(v,dict) for row in pair["rows"] for v in row.values())
    assert len(pair["scope"]["dates"]) == 2 and not pair["scope"]["dt"]
    independent = await ask("9月7日全市充电桩数量和日充电量")
    assert len(independent["rows"]) == len(independent["source_results"]) == 2
    assert all(row["结果"] in independent["answer"] for row in independent["rows"])
    second = await ask("9月6日电量最高的区和该区桩数前五的街镇以及第二名街镇的96点负荷和峰值")
    assert second["link"]["street"] == second["source_results"][1]["rows"][1]["jd_name"]
    assert len(second["source_results"][1]["rows"]) == 5
    ambiguous = QUESTION.replace("第一名街镇的","")
    follow = await ask(ambiguous)
    assert follow["clarification"]["missing"] == ["street_position"]
    completed = await ask(ambiguous+"，补充条件：第2名")
    assert completed["link"]["street"] == streets["rows"][1]["jd_name"]
    assert len((await ask("9月7日上海96点负荷和峰值"))["rows"]) == 96
    invalid = "9月6日杨浦区18:07的负荷"
    assert (await ask(invalid))["clarification"]["missing"] == ["slot"]
    fixed = await ask(invalid+"，补充条件：第73时段")
    assert fixed["scope"]["district"] == "杨浦区" and fixed["scope"]["slot"] == 73


if __name__ == "__main__":
    asyncio.run(check())
