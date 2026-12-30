"""Stage 3 real-data acceptance. No fixtures and no database mocks."""
import asyncio
import httpx


QUESTIONS = [
    "找出9月7日日充电量最高的街道，再分析它的全天充电负荷变化，并定位到峰值时段",
    "查询9月7日桩数最多的两个区，比较它们18点的充电负荷",
    "查询最新回放窗口的实时充电负荷，并与同窗口离线统计对账",
    "查询网格100_119第72时段的预测负荷与实际负荷，计算差值",
    "比较9月6日和9月7日杨浦区的充电量",
]


async def main():
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8319/api/v1/", trust_env=False, timeout=20) as client:
        sid = (await client.post("chat/sessions", json={"context": {"dt": "2026-09-07"}})).raise_for_status().json()["session_id"]
        for q in QUESTIONS:
            r = (await client.post(f"chat/sessions/{sid}/ask", json={"question": q})).raise_for_status().json()
            assert r["status"] == "ok", (q, r.get("conclusion"))
            assert len(r["trace"]["plan"]["steps"]) <= 6
            assert r["trace"]["events"]
            assert r["trace"]["events"][-1]["type"] == "plan.step.completed"
            assert r["meta"].get("placeholder") is False or r["source"] == "forecast_archive"
            print("ok", q, r["conclusion"], len(r["trace"]["plan"]["steps"]), "steps")
        events = (await client.get("chat/runs/" + r["run_id"] + "/events")).text
        assert events.count('"type": "plan.step.completed", "data"') == len(r["trace"]["plan"]["steps"])
        print("阶段 3 真实规划、执行、合并和 SSE 验收通过。")


if __name__ == "__main__":
    asyncio.run(main())
