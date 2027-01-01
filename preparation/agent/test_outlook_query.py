"""Offline integration checks. No model, network service or database is needed."""
import asyncio
import copy
import json
from pathlib import Path

import httpx
import pytest

from cpw_agent import SupervisorAgent
from outlook_query import resolve_outlook

ROOT = Path(__file__).resolve().parents[2]
AUDIT = ROOT / "delivery" / "requirements-audit"
GRID = "2026-09-07 正式模型v5 网格100_119 slot72未来四个时段"
CITY = "2026-09-07 v5 全市 slot72 未来四个时段预警"
LIVE = "全市最新实时告警前5条"


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def turn(agent, question, sid="demo"):
    return asyncio.run(agent.turn(sid, question))


@pytest.fixture
def agent(monkeypatch):
    service = SupervisorAgent(allow_model=False)
    service.requests = []
    service.examples = read(ROOT / "implementation/history-api/evidence/outlook-examples-17.8.json")
    service.mutate = None
    service.error = None

    async def fake_get(client, path, *, params):
        req = client.build_request("GET", path, params=params)
        assert str(req.url).startswith("http://127.0.0.1:8320/api/v1/")
        service.requests.append((path, params))
        if service.error:
            return httpx.Response(service.error, request=req, json={"detail": "test only"})
        if path == "realtime/current":
            payload = read(AUDIT / "get-realtime_official.json")
        elif path == "forecast/alerts":
            name = "alerts_95_trial" if params.get("mode") == "trial" else "alerts_80"
            payload = read(AUDIT / f"get-{name}.json")
        elif path == "forecast/metrics":
            payload = read(AUDIT / "get-forecast_metrics.json")
        else:
            assert path.startswith("forecast/grids/") and path.endswith("/outlook")
            key = f"v5-{path.split('/')[2]}-{params['slot']}"
            payload = copy.deepcopy(service.examples[key])
        if service.mutate:
            service.mutate(payload, params)
        return httpx.Response(200, request=req, json=payload)

    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    return service


@pytest.mark.parametrize("suffix", ["预测充电车辆数", "预测负荷的预警等级和原因", "充电车数和预警原因"])
def test_grounded_four_step(agent, suffix):
    result = turn(agent, GRID + suffix)
    assert result["status"] == "ok", result
    assert result["scope"]["slot"] == 72 and result["link"]["slot"] == 73
    assert [r["slot"] for r in result["rows"]] == [73, 74, 75, 76]
    assert result["rows"][0]["预测充电车辆数(辆)"] == pytest.approx(1.7722778)
    assert "正常" in result["answer"] and "24.42" in result["answer"]
    assert result["trace"]["requests"][0]["meta"]["source"] == "forecast_archive"
    assert result["trace"]["release_id"] == result["meta"]["release_id"]
    assert agent.requests == [("forecast/grids/100_119/outlook", {"dt": "2026-09-07", "slot": 72})]


def test_existing_load_followup_and_location(agent):
    first = turn(agent, GRID + "预测负荷")
    assert first["status"] == "ok" and first["rows"][0]["kW"] == pytest.approx(24.424406)
    r = turn(agent, "网格103_132同一时段为什么预警？")
    assert r["status"] == "ok" and "90.75 > 81.9 kW" in r["answer"]
    assert r["rows"][0]["预警"] == "过载"
    jump = turn(agent, "定位到地图")
    assert jump["link"] == {"grid": "103_132", "dt": "2026-09-07", "slot": 73, "metric": "charge_load"}
    assert jump["trace"]["referenced_run_id"] == r["run_id"]
    assert turn(agent, "定位到地图", "new")["status"] == "clarify"
    assert len(agent.requests) == 2


def test_thirteen_turn_history_location(agent, monkeypatch):
    cases = read(AUDIT / "agent-requirement-cases-v3.json")["results"]
    history = [x for x in cases if x["case"].startswith("continuous-")]
    assert len(history) == 13

    async def archived_history(api, q, s):
        r = history[len(agent.session("demo")["turns"])]["response"]
        assert s["dt"] == r["scope"]["dt"]
        return r["rows"], r["chart_type"], r["answer"], r["link"]

    monkeypatch.setattr(agent.agents["history"], "query", archived_history)
    for item in history[:12]:
        r = turn(agent, item["question"])
        assert r["status"] == "ok", r
    jump = turn(agent, history[-1]["question"])
    assert jump["status"] == "ok" and jump["link"] == history[11]["response"]["link"]
    assert jump["link"]["focus"] == "长宁区" and jump["link"]["slot"] == 0
    assert turn(agent, "定位到地图", "other")["link"] is None
    assert not agent.requests


