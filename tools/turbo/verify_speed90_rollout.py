"""Read-only, one committed snapshot per speed90 source window, before any new write."""
import os
import sys
import json
import time
import host
from verify_realtime_ads import FIELDS, ALIASES
import verify_realtime_scope

def compare():
    os.environ.update(host.config())
    sys.path.insert(0,str(host.RUN/"api"))
    import database
    assert os.path.samefile(database.__file__,host.RUN/"api/database.py")
    windows={}
    expressions=[]
    for f in (*FIELDS,"dirty"):
        ref="a."+ALIASES.get(f,f)
        col="r."+f
        expressions.append(f"SUM(({col} IS NULL) <> ({ref} IS NULL) OR COALESCE(ABS({col}-{ref})>0.000001,0)) AS {f}")
    fields=",".join(expressions)
    start=time.monotonic()
    while len(windows)<5 and time.monotonic()-start<95:
        time.sleep(.5)
        with database.realtime_reader() as q:
            state=q("SELECT sequence_no,source_window FROM demo_state WHERE id=1")[0]
            stamp=state["source_window"]
            slot=stamp.hour*4+stamp.minute//15+1
            if slot in windows:continue
            result=q(f"""SELECT COUNT(*) AS n, COUNT(DISTINCT r.grid_id) AS distinct_grids,
                 SUM(r.dirty) AS flagged, SUM(a.dirty) AS expected,
                 SUM(r.power_ticks<>IF(a.missing_power=1,0,90)) AS bad_power,
                 SUM(r.vehicle_ticks<>IF(a.missing_vehicle=1,0,90)) AS bad_vehicle,
                 SUM(r.charge_load IS NULL) AS missing,
                 SUM(r.charge_load<0 AND r.dirty=1) AS flagged_negative,
                 SUM(r.charge_load) AS kw, SUM(r.veh) AS vehicles, SUM(r.chg_veh) AS charging,
                 {fields} FROM rt_grid_15min r JOIN ads_grid_15min a
                 ON r.grid_id=a.grid_id AND a.dt='20260907' AND a.slot=%s
                 WHERE r.window_start=%s AND r.source_mode='continuous_demo'""",slot,stamp)[0]
            rules=q("SELECT rule_id, threshold FROM rt_rule_config")
            alerts=q("SELECT rule_id,grid_id FROM rt_active_alert WHERE window_start=%s",stamp)
            summary=q("SELECT * FROM rt_window WHERE window_start=%s",stamp)[0]
            alert_limits={x['rule_id']:float(x['threshold']) for x in rules}
            assert alert_limits['R-OVERLOAD']==.05
            triggers=q("SELECT grid_id FROM rt_grid_15min WHERE window_start=%s AND charge_load/NULLIF(capacity_kw,0)>%s",stamp,.05)
            expected={("R-OVERLOAD",r["grid_id"]) for r in triggers}
            for k,v in (("R-MISSING",summary["missing_ratio"]),("R-CITY-PEAK",summary["charge_load"])):
                if v>alert_limits[k]:expected.add((k,None))
            assert len(expected)==len(alerts) and expected=={(r["rule_id"],r["grid_id"]) for r in alerts}
            assert result["n"]==result["distinct_grids"]==5000
            assert not any(result[f] for f in (*FIELDS,"dirty","bad_power","bad_vehicle"))
            for f,key in [("kw","charge_load"),("vehicles","veh"),("charging","chg_veh")]:
                assert abs(result[f]-summary[key])<=1e-6
            assert result["missing"]==summary["missing_grids"]
            windows[slot]=dict(seq=state["sequence_no"],alerts=len(alerts),slot=slot,
                 **{k:round(v,6) if isinstance(v,float) else int(v) for k,v in result.items()})
            print(slot,result["flagged"],"dirty,",len(alerts),"alerts",flush=True)
    assert set(windows)==set(range(69,74)) and sum(v["flagged"] for v in windows.values())==26
    return windows

def main():
    out=host.ig.WEB/".runtime/18.10"
    out.mkdir(exist_ok=True,parents=True)
    def save(key,data):
        (out/(key+".json")).write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding="utf8")
    save("online-grids",compare())
    for port in (18572,18672):
        save("scope-"+str(port),verify_realtime_scope.check(port))

if __name__=="__main__":
    main()
