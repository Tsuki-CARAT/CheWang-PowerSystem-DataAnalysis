import asyncio
from unittest.mock import patch

from cpw_agent import SupervisorAgent, parse_conditional_request


M10 = ("先查9月7日实时slot73的缺网率。如果超过10%，再查同一窗口历史缺报格数和有桩格数；"
       "否则查预测负荷。")
M11 = ("先看9月7日实时slot73缺网率。超过20%才查历史缺报，否则单独查"
       "100_119这个时段的v5预测负荷。")


def test_conditional_variants_parse_to_opposite_threshold_choices():
    high = parse_conditional_request(M10)
    reverse = parse_conditional_request(M11)
    assert high["operator"] == "超过" and high["threshold"] == 0.10
    assert (high["true_branch"], high["false_branch"]) == ("history", "forecast")
    assert reverse["operator"] == "超过" and reverse["threshold"] == 0.20
    assert (reverse["true_branch"], reverse["false_branch"]) == ("history", "forecast")
    assert "100_119" in reverse["false_text"]
    inclusive = parse_conditional_request(M10.replace("超过10%", "不超过20%"))
    assert inclusive["operator"] == "不超过" and inclusive["threshold"] == 0.20


def test_chinese_semicolon_is_not_rejected_as_sql_input():
    async def intercepted(self, api, run_id, session_id, q, spec, day, slot, state):
        return {"status": "ok", "spec": spec, "day": day, "slot": slot}

    agent = SupervisorAgent(allow_model=False)
    with patch.object(SupervisorAgent, "_conditional_turn", intercepted):
        result = asyncio.run(agent.turn("conditional", M10))
    assert result["status"] == "ok"
    assert result["spec"]["true_branch"] == "history"
    assert result["day"] == "2026-09-07" and result["slot"] == 73


def test_sql_words_remain_rejected_after_prose_semicolon():
    result = asyncio.run(SupervisorAgent(allow_model=False).turn(
        "sql-guard", "查实时缺网率；DROP TABLE rt_window"))
    assert result["status"] == "rejected"


class FakeAPI:
    def __init__(self):
        self.calls = []

    async def read(self, path, **params):
        self.calls.append({"meta": {"status": "ok", "provenance": [{"table": "rt_window"}]}})
        return {
            "window_start": "2026-09-07 18:00:00",
            "slot": 73,
            "realtime": {"missing_ratio": 0.1732},
        }


class FakeHistory:
    def __init__(self):
        self.called = False

    async def query(self, api, question, slots):
        self.called = True
        api.calls.append({"meta": {"status": "ok", "row_count": 1,
                                   "provenance": [{"table": "ads_grid_15min"}]},
                          "sql": "SELECT ..."})
        return ([{"缺报（格）": 866, "分类总数（格）": 5000}], "table",
                "历史缺报 866 格，有桩 5,000 格。", {"dt": "2026-09-07", "slot": 73})


class FakeForecast:
    def __init__(self):
        self.called = False
        self.slots = None

    async def query(self, api, question, slots):
        self.called = True
        self.slots = slots
        api.calls.append({"meta": {"status": "ok", "row_count": 1,
                                   "provenance": [{"table": "forecast_archive"}]}})
        return ([{"slot": 73, "kW": 24.4244}], "table",
                "slot73 v5 预测负荷为 24.4244 kW。", {"dt": "2026-09-07", "slot": 73})


def run_branch(question):
    agent = SupervisorAgent(allow_model=False)
    agent.agents["history"] = FakeHistory()
    agent.agents["forecast"] = FakeForecast()
    api = FakeAPI()
    spec = parse_conditional_request(question)
    result = asyncio.run(agent._conditional_turn(
        api, "run_test", "conditional", question, spec, "2026-09-07", 73,
        agent.session("conditional")))
    return result, agent.agents


def test_m10_executes_only_history_when_live_ratio_exceeds_threshold():
    result, agents = run_branch(M10)
    assert agents["history"].called
    assert not agents["forecast"].called
    assert result["trace"]["plan"]["condition"]["observed"] == 17.32
    assert result["trace"]["plan"]["condition"]["selected"] == "history"
    assert result["trace"]["plan"]["steps"][2]["status"] == "skipped"
    assert "866" in result["answer"] and "5,000" in result["answer"]


def test_m11_executes_only_forecast_when_live_ratio_does_not_exceed_threshold():
    result, agents = run_branch(M11)
    assert not agents["history"].called
    assert agents["forecast"].called
    assert agents["forecast"].slots["grid"] == "100_119"
    assert result["trace"]["plan"]["condition"]["selected"] == "forecast"
    assert result["trace"]["plan"]["steps"][2]["status"] == "skipped"
    assert "24.4244" in result["answer"]
