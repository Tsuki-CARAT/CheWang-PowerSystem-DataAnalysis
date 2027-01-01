"""Fast regression checks for isolation, timestamp mapping and SQL routing."""
from prepare_demo_sources import prepare, OUT, ROOT


def test_demo_sources_cannot_reach_formal_sinks():
    prepare()
    source = (OUT / "CpwDemoJob.java").read_text(encoding="utf-8")
    assert "mysql:3306/cpw_demo?" in source
    assert "mysql:3306/cpw_app?" not in source
    assert '"cpw_app_user"' not in source
    assert 'FROM cpw_app.ads_grid_heatmap' in source
    assert '"cpw-power"' not in source and '"cpw-demo-power"' in source
    assert '"CPW-DEMO-15min"' in source
    assert 'source_mode=\'continuous_demo\'' in source
    assert '"UPDATE rt_progress' in source
    assert 'pendingRecords++' in source and 'received_records=received_records+?' in source
    assert 'received_records=expected_records' in source
    assert 'if("watermark".equals(n.path("control").asText()))return;' in source
    generator = (OUT / "demo_generator.py").read_text(encoding="utf-8")
    assert 'a.logical_shift + cycle * 4500000' in generator
    assert '"source_event_ts"' in generator
    assert 'pacer.begin(logical' in generator and 'pacer.finish(logical)' in generator
    assert 'not t.startswith("cpw-demo-")' in generator
    compile(generator, "demo_generator.py", "exec")


def test_source_slot_cycles_without_event_time_rewind():
    base, size = 1788771600000, 900000
    logical = [base+i*size for i in range(12)]
    mapped = [base+(t-base)%(5*size) for t in logical]
    assert [69+(t-base)//size for t in mapped] == [69,70,71,72,73,69,70,71,72,73,69,70]
    assert all(a < b for a,b in zip(logical, logical[1:]))


def test_formal_reader_does_not_inherit_demo_database():
    source = (ROOT / "implementation/history-api/database.py").read_text(encoding="utf-8")
    assert 'demo = realtime and os.environ.get("CPW_REALTIME_DB") == "cpw_demo"' in source
    assert 'def reader():\n    return _connection()' in source
    assert 'return _connection(realtime=True)' in source
