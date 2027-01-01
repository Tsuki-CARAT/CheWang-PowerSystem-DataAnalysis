"""Read-only comparison against ADS for all five completed slots. Do not advance the stream."""
import json
import time
from datetime import datetime
from build import RUN
import integrated as ig
from producer import connect
from cluster import status


def test_windows():
    snapshots={}
    keys="charge_load veh chg_veh station_load pv_gen".split()
    cols=",".join(f"SUM(IF(r.{k} IS NULL OR a.{k} IS NULL,NOT(r.{k}<=>a.{k}),ABS(r.{k}-a.{k})>0.000001))" for k in keys)
    deadline=time.monotonic()+ 80
    with connect() as db,db.cursor() as q:
        while time.monotonic()<deadline and len(snapshots)<5:
            resp=ig.request(18572,"realtime/current")
            d=resp["data"]
            slot=d["slot"]
            if slot in snapshots:
                time.sleep(.7)
                continue
            q.execute(f"""SELECT a.slot,COUNT(*),SUM(r.power_ticks NOT IN (0,90) OR r.vehicle_ticks NOT IN (0,90)),
                SUM(r.missing_power<>a.missing_power OR r.missing_vehicle<>a.missing_vehicle OR r.missing_pile<>a.missing_pile),
                {cols} FROM rt_grid_15min r JOIN ads_grid_15min a ON a.grid_id=r.grid_id
                AND a.dt='20260907' AND a.slot=%s AND (HOUR(r.window_start)*4+MINUTE(r.window_start) DIV 15+1)=%s
                GROUP BY a.slot""",(slot,slot))
            row=q.fetchone()
            if not row:continue
            assert resp['meta']['status']=='running' and d['demo']['ingest']['sample_interval']==10
            assert all(abs(v)<1e-6 for v in d["delta"].values())
            fields=("grids","bad_ticks","missing_flags",*keys)
            check=dict(zip(fields,map(int,row[1:])))
            print(slot,check,d['delta'],flush=True)
            snapshots[slot]=dict(seq=d["demo"]["sequence_no"],city_kw=d["realtime"]["charge_load"],
                                 delta=d["delta"],grid_check=check)
    assert set(snapshots)==set(range(69,74))
    commits=[json.loads(line) for line in (RUN/"commits.jsonl").read_text().splitlines()]
    recs=[r for r in commits if r["seq"] in {s["seq"] for s in snapshots.values()}]
    assert len(recs)==5 and all(r["ticks"]==90 and r["expected"]==r["received"] and r["elapsed"]<10 for r in recs)
    delta=[(datetime.fromisoformat(b['commit'])-datetime.fromisoformat(a['commit'])).total_seconds()
           for a,b in zip(recs,recs[1:])]
    assert all(0<x<10 for x in delta)
    (RUN/"checks.json").write_text(json.dumps(dict(completed=recs,wall_seconds=delta,slots=snapshots,
        flink=[dict(name=j['name'],state=j['state']) for j in status()]),indent=2),encoding="utf8")
    assert all(x["grid_check"]["grids"]==5000 and not any(v for k,v in x["grid_check"].items() if k!="grids")
               for x in snapshots.values())


if __name__=="__main__":
    test_windows()
