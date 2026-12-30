"""Publish an additive, immutable Hive ORC snapshot of the real read-only MySQL ADS.

No model files or MySQL rows are changed. --publish explicitly creates a new
cpw_agent_ads database. Existing different snapshots are refused.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import subprocess
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.orc as orc

from domain import ROOT, catalog
from sql_engine import reader
from sql_schema import ALLOWED
from hive_engine import DATABASE, TABLES, connection

OUT = ROOT / "work/stage5-hive-snapshot"


def command(*args):
    p = subprocess.run(list(args), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
    if p.returncode:
        raise RuntimeError(f"Snapshot command failed ({args[0]}), no existing data was replaced")
    return p.stdout


def export():
    ddl, records = catalog(), []
    OUT.mkdir(parents=True, exist_ok=True)
    with reader() as cur:
        for table in sorted(TABLES):
            fields = [f for f in ddl[table]["columns"] if f in ALLOWED[table] and f != "dt"]
            schema = pa.schema([(f, pa.string() if ddl[table]["columns"][f].startswith(("VARCHAR", "CHAR", "DATE"))
                                 else pa.int64() if "INT" in ddl[table]["columns"][f] else pa.float64()) for f in fields])
            for d in range(1, 8):
                day = f"2026090{d}"
                cur.execute(f"SELECT {','.join(fields)} FROM {table} WHERE dt=%s", (day,))
                data = [{k: float(v) if isinstance(v, Decimal) else v for k, v in row.items()} for row in cur.fetchall()]
                if not data:
                    raise RuntimeError(f"Source partition is empty: {table}/{day}")
                # Sorting makes the ORC digest reproducible across DB scan plans.
                data.sort(key=lambda r: tuple((r[f] is not None, r[f]) for f in fields))
                path = OUT / table / f"dt={day}" / "part-00000.orc"
                path.parent.mkdir(parents=True, exist_ok=True)
                orc.write_table(pa.Table.from_pylist(data, schema=schema), path, compression="zstd")
                records.append(dict(table=table, dt=day, rows=len(data), fields=fields,
                                    hive_types=["STRING" if pa.types.is_string(t.type) else "BIGINT" if pa.types.is_integer(t.type) else "DOUBLE" for t in schema],
                                    sha256=hashlib.sha256(path.read_bytes()).hexdigest(), path=str(path.relative_to(OUT)).replace("\\", "/")))
            print("exported", table, flush=True)
    digest = hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest()
    manifest = dict(schema_version="cpw-agent-hive-snapshot-v1", database=DATABASE,
                    source="cpw_app via TLS read-only consistent snapshot", source_mode="mysql_ads_snapshot",
                    snapshot_id=digest, hdfs_root=f"/cpw/agent_snapshots/{digest}", partitions=records,
                    limitation="This is an ADS teaching snapshot, not a completed ODS/DWD/DWS rebuild")
    (OUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def publish(manifest):
    with connection() as conn, conn.cursor() as cur:
        cur.execute("SHOW DATABASES")
        databases = {r[0] for r in cur.fetchall()}
        exists = DATABASE in databases
        if exists:
            cur.execute(f"SHOW TBLPROPERTIES {DATABASE}.ads_kpi ('cpw.snapshot_id')")
            props = cur.fetchall()
            if not any(manifest["snapshot_id"] in r for r in props):
                raise RuntimeError("Existing Hive snapshot differs. Refusing replacement.")
    if exists:
        print("Identical snapshot already published. No writes performed.")
        return
    base = manifest["hdfs_root"]
    command("docker", "exec", "-u", "hadoop", "cpw-namenode", "hdfs", "dfs", "-mkdir", "-p", base)
    for table in sorted(TABLES):
        command("docker", "cp", str(OUT / table), f"cpw-namenode:/tmp/cpw-stage5-{table}")
        command("docker", "exec", "-u", "hadoop", "cpw-namenode", "hdfs", "dfs", "-put", f"/tmp/cpw-stage5-{table}", f"{base}/{table}")
    with connection() as conn, conn.cursor() as cur:
        cur.execute(f"CREATE DATABASE {DATABASE} LOCATION 'hdfs://namenode:8020{base}'")
        for table in sorted(TABLES):
            items = [r for r in manifest["partitions"] if r["table"] == table]
            columns = ",".join(f"`{f}` {t}" for f, t in zip(items[0]["fields"], items[0]["hive_types"]))
            cur.execute(f"CREATE EXTERNAL TABLE {DATABASE}.{table} ({columns}) PARTITIONED BY (dt STRING) STORED AS ORC "
                        f"LOCATION 'hdfs://namenode:8020{base}/{table}' "
                        f"TBLPROPERTIES ('external.table.purge'='false','cpw.origin'='cpw_app TLS read-only ADS snapshot','cpw.snapshot_id'='{manifest['snapshot_id']}')")
            for item in items:
                cur.execute(f"ALTER TABLE {DATABASE}.{table} ADD PARTITION (dt='{item['dt']}') LOCATION 'hdfs://namenode:8020{base}/{table}/dt={item['dt']}'")
    print("Published real ORC snapshot", manifest["snapshot_id"], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--publish", action="store_true")
    args = p.parse_args()
    m = export()
    if args.publish:
        publish(m)
    print("partitions", len(m["partitions"]), "rows", sum(r["rows"] for r in m["partitions"]))
