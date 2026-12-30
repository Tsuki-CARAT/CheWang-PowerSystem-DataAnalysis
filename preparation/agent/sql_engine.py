"""P2 MySQL execution boundary. Only the checked AST reaches the driver."""
import asyncio
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
import ssl
import time
from threading import BoundedSemaphore
from uuid import uuid4

import pymysql

if __package__:
    from .sql_guard import MAX_ROWS, validate_sql
    from .sql_schema import CA, SECRET, USER
    from .resolver import QueryError
else:
    from sql_guard import MAX_ROWS, validate_sql
    from sql_schema import CA, SECRET, USER
    from resolver import QueryError

CONCURRENCY = 2
CAPACITY = BoundedSemaphore(CONCURRENCY)
SQL_SECONDS = 8
TIMEOUT = "查询超时，请缩小范围。"


@dataclass(frozen=True)
class Execution:
    rows: list
    sql: str
    template: str
    tables: tuple
    elapsed_ms: int
    rewritten_limit: bool


@contextmanager
def reader():
    # Same CA as the local 8320 gateway. Docker's certificate lacks a loopback SAN.
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls.load_verify_locations(cafile=str(CA))
    tls.check_hostname = False
    conn = pymysql.connect(host="127.0.0.1", port=13306, database="cpw_app", user=USER,
                           password=SECRET.read_text(encoding="utf-8-sig").strip(), ssl=tls,
                           charset="utf8mb4", connect_timeout=2, read_timeout=SQL_SECONDS,
                           write_timeout=2, autocommit=False, local_infile=False,
                           init_command="SET SESSION TRANSACTION READ ONLY",
                           cursorclass=pymysql.cursors.DictCursor)
    try:
        with conn.cursor() as cur:
            cur.execute("SET SESSION lock_wait_timeout=2")
            cur.execute("SET SESSION max_execution_time=%s", (SQL_SECONDS * 1000,))
            cur.execute("START TRANSACTION READ ONLY, WITH CONSISTENT SNAPSHOT")
            cur.execute("SELECT CURRENT_USER() AS account, @@session.transaction_read_only AS ro")
            session = cur.fetchone()
            if session["ro"] != 1 or session["account"] != USER + "@%":
                raise QueryError("问数数据库身份或只读状态不符合要求。")
            cur.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
            if not cur.fetchone()["Value"]:
                raise QueryError("数据库未启用 TLS，已停止查询。")
            yield cur
    finally:
        conn.close()


def execute_sync(sql, params, tables, deadline):
    start = time.monotonic()
    checked = validate_sql(sql, params, allowed_tables=tables)
    # Keep the permit on the actual DB thread, including after async cancellation.
    if not CAPACITY.acquire(blocking=False):
        raise QueryError("问数服务繁忙，请稍后重试。")
    try:
        with reader() as cur:
            remaining = min(SQL_SECONDS * 1000, int((deadline - time.monotonic()) * 1000) - 100)
            if remaining <= 0:
                raise QueryError(TIMEOUT)
            cur.execute("SET SESSION max_execution_time=%s", (remaining,))
            if time.monotonic() >= deadline:
                raise QueryError(TIMEOUT)
            cur.execute(checked.driver_sql, checked.params)
            # The driver stores the exact escaped statement after binding.
            executed = cur._executed
            if not isinstance(executed, str) or not executed:
                raise QueryError("无法核实实际执行的 SQL，已停止返回数据。")
            rows = cur.fetchmany(MAX_ROWS + 1)
            if len(rows) > MAX_ROWS:
                raise QueryError("查询结果超过 500 行，请缩小范围。")
            data = [{k: float(v) if isinstance(v, Decimal) else v for k, v in row.items()} for row in rows]
        return Execution(data, executed, checked.sql, checked.tables,
                         round((time.monotonic() - start) * 1000), checked.rewritten_limit)
    except pymysql.MySQLError as exc:
        if exc.args and exc.args[0] in (1205, 1317, 2013, 3024):
            raise QueryError(TIMEOUT) from None
        raise QueryError("只读查询失败，请检查本机 MySQL、问数授权和表结构。") from None
    except (OSError, UnicodeError):
        raise QueryError("问数只读连接未就绪，请检查本机凭据及数据库证书。") from None
    finally:
        CAPACITY.release()


async def select(api, table, sql, params, partitions):
    deadline = min(api.deadline, time.monotonic() + SQL_SECONDS)
    result = await asyncio.to_thread(execute_sync, sql, params, (table,), deadline)
    provenance = [{"table": "cpw_app." + table, "partition": dt} for dt in partitions]
    meta = dict(source="mysql", source_mode="historical_ads", status="ok" if result.rows else "empty",
                trace_id=uuid4().hex, placeholder=False, read_only=True, row_count=len(result.rows),
                provenance=provenance, query_ms=result.elapsed_ms)
    api.sql = result.sql
    api.template = result.template
    api.calls.append({"request": "SELECT · cpw_app." + table, "meta": meta})
    return result.rows
