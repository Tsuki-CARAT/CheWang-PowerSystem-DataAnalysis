"""Offline audit. Reads only the named evidence directory. No database, Docker or browser."""
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
import json
from math import ceil
from pathlib import Path
from statistics import fmean
import sys

TZ = timezone(timedelta(hours=8))
SLOTS = set(range(69, 74))
FIELDS = ("charge_load station_load pv_gen veh chg_veh avg_soc charge_ratio pile_cnt "
          "capacity_kw load_ratio online_piles pile_occupied pile_free pile_power "
          "missing_power missing_vehicle missing_pile dirty").split()
ERRORS = {"error", "http", "failure"}


def pairs(rows):
    return zip(rows, rows[1:])


def metric(values):
    values = sorted(values)
    if not values:
        return {"n": 0}
    return dict(n=len(values), min=round(values[0], 3), mean=round(fmean(values), 3),
                p95=round(values[ceil(.95*len(values))-1], 3),
                p99=round(values[ceil(.99*len(values))-1], 3),
                max=round(values[-1], 3), over5000=sum(x > 5000 for x in values))


def stamp(ms):
    return datetime.fromtimestamp(ms/1000, TZ).isoformat(timespec="milliseconds")


def audit(folder):
    def read(name):
        return (folder/name).read_text(encoding="utf-8-sig")

    def jsonl(name):
        return [json.loads(s) for s in read(name).splitlines() if s.strip()]

    def slots(name):
        return {int(k): v for k, v in json.loads(read(name)).items()}

    all_ui = jsonl("ui.jsonl")
    begin, = [i for i, r in enumerate(all_ui) if r["kind"] == "begin"]
    end, = [i for i, r in enumerate(all_ui) if r["kind"] == "end"]
    if end <= begin:
        raise ValueError("Out-of-order test boundaries")
    first, last = all_ui[begin], all_ui[end]
    lo, hi = first["ms"], last["ms"]
    events = all_ui[begin+1:end]
    counts = Counter(r["kind"] for r in events)
    by_kind = defaultdict(list)
    for event in events:
        by_kind[event["kind"]].append(event)
    polls, maps, draws = [by_kind[k] for k in ("poll", "map", "draw")]
    jobs = jsonl("jobs.jsonl")
    grids, inputs, ref = slots("grids.json"), slots("inputs.json"), slots("reference.json")
    commits = jsonl("commits.jsonl")
    receipts = {c["seq"]: c for c in commits}
    timers = {}
    for line in read("timers.txt").splitlines():
        if not line.strip():
            continue
        prefix, logical, *ts = line.split()
        if prefix != "LAB_TIMER" or len(ts) != 3 or int(logical) in timers:
            raise ValueError("Incorrect/duplicate Flink timestamps")
        timers[int(logical)] = tuple(map(int, ts))

    issues = Counter()
    examples = {}
    def check(rule, passed, detail=None):
        if not passed:
            issues[rule] += 1
            examples.setdefault(rule, detail)

    check("full_duration", first["seconds"] >= 1800 and last["elapsed"] >= 1800000
          and hi-lo >= 1800000 and abs(hi-lo-last["elapsed"]) < 1000)
    check("no_browser_errors", not (set(counts) - {"heartbeat", "draw", "map", "poll"}))
    check("data_available", min(len(polls), len(draws), len(maps)) >= 2)
    check("all_five_slots", set(grids) == set(inputs) == set(ref) == SLOTS
          == {r["slot"] for r in draws})
    for slot in SLOTS:
        g, reference = grids[slot], ref[slot]
        check("grid_fields", g["n"] == g["grids"] == 5000
              and all(g[k] == 0 for k in FIELDS + ["power_errors", "vehicle_errors"]), slot)
        check("reference", all(g[k] == reference[k] for k in ("kw","missing","alerts","flagged"))
              and g["veh_sum"] == reference["vehicles"] and g["chg_sum"] == reference["charging"], slot)
        check("input_shapes", len(inputs[slot]) == 3 and all(t["records"] > 0 for t in inputs[slot]), slot)

    timing = {}
    boundary = {}
    worst = {}
    for key, series, col in (("poll",polls,"ms"),("map",maps,"ms"),("draw",draws,"epoch"),
                             ("heartbeat",by_kind["heartbeat"],"ms")):
        gaps = [b[col]-a[col] for a, b in pairs(series)]
        timing[key+"_gap"] = metric(gaps)
        boundary[key] = [series[0][col]-lo, hi-series[-1][col]]
        if gaps:
            idx = gaps.index(max(gaps))
            worst[key] = {"start":stamp(series[idx][col]), "end":stamp(series[idx+1][col]),
                          "to_seq":series[idx+1].get("seq"), "to_slot":series[idx+1].get("slot")}
        limit = 6500 if key == "heartbeat" else 5000
        check(key+"_continuity", len(gaps) > 0 and min(gaps) >= 0
              and max(gaps+boundary[key]) <= limit)
    for k, series in (("poll",polls),("map",maps)):
        timing[k+"_request"] = metric(r["duration"] for r in series)
        for row in series:
            g = ref[row["slot"]]
            check(k+"_values", row["kw"] == g["kw"] and row["missing"] == g["missing"],
                  row["ms"])
    for p in polls:
        check("current_status", p["lab"] and p["state"] == "running" and p["ingest"] == 10
              and p["late"] == 0, p["seq"])
        check("current_delta", p["delta"] == {"charge_load":0,"veh":0,"chg_veh":0}, p["seq"])
        check("current_alerts", p["alertCount"] == ref[p["slot"]]["alerts"], p["seq"])
    for a, b in pairs(polls):
        check("current_order", b["seq"]-a["seq"] in (0, 1)
              and (b["slot"]-a["slot"]) % 5 == b["seq"]-a["seq"]
              and (a["source"] == b["source"]) == (a["seq"] == b["seq"]), b["seq"])
    for r in maps:
        check("map_size", r["rows"] == 5000, r["ms"])
    for a, b in pairs(maps):
        check("map_order", (b["slot"]-a["slot"]) % 5 == 1, b["ms"])
    for a, b in pairs(draws):
        check("draw_order", b["seq"] == a["seq"]+1 and (b["slot"]-a["slot"]) % 5 == 1
              and b["source"] != a["source"], b["seq"])

    # The probe receives heatmap JSON independently of Vue, sometimes after draw.
    # Use the business slot and nearest timestamp, never the array index alone.
    all_maps = [r for r in all_ui if r["kind"] == "map"]
    all_polls = {}
    for p in all_ui:
        if p["kind"] == "poll":
            all_polls.setdefault(p["seq"], p)
    matched = set()
    phases = defaultdict(list)
    slow = []
    early = defaultdict(list)
    check("unique_commits", len(receipts) == len(commits))
    check("receipt_coverage", set(receipts) == {r["seq"] for r in draws})
    check("timer_coverage", set(timers) == {r["logical"] for r in commits})
    timing["receipt_gap"] = metric(b["seen_at"]-a["seen_at"] for a,b in pairs(commits))
    completion = [timers[c["logical"]][2] for c in commits if c["logical"] in timers]
    timing["transaction_gap"] = metric(b-a for a,b in pairs(completion))
    check("transaction_gap", bool(completion) and all(0 < b-a <= 5000 for a,b in pairs(completion)))
    for a, b in pairs(commits):
        check("commit_order", b["seq"] == a["seq"]+1 and b["logical"]-a["logical"] == 900000
              and b["sent_at"] >= a["seen_at"], b["seq"])
    for row in draws:
        seq, slot, when = row["seq"], row["slot"], row["epoch"]
        check("draw_ui", row["ui"] == seq and row["running"] and row["visible"]
              and row["rows"] == 5000 and row["kw"] == ref[slot]["kw"]
              and row["loaded"] <= row["start"] <= row["done"] <= row["paint"], seq)
        poll = all_polls.get(seq)
        check("draw_poll", poll is not None and all(poll[k] == row[k] for k in ("source","kw","slot")), seq)
        nearest = min((m for m in all_maps if m["slot"] == slot),
                      key=lambda m: abs(m["ms"]-when), default=None)
        if nearest is None:
            check("map_missing", False, seq)
        else:
            check("draw_map", nearest["ms"] not in matched and abs(nearest["ms"]-when) < 2500
                  and nearest["rows"] == 5000 and nearest["kw"] == row["kw"]
                  and nearest["missing"] == ref[slot]["missing"], seq)
            matched.add(nearest["ms"])
            phases["map_probe_distance"].append(abs(nearest["ms"]-when))
        c = receipts.get(seq)
        if c is None or c["logical"] not in timers:
            check("missing_receipt_or_timer", False, seq)
            continue
        expected = sum(t["records"] for t in inputs[slot])*90
        check("sampling", c["slot"] == slot == 69+((c["logical"]-1788771600000)//900000)%5
              and c["ticks"] == 90 and c["data_batches"] == 270 and c["watermarks"] == 3
              and c["expected"] == c["received"] == expected and not c["ack_uncertain"], seq)
        tr, before, done = timers[c["logical"]]
        check("timing_order", tr <= before <= done and c["sent_at"] <= c["end_send"]
              <= c["acked"] <= c["seen_at"], seq)
        times = dict(send=c["end_send"]-c["sent_at"], flush=c["acked"]-c["end_send"],
                     end_to_timer=tr-c["end_send"], aggregate_publish=before-tr,
                     jdbc_commit=done-before, commit_to_receipt=c["seen_at"]-done,
                     start_to_receipt=c["seen_at"]-c["sent_at"],
                     loaded_to_draw=row["start"]-row["loaded"], js_draw=row["done"]-row["start"],
                     double_raf=row["paint"]-row["done"], commit_to_draw=when-done,
                     end_send_to_draw=when-c["end_send"], start_to_draw=when-c["sent_at"])
        if poll:
            times["commit_to_first_poll"] = poll["ms"]-done
        # MySQL visibility can precede the JDBC caller returning. Never treat
        # a signed cross-process delta as the actual first visibility time.
        times["before_commit_to_draw"] = when-before
        for k, v in times.items():
            phases[k].append(v)
            if v < 0:
                early[k].append({"seq":seq, "signed_ms":v})
        # Bound the causal path using this PC's send start, before MySQL has
        # seen this window, and the browser clock on the very same PC.
        check("end_to_end_budget", 0 <= times["start_to_draw"] <= 5000, seq)
        check("before_commit_to_draw", 0 <= times["before_commit_to_draw"] <= 5000, seq)
        if times["start_to_draw"] > 5000:
            slow.append(seq)
    unmatched_maps = [r["ms"] for r in maps if r["ms"] not in matched]
    check("unmatched_interior", all(min(ms-lo,hi-ms) < 2500 for ms in unmatched_maps))
    for slot,g in grids.items():
        check("grid_sample_in_run", g["seq"] in receipts and receipts[g["seq"]]["slot"] == slot, slot)
    for p in polls:
        if p["seq"] not in receipts:
            check("unmatched_current", min(p["ms"]-lo,hi-p["ms"]) <= 5000, p["seq"])
    timing.update({k:metric(v) for k,v in phases.items()})

    def epoch(j):
        return round(datetime.fromisoformat(j["time"]).timestamp()*1000)
    health = [j for j in jobs if lo <= epoch(j) <= hi]
    check("health", all(j.get("state") == "RUNNING" and j.get("prior_web")
              and "error" not in j for j in health))
    ts = [lo] + [epoch(j) for j in health] + [hi]
    check("health_coverage", max(b-a for a,b in pairs(ts)) < 16000)
    samples = [j for j in health if "checkpoints" in j and "machine" in j]
    cp = [j["checkpoints"] for j in samples]
    # Counters are cumulative from process launch. Compare to the last
    # observation before the measurement and keep the startup count visible.
    prior = [j["checkpoints"] for j in jobs if epoch(j) < lo and "checkpoints" in j]
    baseline_cp = prior[-1] if prior else cp[0]
    check("checkpoints", prior and cp and cp[-1]["completed"] > cp[0]["completed"]
          and all(x["failed"] == baseline_cp["failed"] for x in cp))
    def kafka(suffix):
        return [float(v) for j in samples for k,v in j["kafka"].items() if k.endswith(suffix)]
    progress = {}
    repeated = {}
    for topic in ("power", "pile", "vehicle"):
        offsets = kafka(topic+".partition.0.currentOffset")
        # Flink may return the same cached gauge twice. Report every plateau.
        # Each pair of samples 20 s apart must advance, with zero regressions.
        repeated[topic] = [samples[i+1]["time"] for i,(a,b) in enumerate(pairs(offsets)) if a == b]
        check(topic+"_progress", len(offsets) == len(samples)
              and all(a <= b for a,b in pairs(offsets))
              and all(a < b for a,b in zip(offsets,offsets[2:])))
        progress[topic] = [offsets[0],offsets[-1]] if offsets else []
    baseline = json.loads(read("prior-map.json"))
    timing["prior_map_gap"] = metric(b["ms"]-a["ms"] for a,b in pairs(baseline[1:]))
    slow_gaps = [{"from":a["seq"],"to":b["seq"],"ms":b["epoch"]-a["epoch"]}
                 for a,b in pairs(draws) if b["epoch"]-a["epoch"] > 5000]
    return {
        "passed":not issues, "issues":dict(issues), "examples":examples,
        "start":stamp(lo), "end":stamp(hi), "browser":first["browser"], "wall_ms":hi-lo,
        "monotonic_ms":last["elapsed"], "events":dict(counts),
        "outside_errors":{"before":sum(r["kind"] in ERRORS for r in all_ui[:begin]),
                          "after":sum(r["kind"] in ERRORS for r in all_ui[end+1:])},
        "boundary_ms":boundary, "seq":[draws[0]["seq"],draws[-1]["seq"]],
        "slot_counts":dict(Counter(r["slot"] for r in draws)), "stale":sum(p["state"]!="running" for p in polls),
        "unmatched_boundary_maps":unmatched_maps, "draw_gap_over_5s":slow_gaps,
        "negative_deltas":dict(early), "start_to_draw_over_5s":slow, "commits":len(receipts), "timers":len(timers),
        "records":sum(c["received"] for c in commits), "worst":worst, "timing_ms":timing,
        "health":{"samples":len(health),"healthy":len(samples),
                  "checkpoints":[cp[0],cp[-1]] if cp else [],"pretest":baseline_cp,
                  "new_failures":cp[-1]["failed"]-baseline_cp["failed"],
                  "topic_offsets":progress, "repeated_offsets":repeated,
                  "lag_max":max(kafka("records-lag-max"), default=None),
                  "pending_max":max(kafka("pendingRecords"),default=None),
                  "min_available_mib":min((j["machine"]["available_mib"] for j in samples),default=None),
                  "cpu_pct":metric(j["machine"]["cpu"] for j in samples if j["machine"]["cpu"] is not None)}
    }


if __name__ == "__main__":
    result = audit(Path(sys.argv[1]))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(0 if result["passed"] else 1)
