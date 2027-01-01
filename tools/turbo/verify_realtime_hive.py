"""Read Hive via its own local CLI, comparing native sources and pile-aligned projections."""
import json
import os
import sys
import subprocess
import host
from verify_realtime_ads import same

def hive(table, cols, extra=""):
    sql=f"SELECT grid_id,slot,{cols} FROM {table} WHERE dt='20260907' AND slot BETWEEN 69 AND 73 {extra}"
    proc=subprocess.run(["docker","exec","cpw-hiveserver2","/opt/hive/bin/beeline",
        "-u","jdbc:hive2://localhost:10000/default","-n","hive","--silent=true","--showHeader=false",
        "--outputformat=tsv2","-e",sql],capture_output=True,timeout=180)
    if proc.returncode:
        raise RuntimeError(proc.stderr.decode("utf8","replace")[-450:])
    result={}
    for row in proc.stdout.decode('utf8').splitlines():
        if '\t' not in row:continue
        gid,slot,*values=row.split('\t')
        assert (gid,int(slot)) not in result
        result[gid,int(slot)]=tuple(None if v in ("NULL","\\N","null") else float(v) for v in values)
    print(table,len(result),flush=True)
    return result

def check():
    panel=hive("cpw_dws.dws_panel","charge_load,veh,chg_veh,missing_power,missing_vehicle,missing_pile,dirty,mismatch")
    source=hive("cpw_dws.dws_source","source_charge_load,source_veh,source_chg_veh,power_dirty,vehicle_dirty")
    anomaly=hive("cpw_dwd.tri_aligned","over_rating,mismatch,negative_pile,imbalance","AND dirty=1")
    assert len(panel)==25000
    os.environ.update(host.config())
    os.environ["CPW_REALTIME_DB"]="cpw_app"
    sys.path.insert(0,str(host.ig.API))
    from database import reader
    summary=[]
    with reader() as q:
        for s in range(69,74):
            x=q("SELECT * FROM rt_grid_15min WHERE window_start=%s",f"2026-09-07 {(s-1)//4:02d}:{(s-1)%4*15:02d}:00")
            assert len(x)==5000
            info=dict(slot=s,source_missing_both=0,unaligned_kw=0.,aligned_kw=0.,dirty=0,dirty_diff=0,
                      over_rating=0,mismatch=0,vehicle_dirty=0,power_dirty=0)
            for r in x:
                k=r["grid_id"],s
                p=panel[k]
                raw=source.get(k,(None,)*5)
                if k not in source:info["source_missing_both"]+=1
                for j,key in enumerate(("charge_load","veh","chg_veh")):
                    assert same(raw[j],r[key]),(s,k,key)
                    assert same(p[j],None if p[5] else r[key]),(s,k,"panel",key)
                assert tuple(p[3:6])==tuple(r[n] for n in ("missing_power","missing_vehicle","missing_pile"))
                info["unaligned_kw"]+=raw[0] or 0
                info["aligned_kw"]+=p[0] or 0
                info["dirty"]+=int(p[6])
                info["over_rating"]+=int(anomaly.get(k,(0,))[0])
                info["mismatch"]+=int(p[7] or 0)
                info["vehicle_dirty"]+=int(raw[4] or 0)
                info["power_dirty"]+=int(raw[3] or 0)
                if p[6]!=r["dirty"]:info["dirty_diff"]+=1
            print(info,flush=True)
            summary.append(info)
    return summary

if __name__=="__main__":
    dest=host.ig.WEB/".runtime/18.9"
    dest.mkdir(exist_ok=True,parents=True)
    (dest/"warehouse.json").write_text(json.dumps(check(),indent=2),encoding="utf8")
