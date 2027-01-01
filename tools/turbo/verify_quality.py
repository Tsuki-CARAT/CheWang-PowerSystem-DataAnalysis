"""Check all speed90 tick frames against the two Java accumulators and published quality flags."""
import csv
import hashlib
import json
import os
import subprocess
import sys
import build
import host

def run():
    data=host.RUN
    output=host.ig.WEB/".runtime/18.9/compile"
    output.mkdir(exist_ok=True,parents=True)
    build.RUN=output
    build.LIB=output/"lib"
    build.build()
    root=host.ROOT
    source=root/"implementation/data-platform/flink/CpwJob.java"
    cp=os.pathsep.join(map(str,[output/"classes",root/"work/demo-build/lib/*",build.LIB/"*"]))
    subprocess.run(["javac","--release","17","-encoding","UTF-8","-proc:none","-cp",cp,
                    "-d",str(output/"classes"),str(source),str(output/"CpwDemoJob.java"),
                    str(host.HERE/"VerifyP3Quality.java")],check=True)
    rates={}
    with (root/"01-数据/dim/pile_info.csv").open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            key=r["pile_type"]
            val=float(r["rated_power_kw"])
            assert rates.setdefault(key,val)==val
    import re
    src=source.read_text("utf8")
    types=json.loads("["+re.search(r"TYPES=\{([^}]+)",src)[1]+"]")
    rating=json.loads("["+re.search(r"RATED_KW=\{([^}]+)",src)[1]+"]")
    assert dict(zip(types,rating,strict=True))==rates
    frames=json.loads((data/"ticks.json").read_text("utf8"))
    for slot,stats in frames["slots"].items():
        for j,stat in enumerate(stats):
            assert hashlib.sha256((data/f"tick-{slot}-{j}.bin").read_bytes()).hexdigest()==stat["sha256"]
    raw=subprocess.check_output(["java","-Xmx384m","-cp",cp,"VerifyP3Quality",str(data)],text=True)
    actual={(int(s),frames["ids"][int(idx)]) for key,s,idx in
            (line.split() for line in raw.splitlines() if line.startswith("DIRTY "))}
    os.environ.update(host.config())
    sys.path.insert(0,str(host.ig.API))
    from database import reader
    with reader() as q:
        rows=q("SELECT slot,grid_id,dirty FROM ads_grid_15min WHERE dt='20260907' AND slot BETWEEN 69 AND 73")
    expected={(r["slot"],r["grid_id"]) for r in rows if r["dirty"]}
    assert len(rows)==25000 and len(expected)==26
    assert actual==expected,(len(actual),len(actual^expected))
    result=dict(rated_kw=rates,rows=len(rows),matched_dirty=len(actual),mismatches=0,
                slots={s:sum(k[0]==s for k in actual) for s in range(69,74)},ticks=90)
    (output.parent/"quality.json").write_text(json.dumps(result,indent=2),encoding="utf8")
    print(result)


if __name__=="__main__":
    run()
