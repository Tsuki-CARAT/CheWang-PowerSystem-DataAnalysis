"""Read-only live acceptance of source values, cycling and formal isolation."""
import argparse
import json
from pathlib import Path
import time

from realtime_demo import ROOT, RUNTIME, get, admin, formal_digest, load_state


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--windows", type=int, default=7)
    parser.add_argument("--timeout", type=int, default=720)
    parser.add_argument("--min-sequence", type=int)
    args = parser.parse_args()
    started = time.monotonic()
    seen = {}
    baseline = load_state()["baseline"]
    first_sequence = args.min_sequence
    if first_sequence is None:
        first_sequence = load_state().get("start_sequence")
        if first_sequence is None:
            first_sequence = int(admin("SELECT sequence_no FROM cpw_demo.demo_state WHERE id=1;").strip())
    while time.monotonic() - started < args.timeout:
        payload = get("http://127.0.0.1:8198/api/v1/realtime/current")
        d, meta = payload["data"], payload["meta"]
        if meta["status"] == "waiting":
            time.sleep(2)
            continue
        assert meta["source_mode"] == "continuous_demo" and meta["demo"]
        assert all(abs(d["delta"][k]) <= 0.000001 for k in ("charge_load", "veh", "chg_veh")), d["delta"]
        assert d["late_events"] == 0, d["late_events"]
        state = admin("SELECT sequence_no,logical_window,source_window,cycle FROM cpw_demo.demo_state WHERE id=1;").strip().split("\t")
        seq = int(state[0])
        if seq <= first_sequence:
            time.sleep(2)
            continue
        if state[2].replace(" ", "T") != d["window_start"][:19]:
            continue  # Two independent read snapshots straddled a window commit.
        if seq not in seen:
            record = dict(sequence=seq, logical_window=int(state[1]), cycle=int(state[3]),
                          source_slot=d["slot"], source_window=d["window_start"], delta=d["delta"], status=meta["status"],
                          charge_load=d["realtime"]["charge_load"], late_events=d["late_events"])
            seen[seq] = record
            print(json.dumps(record, ensure_ascii=False), flush=True)
        rows = list(seen.values())
        assert all(b["logical_window"] > a["logical_window"] for a, b in zip(rows, rows[1:]))
        if len(seen) >= args.windows:
            break
        time.sleep(2)
    assert len(seen) >= args.windows, f"Only observed {len(seen)} windows"
    after = formal_digest()
    assert baseline == after, "Formal realtime state changed"
    # Fetch the actual UI map contract, keeping NULL missing measurements.
    latest = get("http://127.0.0.1:8198/api/v1/realtime/current")["data"]
    points = get(f"http://127.0.0.1:8198/api/v1/heatmap?dt=2026-09-07&slot={latest['slot']}&metric=charge_load&mode=grid&source=realtime")
    assert len(points["data"]["points"]) == 5000
    assert sum(p["value"] is None for p in points["data"]["points"]) == latest["realtime"]["missing_grids"]
    report = dict(status="passed", windows=list(seen.values()), formal_unchanged=True,
                  map_grid_count=5000, baseline=baseline, after=after,
                  interval=load_state()["interval"], rate=load_state()["rate"],
                  elapsed_seconds=round(time.monotonic()-started,1))
    for name in ("acceptance.json", f"acceptance-interval-{report['interval']}.json"):
        (RUNTIME / name).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("PASS isolated replay values, map, event times and formal state", flush=True)


if __name__ == "__main__":
    main()
