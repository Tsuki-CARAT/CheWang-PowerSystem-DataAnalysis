"""Manual integration check through the local dashboard. Uses only rule-based queries."""
import httpx


def main():
    with httpx.Client(base_url="http://127.0.0.1:8197/api/v1/", trust_env=False, timeout=12) as web:
        assert web.get("health").raise_for_status().json()["source"] == "mysql"
        sid = web.post("chat/sessions", json={"context": {"dt": "2026-09-07"}}).raise_for_status().json()["session_id"]

        def ask(question, status="ok"):
            res = web.post(f"chat/sessions/{sid}/ask", json={"question": question}).raise_for_status().json()
            assert res["status"] == status, (question, res["conclusion"])
            if status == "ok":
                assert res["meta"]["placeholder"] is False and res["meta"]["provenance"]
                assert res["trace"]["requests"] and res["trace"]["row_count"] == len(res["rows"])
                assert res["source"] in ("mysql", "forecast_archive")
                if res["meta"]["source_mode"] == "historical_ads":
                    assert res["sql"].startswith("SELECT ") and res["trace"]["read_only"]
                else:
                    assert res["sql"] is None
            else:
                assert not res["rows"]
            print(status, question, res["conclusion"])
            return res

        for question, count in [
            ("充电桩数量最多的5个区", 5), ("日充电量最高的5个街道", 5), ("杨浦区全天充电负荷曲线", 96),
            ("负载率超过1%的网格有几个", 1), ("哪一天的电量最高", 7), ("17:45负荷最高的网格", 1),
        ]:
            assert len(ask(question)["rows"]) == count
        assert ask("有桩的网格有多少个")["trace"]["metric"] == "grid_with_pile_count"
        assert ask("18 点的全市充电负荷是多少")["scope"]["slot"] == 72
        assert ask("长海路街道全天负荷曲线")["link"]["focus"] == "杨浦区"
        assert ask("桃浦镇的桩数")["scope"]["street_id"] == "06004"
        assert ask("浦东新区和杨浦区的桩数对比")["trace"]["intent"] == "compare"
        kpi = web.get("kpi", params={"dt": "2026-09-07"}).raise_for_status().json()["data"]
        assert ask("全市充电电量是多少")["rows"][0]["kWh"] == kpi["energy_kwh"]
        assert ask("全市充电桩数量")["rows"][0]["桩数"] == kpi["pile_count"]
        assert ask("杨浦区9月6日18点充电负荷")["scope"]["slot"] == 72
        follow = ask("浦东新区呢")["scope"]
        assert (follow["district"], follow["dt"], follow["slot"]) == ("浦东新区", "2026-09-06", 72)
        assert ask("实时负荷")["meta"]["source_mode"] == "ods_replay"
        assert ask("预测误差")["meta"]["model_version"] == "cpw-swin-v5"
        pred = ask("网格 100_119 slot 72 四步预测")
        assert pred["source"] == "forecast_archive" and len(pred["rows"]) == 4
        ask("负载率不超过1%的网格有几个")
        ask("2026-10-01 全市充电量", "empty")
        for name in ("Hive", "HBase"):
            refused = ask(name + " 桩数", "unavailable")
            assert refused["source"] is None
            assert "unavailable" in web.get("chat/runs/" + refused["run_id"] + "/events").text
        assert web.get("chat/runs/unknown/events").status_code == 404


if __name__ == "__main__":
    main()
