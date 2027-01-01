"""Measure committed window cadence, consumer counters and formal isolation."""
import json
import statistics
import time

from realtime_demo import RUNTIME, ROOT, get, formal_digest, load_state


def main():
    samples = []
    seen = set()
    deadline = time.monotonic() + 150
    baseline = load_state()["baseline"]
    last_completed = None
    while time.monotonic() < deadline and len(samples) < 12:
        p = get("http://127.0.0.1:8198/api/v1/realtime/current")
        d = p["data"]
        info, ingest = d["demo"], d["demo"]["ingest"]
        assert p["meta"]["source_mode"] == "continuous_demo"
        assert all(abs(v) <= 1e-6 for v in d["delta"].values()), d["delta"]
        assert d["late_events"] == 0
        assert 0 <= ingest["received_records"] <= ingest["expected_records"]
        assert ingest["sample_interval"] == 900 and ingest["target_seconds"] == 5
        seq = info["sequence_no"]
        if seq not in seen and info["logical_window"] == ingest["logical_window"] and ingest["phase"] == "complete":
            seen.add(seq)
            assert ingest["received_records"] == ingest["expected_records"]
            from datetime import datetime
            completed = datetime.fromisoformat(d["window_updated_at"]).timestamp()
            sample = dict(sequence=seq, slot=d["slot"], completed=d["window_updated_at"],
                          delta=d["delta"], received_records=ingest["received_records"],
                          interval_seconds=round(completed-last_completed,3) if last_completed else None)
            samples.append(sample)
            last_completed = completed
            print(json.dumps(sample,ensure_ascii=False),flush=True)
        time.sleep(0.2)
    assert len(samples) >= 12, "Insufficient live windows"
    intervals = [r["interval_seconds"] for r in samples[1:]]
    assert all(4 <= v <= 7 for v in intervals), intervals
    assert formal_digest() == baseline
    result = dict(status="passed", samples=samples, observed_windows=len(samples),
                  mean_seconds=round(statistics.mean(intervals),3), min_seconds=min(intervals),
                  max_seconds=max(intervals), formal_unchanged=True,
                  note="One equivalent sample per 15-minute ODS window. Target cadence 5 seconds. Completion depends on actual Flink commit.")
    for out in (RUNTIME / "fast-5s-acceptance.json", ROOT / "delivery/local-integration/fast-5s-acceptance.json"):
        out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if k!='samples'},ensure_ascii=False),flush=True)


if __name__ == "__main__":
    main()
