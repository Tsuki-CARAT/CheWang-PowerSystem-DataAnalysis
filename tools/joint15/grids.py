"""Compare the latest completed lab window to the reference, using consistent read-only snapshots."""
from lab import LAB, engine, HERE
import json
import time
from datetime import datetime


def main(name):
    app=engine()
    import producer
    from verify_realtime_ads import FIELDS, ALIASES
    fields=[]
    for f in (*FIELDS,"dirty"):
        a="a."+ALIASES.get(f,f)
        r="r."+f
        fields.append(f"SUM(({r} IS NULL) <> ({a} IS NULL) OR COALESCE(ABS({r}-{a})>0.000001,0)) AS {f}")
    data={}
    start=time.monotonic()
    with producer.connect() as db,db.cursor() as q:
        q.execute("SELECT DATABASE()")
        if q.fetchone()[0]!="cpw_s5lab":raise RuntimeError("isolated connection required")
        while len(data)<5 and time.monotonic()-start<90:
            time.sleep(.55)
            q.execute("START TRANSACTION READ ONLY, WITH CONSISTENT SNAPSHOT")
            try:
                q.execute("select sequence_no,source_window from demo_state where id=1")
                seq,stamp=q.fetchone()
                slot=stamp.hour*4+stamp.minute//15+1
                if slot in data:continue
                query=f"""SELECT COUNT(*) AS n,COUNT(DISTINCT r.grid_id) AS grids,
                    SUM(r.power_ticks<>IF(a.missing_power=1,0,90)) AS power_errors,
                    SUM(r.vehicle_ticks<>IF(a.missing_vehicle=1,0,90)) AS vehicle_errors,
                    SUM(r.dirty) AS flagged, SUM(r.charge_load IS NULL) AS missing,
                    SUM(r.charge_load) AS kw,SUM(r.veh) AS veh_sum,SUM(r.chg_veh) AS chg_sum,
                    {",".join(fields)}
                    FROM rt_grid_15min r JOIN cpw_app.ads_grid_15min a ON r.grid_id=a.grid_id
                    AND a.dt='20260907' AND a.slot=%s WHERE r.window_start=%s AND r.source_mode='continuous_demo'"""
                q.execute(query,(slot,stamp))
                row={d[0]:round(float(v),6) if d[0]=="kw" else round(v) for d,v in zip(q.description,q.fetchone())}
                q.execute("SELECT COUNT(*) FROM rt_active_alert WHERE window_start=%s",(stamp,))
                row["alerts"]=q.fetchone()[0]
                if row["grids"]!=5000 or row["n"]!=5000 or any(row[k] for k in (*FIELDS,"dirty","power_errors","vehicle_errors")):
                    raise ValueError(row)
                row["seq"]=seq
                data[slot]=row
                print(slot,seq,row["n"],row["kw"],row["alerts"],flush=True)
            finally:
                db.rollback()
    if set(data)!=set(range(69,74)):raise RuntimeError("Five windows required")
    with (LAB/name/"grids.json").open("x",encoding="utf8") as f:
        json.dump(data,f,indent=2)

if __name__=="__main__":
    import sys
    main(sys.argv[1])
