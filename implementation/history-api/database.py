"""Local MySQL access. Reads use a consistent read-only snapshot. P3 PATCH uses a separate transaction."""
from contextlib import contextmanager
from pathlib import Path
from threading import BoundedSemaphore
import os
import ssl
import pymysql

ROOT = Path(__file__).resolve().parent
LIMIT = BoundedSemaphore(6)
tls = ssl.create_default_context(cafile=os.environ.get("CPW_MYSQL_CA") or str(ROOT / ".runtime" / "mysql-ca.pem"))
# The local Docker certificate has no 127.0.0.1 SAN. Trust only this Docker CA.
tls.check_hostname = False


@contextmanager
def _connection(*, write=False, realtime=False):
    with LIMIT:
        demo = realtime and os.environ.get("CPW_REALTIME_DB") == "cpw_demo"
        if realtime and os.environ.get("CPW_REALTIME_DB", "cpw_app") not in {"cpw_app", "cpw_demo"}:
            raise RuntimeError("Unsupported realtime database")
        prefix = "CPW_REALTIME_" if demo else "CPW_"
        secret = Path(os.environ.get(prefix + "PASSWORD_FILE", ROOT.parent / "data-platform/secrets/app.txt"))
        conn = pymysql.connect(
            host="127.0.0.1", port=13306, database="cpw_demo" if demo else "cpw_app",
            user=os.environ.get(prefix + "DB_USER", "cpw_app_user"),
            password=secret.read_text(encoding="utf-8-sig").strip(),
            ssl=tls, charset="utf8mb4", connect_timeout=3, read_timeout=8,
            write_timeout=3, autocommit=False, cursorclass=pymysql.cursors.DictCursor,
            init_command=None if write else "SET SESSION TRANSACTION READ ONLY",
        )
        try:
            with conn.cursor() as cur:
                cur.execute("SET SESSION max_execution_time=6000")
                if write:
                    cur.execute("SET SESSION innodb_lock_wait_timeout=4")
                    cur.execute("START TRANSACTION READ WRITE")
                    try:
                        yield cur
                        conn.commit()
                    except BaseException:
                        conn.rollback()
                        raise
                    return
                cur.execute("START TRANSACTION READ ONLY, WITH CONSISTENT SNAPSHOT")

                def query(sql, *args):
                    cur.execute(sql, args or None)
                    return list(cur.fetchall())

                yield query
        finally:
            conn.close()


def reader():
    return _connection()


def realtime_transaction():
    return _connection(write=True, realtime=True)


def realtime_reader():
    return _connection(realtime=True)
