"""Bounded HiveServer2 reads over the teaching ADS snapshot, without Docker exec."""
from __future__ import annotations

import asyncio
import re
import time
from contextlib import contextmanager
from threading import BoundedSemaphore

from pyhive import hive
from pyhive.sasl_compat import PureSASLClient
from thrift.transport.TSocket import TSocket
from thrift_sasl import TSaslClientTransport
from sqlglot import exp

try:
    from .sql_schema import ALLOWED
    from .resolver import QueryError
except ImportError:
    from sql_schema import ALLOWED
    from resolver import QueryError

DATABASE = "cpw_agent_ads"
TABLES = frozenset(("ads_kpi", "ads_district_supply", "ads_street_daily",
                    "ads_region_series", "ads_street_series", "ads_grid_heatmap"))
CAPACITY = BoundedSemaphore(1)
CONFIG = {"hive.fetch.task.conversion": "more", "hive.fetch.task.conversion.threshold": "1073741824",
          "hive.server2.thrift.resultset.default.fetch.size": "500", "hive.query.timeout.seconds": "7"}


@contextmanager
def connection():
    # This loopback teaching HS2 uses authentication NONE. No API/DB secret is read.
    sock = TSocket("127.0.0.1", 11000)
    sock.setTimeout(7000)
    transport = TSaslClientTransport(
        lambda: PureSASLClient("127.0.0.1", username="cpw_agent_reader", password="x"), "PLAIN", sock)
    conn = None
    try:
        conn = hive.Connection(thrift_transport=transport, username="cpw_agent_reader", configuration=CONFIG)
        yield conn
    finally:
        if conn:
            conn.close()
        else:
            transport.close()


def compile_select(table, fields, filters, limit=500):
    """Generate one fixed-shape AST. Values become escaped literals, never SQL fragments."""
    if table not in TABLES or not fields or len(set(fields)) != len(fields):
        raise ValueError("Hive 表或投影未登记")
    allowed = ALLOWED[table]
    if not set(fields) <= allowed or not isinstance(limit, int) or not 1 <= limit <= 500:
        raise ValueError("Hive 字段或行数越界")
    if not filters or "dt" not in filters or not re.fullmatch(r"2026090[1-7]", str(filters["dt"])):
        raise ValueError("Hive 查询必须限定课程单日分区")
    predicates = []
    for key, value in filters.items():
        if key not in allowed or key not in {"dt", "scope", "region_key", "xzq_name", "jd_name", "grid_id", "slot"}:
            raise ValueError("Hive 过滤字段未登记")
        if key == "slot":
            if type(value) is not int or not 1 <= value <= 96:
                raise ValueError("Hive 时段越界")
            literal = exp.Literal.number(value)
        else:
            if not isinstance(value, str) or len(value) > 50 or any(c in value for c in "\x00\r\n"):
                raise ValueError("Hive 过滤值无效")
            literal = exp.Literal.string(value)
        predicates.append(exp.EQ(this=exp.column(key), expression=literal))
    return (exp.select(*[exp.column(f) for f in fields]).from_(f"{DATABASE}.{table}")
            .where(*predicates).limit(limit).sql(dialect="hive"))


def select_sync(table, fields, filters, limit=500):
    sql = compile_select(table, fields, filters, limit)
    if not CAPACITY.acquire(blocking=False):
        raise QueryError("Hive 查询繁忙，请稍后重试。")
    start = time.perf_counter()
    try:
        with connection() as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
                raw = cur.fetchmany(limit + 1)
                if len(raw) > limit:
                    raise QueryError("Hive 查询超过返回上限。")
        return {"rows": [dict(zip(fields, row)) for row in raw], "sql": sql,
                "table": f"{DATABASE}.{table}", "query_ms": round((time.perf_counter()-start)*1000),
                "partition": filters["dt"]}
    except QueryError:
        raise
    except Exception:
        # Hive exceptions may contain server details. Do not return them to the client.
        raise QueryError("HiveServer2 查询不可用或超时，请检查业务快照及服务。") from None
    finally:
        CAPACITY.release()


async def select(table, fields, filters, limit=500):
    return await asyncio.to_thread(select_sync, table, fields, filters, limit)


def readiness():
    """Inspect real metadata and one ORC row. Never trust an environment readiness flag."""
    try:
        with connection() as conn, conn.cursor() as cur:
            cur.execute(f"SHOW TABLES IN {DATABASE}")
            names = {row[0] for row in cur.fetchall()}
            if not TABLES <= names:
                return {"ready": False, "database": DATABASE, "tables": sorted(names)}
            cur.execute(f"SELECT dt FROM {DATABASE}.ads_kpi WHERE dt='20260907' LIMIT 1")
            ok = cur.fetchone() == ("20260907",)
        return {"ready": ok, "database": DATABASE, "tables": sorted(names),
                "transport": "hiveserver2-thrift", "storage": "hdfs-orc",
                "origin": "cpw_app TLS read-only ADS snapshot"}
    except Exception:
        return {"ready": False, "database": DATABASE, "tables": []}
