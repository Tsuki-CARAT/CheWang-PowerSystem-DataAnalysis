"""Secondary check of frame time by browser epoch instead of Node receipt time."""
import json
from pathlib import Path
import sys
from analyze import metric, pairs


def frames(folder):
    events = [json.loads(line) for line in (folder/"ui.jsonl").read_text("utf8").splitlines()]
    lo, = [r["ms"] for r in events if r["kind"]=="begin"]
    hi, = [r["ms"] for r in events if r["kind"]=="end"]
    draw = [r for r in events if r["kind"]=="draw" and lo <= r["epoch"] <= hi]
    commits = {c["seq"]:c for c in map(json.loads,(folder/"commits.jsonl").read_text("utf8").splitlines())}
    gaps = [b["epoch"]-a["epoch"] for a,b in pairs(draw)]
    elapsed = [r["epoch"]-commits[r["seq"]]["sent_at"] for r in draw]
    return dict(first=draw[0]["seq"],last=draw[-1]["seq"],draws=len(draw),
                left_ms=draw[0]["epoch"]-lo,right_ms=hi-draw[-1]["epoch"],
                gap_ms=metric(gaps),start_to_draw_ms=metric(elapsed),
                skips=sum(b["seq"]!=a["seq"]+1 for a,b in pairs(draw)))


if __name__=="__main__":
    print(json.dumps(frames(Path(sys.argv[1])),indent=2))
