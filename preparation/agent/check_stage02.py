"""Local MySQL acceptance. Run as a script, with the DeepSeek branch disabled."""
import asyncio
import math
import time

import pymysql
from datetime import date

from check_stage01 import baseline, verify
from cpw_agent import SupervisorAgent
from resolver import QueryError
from sql_engine import CAPACITY, CONCURRENCY, TIMEOUT, execute_sync, reader
from sql_guard import validate_sql
from sql_schema import ALLOWED
from test_resolver import required_questions


def permissions():
    with reader() as cur:
        cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
        assert cur.fetchone()["Value"]
        cur.execute("SHOW GRANTS")
        grants = [next(iter(r.values())) for r in cur.fetchall()]
        assert len(grants) == len(ALLOWED) + 1
        assert all(g.startswith(("GRANT USAGE ON", "GRANT SELECT (")) and "WITH GRANT OPTION" not in g
                   for g in grants)
        cur.execute("SELECT @@session.max_execution_time AS ms, @@session.transaction_read_only AS ro")
        settings = cur.fetchone()
        assert settings["ro"] == 1 and 0 < settings["ms"] <= 10000
        # MySQL only exposes columns authorized to this reader.
        cur.execute("SELECT TABLE_NAME AS tbl, COLUMN_NAME AS col FROM information_schema.columns "
                    "WHERE TABLE_SCHEMA='cpw_app'")
        visible = {(r["tbl"], r["col"]) for r in cur.fetchall()}
        assert visible == {(t, c) for t, cols in ALLOWED.items() for c in cols}
        print("TLS、只读事务、列级授权已核对", len(ALLOWED), "表", len(visible), "列", settings)


def server_timeout():
    # Shorten this session's deadline only. No sleeps or artificial data.
    query = validate_sql("SELECT SUM(charge_load) AS day_sum FROM ads_grid_15min WHERE dt=:dt",
                         {"dt": "20260907"})
    with reader() as cur:
        cur.execute("SET SESSION max_execution_time=1")
        try:
            cur.execute(query.driver_sql, query.params)
        except pymysql.MySQLError as exc:
            if exc.args[0] != 3024:
                raise
            print("MySQL 使用测试连接的 1 ms 限时中止日分区统计，错误码 3024。")
        else:
            print("本次统计在超时前完成，未观察到服务端超时。")


def runtime_limits():
    query = "SELECT grid_id FROM ads_grid_heatmap WHERE dt=:dt ORDER BY grid_id"
    args = (query, {"dt": "20260907"}, ("ads_grid_heatmap",))
    result = execute_sync(*args, time.monotonic() + 8)
    assert result.rewritten_limit and len(result.rows) == 500
    try:
        execute_sync(*args, time.monotonic() - 1)
    except QueryError as e:
        assert str(e) == TIMEOUT
    else:
        raise AssertionError("过期请求应停止执行")
    acquired = 0
    try:
        for _ in range(CONCURRENCY):
            assert CAPACITY.acquire(blocking=False)
            acquired += 1
        try:
            execute_sync(*args, time.monotonic() + 8)
        except QueryError as e:
            assert "繁忙" in str(e)
        else:
            raise AssertionError("超过并发上限")
    finally:
        for _ in range(acquired):
            CAPACITY.release()
    print("真实 500 行上限、过期请求、并发保护已核对")


async def replay():
    agent = SupervisorAgent(allow_model=False)
    questions = required_questions()
    # Only replay internal answers generated in this process for these fixed
    # course questions. No client SQL, file-based SQL or remote responses.
    with reader() as cur:
        for i, q in enumerate(questions):
            answer = await agent.turn("replay", q)
            assert answer["status"] == "ok", answer["conclusion"]
            sql = answer["sql"]
            assert sql.startswith("SELECT ") and " LIMIT " in sql and ":dt" not in sql and "%(" not in sql
            cur.execute(sql)
            raw = cur.fetchall()
            rows = answer["rows"]
            assert len(raw) == len(rows)
            if i == 0:
                assert raw[0]["pile_cnt"] == rows[0]["桩数"]
            elif i == 1:
                assert raw[0]["piled_grid_cnt"] == rows[0]["有桩网格"]
            elif i in (2, 8):
                assert [(p["xzq_name"], p["pile_cnt"]) for p in raw] == [(p["xzq_name"], p["桩数"]) for p in rows]
            elif i == 3:
                assert [(p["jd_name"], p["energy_kwh"]) for p in raw] == [(p["jd_name"], p["kWh"]) for p in rows]
            elif i == 4:
                assert math.isclose(raw[0]["load_ratio"] * 100, rows[0]["负载率百分比"])
            elif i == 5:
                assert raw[0]["matched"] == rows[0]["网格数"] and raw[0]["valid_count"] >= raw[0]["matched"]
            elif i == 6:
                assert raw[0]["charge_load_kw"] == rows[0]["kW"]
            elif i == 7:
                assert [(date.fromisoformat(p["dt"]).isoformat(), p["energy_kwh"]) for p in raw] == [
                    (p["dt"], p["kWh"]) for p in rows]
            print(f"复跑 {i+1}/9", sql)

    for scope in ["全市", "杨浦区", "长海路街道", "网格100_119"]:
        summary = await agent.turn("summary", scope + "全天充电负荷的最大值、最小值和均值")
        series = await agent.turn("series", scope + "全天充电负荷曲线")
        assert summary["status"] == series["status"] == "ok", summary["conclusion"]
        assert "未使用模型，按规则生成" in summary["conclusion"]
        values = [p["kW"] for p in series["rows"] if p["kW"] is not None]
        row = summary["rows"][0]
        assert row["有效时段数"] == len(values)
        assert math.isclose(max(values), row["最大值(kW)"]) and math.isclose(min(values), row["最小值(kW)"])
        assert math.isclose(sum(values)/len(values), row["有效时段均值(kW)"])
    for question in ["全市桩数;", "DROP", "桩数'"]:
        denied = await agent.turn("bad_input", question)
        assert denied["status"] == "rejected" and not denied["sql"] and not denied["trace"]["requests"]
    missing = await agent.turn("absent", "网格999999_999999的充电负荷")
    assert missing["status"] == "empty" and missing["sql"] and not missing["rows"]
    zero = await agent.turn("zero", "负载率超过100000%的网格有几个")
    assert zero["status"] == "ok" and zero["rows"][0]["网格数"] == 0
    print("日内统计、规则降级、输入拒绝、空集与真实零计数已核对。")


async def main():
    trace = baseline()
    permissions()
    server_timeout()
    runtime_limits()
    await verify(trace)
    await replay()
    print("阶段 2 真实验收通过。")


if __name__ == "__main__":
    asyncio.run(main())
