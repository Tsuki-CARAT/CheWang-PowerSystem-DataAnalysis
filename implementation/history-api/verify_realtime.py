"""Non-mutating P3 reconciliation for the four completed acceptance windows."""
import json
import time
import math
import statistics
from pathlib import Path
from datetime import datetime
import httpx
from database import reader

ROOT=Path(__file__).resolve().parent
E=ROOT/"evidence"
pairs=("charge_load:kw veh:veh chg_veh:chg avg_soc:soc online_piles:piles pile_power:pile_kw "
       "pile_occupied:occ pile_free:free station_load:station pv_gen:pv missing_power:mp "
       "missing_vehicle:mv missing_pile:ml").split()

def load(name):
    return json.loads((E/name).read_text(encoding="utf8"))

def main():
    checks=[]
    for pair in pairs:
        a,b=pair.split(":")
        checks.append(f"SUM(IF(({a} IS NULL)<>(offline_{b} IS NULL) OR ABS({a}-offline_{b})>1e-6,1,0)) AS err_{a}")
    sql="""SELECT slot, COUNT(*) AS grids, SUM(IF(power_ticks<>90*(1-missing_power)
           OR vehicle_ticks<>90*(1-missing_vehicle),1,0)) AS err_ticks, """+",".join(checks)+"""
           FROM rt_grid_compare WHERE window_start >= '2026-09-07 17:00:00'
           AND window_start < '2026-09-07 18:00:00' GROUP BY slot ORDER BY slot"""
    with reader() as q:
        rows=q(sql)
        assert [r["slot"] for r in rows]==[69,70,71,72], rows
        for row in rows:
            assert row["grids"]==5000 and not any(v for k,v in row.items() if k.startswith("err_")),row
        counts=q("""SELECT window_start,rule_id,COUNT(*) AS n FROM rt_active_alert
                 WHERE window_start >= '2026-09-07 17:00:00' AND window_start < '2026-09-07 18:00:00'
                 GROUP BY window_start,rule_id ORDER BY window_start,rule_id""")
        assert len(counts)==8 and [r["n"] for r in counts]==[1,994,1,1043,1,1095,1,1122]
    result=dict(comparisons=rows,alerts=counts,windows=[])
    for slot in [71,72]:
        phases={r["phase"]:r for r in load(f"replay-{slot}.json")}
        closed=phases["closed"]
        assert closed["state"]=="running" and phases["done"]["state"]=="stale"
        assert closed["late_events"]==phases["before"]["late_events"]
        assert all(v==0 for v in closed["delta"].values())
        if slot==71:
            stop=phases["stopped_10s"]
            assert stop["state"]=="stale" and stop["realtime"]==closed["realtime"]
            assert stop["last_update"]==closed["last_update"] and "broker_healthy" in phases
        ui=load(f"p3-{slot}.json")
        assert not ui["errors"] and ui["active"][1:]==ui["stale"][1:]
        gap=max(y-x for x,y in zip(ui["polls"],ui["polls"][1:]))
        first=min(t for t,s,code in ui["frames"] if s==str(slot) and code==200)
        ms=round(first-datetime.fromisoformat(closed["last_update"]).timestamp()*1000)
        assert gap<=5000 and 0<=ms<=5000
        result["windows"].append(dict(slot=slot,poll_max_ms=gap,first_map_response_ms=ms,
                                     realtime=closed["realtime"],delta=closed["delta"]))
    interaction=load("p3-interact.json")
    assert [i["alerts"] for i in interaction["changes"]]==[1122,1123,1124,1123]
    with httpx.Client(base_url="http://127.0.0.1:8197/api/v1/",timeout=10,trust_env=False) as c:
        def get(path,**params):
            r=c.get(path,params=params)
            r.raise_for_status()
            return r.json()["data"]
        current=get("realtime/current")
        if current["slot"]==72:
            assert interaction["ack"] in current["alerts"]
        assert {r["id"]:r["threshold"] for r in get("rules")["rules"]}==interaction["original"]
        times=[]
        for i in range(10):
            t=time.perf_counter()
            frame=get("heatmap",source="realtime",metric="charge_load",slot=current["slot"])
            times.append(round(1000*(time.perf_counter()-t)))
            assert len(frame["points"])==5000
            assert math.isclose(sum(r["value"] or 0 for r in frame["points"]),current["realtime"]["charge_load"],abs_tol=1e-6)
        result.update(map_median_ms=statistics.median(times),map_max_ms=max(times),map_slot=current["slot"])
    result["passed"]=True
    print(result["windows"],result["map_median_ms"],result["map_max_ms"])
    (ROOT/"realtime_verified.json").write_text(json.dumps(result,indent=2,default=str),encoding="utf8")

if __name__=="__main__":
    main()
