"""Real consumer progress and bounded five-second pacing for isolated replay."""
import os
from pathlib import Path
import ssl
import time

import pymysql

ROOT = Path(__file__).resolve().parents[1]


class DemoPacer:
    def __init__(self, seconds, interval):
        if os.environ.get("CPW_REALTIME_DB") != "cpw_demo":
            raise RuntimeError("Pacing requires the isolated demo database")
        if seconds and interval != 900:
            raise ValueError("Fast replay uses one equivalent sample per source window")
        tls = ssl.create_default_context(cafile=os.environ.get("CPW_MYSQL_CA") or str(ROOT / "implementation/history-api/.runtime/mysql-ca.pem"))
        tls.check_hostname = False
        self.db = pymysql.connect(host="127.0.0.1", port=13306, database="cpw_demo", user="cpw_demo_user",
            password=Path(os.environ.get("CPW_REALTIME_PASSWORD_FILE") or ROOT / "implementation/data-platform/secrets/demo.txt").read_text(encoding="utf-8").strip(),
            ssl=tls, autocommit=True, connect_timeout=5, read_timeout=5, write_timeout=5)
        self.seconds, self.interval = seconds, interval

    def begin(self, logical, slot, expected):
        self.started = time.monotonic()
        with self.db.cursor() as cur:
            cur.execute("""UPDATE demo_ingest SET logical_window=%s,source_slot=%s,
                expected_records=%s,received_records=0,started_at=CURRENT_TIMESTAMP(3),
                last_consumed_at=NULL,completed_at=NULL,phase='sending',
                sample_interval=%s,target_seconds=%s WHERE id=1""",
                (logical,slot,expected,self.interval,self.seconds))
            if cur.rowcount != 1:
                raise RuntimeError("Missing isolated ingest metadata")

    def finish(self, logical):
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            with self.db.cursor() as cur:
                cur.execute("SELECT logical_window FROM demo_state WHERE id=1")
                completed = cur.fetchone()[0]
            if completed == logical:
                elapsed = time.monotonic() - self.started
                with self.db.cursor() as cur:
                    cur.execute("SELECT source_slot,sample_interval,expected_records,received_records,phase FROM demo_ingest WHERE logical_window=%s AND id=1", (logical,))
                    slot,interval,expected,received,phase=cur.fetchone()
                if phase!="complete" or received!=expected or interval!=self.interval:
                    raise RuntimeError("Completed window failed ingestion verification")
                print(f"DEMO-COUNTS logical={logical} slot={slot} ticks={900//interval} expected={expected} received={received}",flush=True)
                print(f"DEMO-COMMITTED logical={logical} processing_seconds={elapsed:.3f} target_seconds={self.seconds}", flush=True)
                if self.seconds:
                    time.sleep(max(0, self.started + self.seconds - time.monotonic()))
                return
            if completed is not None and completed > logical:
                raise RuntimeError("Unexpected completed window, refusing to skip")
            time.sleep(0.05)
        raise RuntimeError("No real Flink commit within 120 seconds, replay stopped")