def test_city_trial_and_no_persistence(agent):
    r = turn(agent, CITY + "，将排队阈值调整到95%试算")
    assert r["status"] == "ok", r
    assert "934" in r["answer"] and "571" in r["answer"] and "未保存" in r["answer"]
    assert [x["预警条数"] for x in r["rows"]] == [159, 147, 149, 116]
    assert len(r["trace"]["requests"]) == 2
    assert agent.requests[1][1]["queue"] == .95 and agent.requests[1][1]["mode"] == "trial"
    assert "934" in turn(agent, CITY)["answer"] and "mode" not in agent.requests[-1][1]


def test_single_grid_trial(agent):
    # Derive the trial fixture from the archived row and a different threshold.
    def trial(payload, params):
        if params.get("mode") == "trial":
            d = payload["data"]
            cut = d["pile_cnt"] * params["queue"]
            d["thresholds"].update(queue=params["queue"], mode="trial", trial=True, queue_vehicles=cut)
            for p in d["points"]:
                p["queue"] = p["pred_veh"] > cut
                if not p["overload"] and not p["queue"]:
                    p.update(level="normal", risk_level="normal")
    agent.mutate = trial
    first = turn(agent, "2026-09-07 v5 网格100_132 slot72 下一时段会排队吗")
    assert first["rows"][0]["预警"] == "排队" and len(first["rows"]) == 1
    r = turn(agent, "如果将排队阈值调整到95%，预警结果会发生什么变化？")
    assert len(r["rows"]) == 1 and "正式 排队 → 试算 正常" in r["answer"]
    assert "12.35" in r["answer"] and r["trace"]["trial_queue"] == .95


def test_partial_day_and_outside(agent):
    r = turn(agent, GRID.replace("72", "95") + "预警")
    assert [p["slot"] for p in r["rows"]] == [96]
    assert "超出回放日" in r["answer"]
    # Synthetic outside-day response follows the documented slot96 contract.
    x = copy.deepcopy(agent.examples["v5-100_119-95"])
    x["meta"]["status"] = "missing"
    x["data"].update(slot=96, input_time_idx=671)
    x["data"]["points"][0] = dict(x["data"]["points"][1], horizon=1, minutes=15)
    agent.examples["v5-100_119-96"] = x
    r = turn(agent, GRID.replace("72", "96") + "预警")
    assert r["status"] == "empty" and "超出" in r["answer"] and not r["rows"]


@pytest.mark.parametrize("status,expected", [(404, "empty"), (409, "unavailable"), (503, "unavailable")])
def test_gateway_failures(agent, status, expected):
    agent.error = status
    r = turn(agent, GRID + "过载风险")
    assert r["status"] == expected and not r["rows"] and not r["link"]


@pytest.mark.parametrize("field,val", [("placeholder", True), ("source_mode", "experimental_replay"),
                                       ("model_version", "full82"), ("provenance", [])])
def test_refuse_wrong_source(agent, field, val):
    agent.mutate = lambda payload, _: payload["meta"].update({field: val})
    assert turn(agent, GRID + "预警原因")["status"] == "unavailable"


def test_same_release_required(agent):
    def change(payload, params):
        if params.get("mode") == "trial":
            payload["meta"]["release_id"] = "different"
    agent.mutate = change
    r = turn(agent, CITY + "，排队阈值95%试算")
    assert r["status"] == "unavailable" and not r["rows"] and not r["link"]


def test_missing_is_not_normal(agent):
    def partial(payload, _):
        payload["meta"]["status"] = "partial"
        payload["data"]["points"][0].update(status="partial", level="missing", pred_kw=None,
            overload=None, missing_reason="input_load_missing", risk_level=None)
    agent.mutate = partial
    r = turn(agent, GRID + "预警")
    assert "缺失" in r["rows"][0]["预警"] and "负荷输入缺测" in r["answer"]


def test_both_and_equal_threshold(agent):
    def boundary(payload, _):
        d = payload["data"]
        cut = d["thresholds"]
        d["points"][0].update(pred_kw=cut["overload_kw"], pred_veh=cut["queue_vehicles"],
                              level="normal", queue=False, overload=False)
        d["points"][1].update(pred_kw=cut["overload_kw"]+1, pred_veh=cut["queue_vehicles"]+1,
                              level="overload", queue=True, overload=True, risk_level="critical")
    agent.mutate = boundary
    r = turn(agent, GRID + "预警")
    assert [x["预警"] for x in r["rows"][:2]] == ["正常", "过载并排队"]


