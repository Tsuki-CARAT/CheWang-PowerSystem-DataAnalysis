"""Stage-4 acceptance checks. Uses real local services when they are ready."""
import asyncio
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import cluster_adapters
from cluster_adapters import HBaseAdapter, ClusterUnavailable
from cluster_probe import probe

async def main():
    status = probe()
    assert status["hbase"]["ready"], status
    adapter = HBaseAdapter()
    dim = await adapter.get("cpw:street_dim", "06004", ("jd_name", "district_code", "pile_cnt"))
    assert dim.source == "hbase" and dim.table == "cpw:street_dim" and len(dim.rows) == 1
    assert dim.rows[0]["pile_cnt"] == 709
    series = await adapter.street_series("06004", "2026-09-07")
    assert len(series.rows) == 96
    assert [row["slot"] for row in series.rows] == list(range(1, 97))
    try:
        await adapter.get("cpw:street_dim", "bad/row", ("jd_name",))
    except ValueError:
        pass
    else:
        raise AssertionError("unsafe RowKey was accepted")
    original = cluster_adapters.probe
    cluster_adapters.probe = lambda: {"hbase": {"ready": False}}
    try:
        try:
            await adapter.get("cpw:street_dim", "06004", ("jd_name",))
        except ClusterUnavailable:
            pass
        else:
            raise AssertionError("unavailable HBase was queried")
    finally:
        cluster_adapters.probe = original
    print("stage4 hbase acceptance: PASS", len(series.rows), "rows", series.query_ms, "ms")

if __name__ == "__main__":
    asyncio.run(main())