def test_zero_origin_and_missing_scope(agent):
    assert resolve_outlook(GRID.replace("72", "0")+"预警", {})["slot"] == 0
    for question, field in [("网格100_119未来四个时段预测充电车数", "date"),
                            ("9月7日 正式模型v5 网格100_119未来充电车数", "slot"),
                            ("9月7日 网格100_119 slot72之后是否过载", "model")]:
        r = turn(agent, question)
        assert r["status"] == "clarify" and r["clarification"]["missing"] == [field]
    assert not agent.requests
    r = turn(agent, question+"，补充条件：补充字段：model，正式模型v5")
    assert r["status"] == "ok"


@pytest.mark.parametrize("q", [CITY+"排队阈值101%", CITY+"排队阈值0%", CITY+"过载阈值95%",
                               CITY+"保存排队阈值95%", GRID.replace("v5", "full82")+"车辆数",
                               GRID.replace("09-07", "09-06")+"排队预警"])
def test_unsupported_requests_never_read(agent, q):
    assert turn(agent, q)["status"] in {"clarify", "unsupported", "empty"}
    assert not agent.requests


@pytest.mark.parametrize("grid_ids,expected,city", [(None,4,1), ([None,None],0,2),
                                                    (["a","a","b",None],2,1), ([],0,0)])
def test_live_distinct_grids(agent, grid_ids, expected, city):
    def subset(payload, _):
        if grid_ids is not None:
            d = payload["data"]
            d["alerts"] = [dict(a, grid_id=g) for a, g in zip(d["alerts"], grid_ids)]
            d["realtime"]["alert_count"] = len(grid_ids)
    agent.mutate = subset
    r = turn(agent, LIVE)
    assert r["status"] == "ok" and "断流" in r["answer"]
    if grid_ids is None:
        assert "911" in r["answer"] and len(r["rows"]) == 5
    if grid_ids == []:
        assert not r["rows"] and not r["insights"]
    else:
        assert f"{expected} 个不同网格" in r["insights"][0]
        assert f"全市级告警 {city} 条" in r["insights"][0]


def test_asgi_chat_api_and_session_isolation(agent, monkeypatch):
    import cpw_agent_api
    monkeypatch.setattr(cpw_agent_api, "supervisor", agent)

    async def run():
        transport = httpx.ASGITransport(app=cpw_agent_api.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test.local") as chat:
            async def session():
                res = await chat.post("/api/v1/chat/sessions", json={"context": {"slot": 5, "grid": "0_0"}})
                assert res.status_code == 201
                return res.json()["session_id"]

            async def ask(sid, question):
                res = await chat.post(f"/api/v1/chat/sessions/{sid}/ask",
                                      json={"question": question, "context": {}, "stream": False})
                assert res.status_code == 200
                return res.json()

            a, b = await session(), await session()
            r = await ask(a, GRID + "预测充电车辆数")
            assert r["schema_version"] == "chat.v1" and r["status"] == "ok"
            assert r["scope"]["slot"] == 72 and r["link"]["grid"] == "100_119"
            location = await ask(a, "定位到地图")
            assert location["link"] == r["link"] and location["trace"]["requests"] == []
            assert location["meta"]["source_mode"] == "session_link"
            assert (await ask(b, "定位到地图"))["status"] == "clarify"
            assert (await ask(b, "网格103_132同一时段为什么预警？"))["status"] == "clarify"
            assert len(agent.requests) == 1

    asyncio.run(run())


def test_multiturn_switch_between_live_and_forecast(agent):
    assert turn(agent, CITY)["status"] == "ok"
    r = turn(agent, "那改成95%呢？")
    assert r["status"] == "ok" and "571" in r["answer"]
    assert turn(agent, LIVE)["source"] == "mysql"
    assert agent.requests[-1][0] == "realtime/current"
    assert turn(agent, "9月7日 v5 全市预测评估指标")["status"] == "ok"
    assert agent.requests[-1][0] == "forecast/metrics"


@pytest.mark.parametrize("field,val", [("grid_id", "0_0"), ("slot", 69), ("date", "2026-09-06")])
def test_wrong_trajectory_rejected(agent, field, val):
    agent.mutate = lambda payload, _: payload["data"].update({field: val})
    r = turn(agent, GRID + "预测车数")
    assert r["status"] == "unavailable" and not r["rows"]
    assert turn(agent, "定位到地图")["status"] == "clarify"
