"""Lossless per-source, per-tick payloads. Repeated timestamps are added at emission, not cached."""
import math
import json
import struct
import sys
import zlib
import hashlib
from build import RUN,ROOT


def prepare():
    sys.path.insert(0,str(RUN))
    import ods90
    keys,power,vehicle,pile=ods90.load(ROOT/"01-数据")
    ids={k:i for i,k in enumerate(keys)}
    if len(ids)!=5000:raise ValueError("grid dimension mismatch")
    types={k:i for i,k in enumerate(ods90.PILE_TYPES)}
    tri=struct.Struct(">Hddd")
    five=struct.Struct(">HBddddd")
    meta={"ids":keys,"slots":{}}
    for slot in range(69,74):
        stats=[]
        for kind,stream in enumerate((power,vehicle,pile)):
            rows=sorted(stream[slot],key=lambda pair:ids[pair[0]])
            records=bytearray(struct.pack(">BI",kind,len(rows)))
            seen=set()
            for k,line in rows:
                r=json.loads("{"+line)
                key=ids[k],r.get("pile_type")
                if key in seen or k!=r["grid_id"]:raise ValueError("duplicate row")
                seen.add(key)
                if kind==0:
                    records.extend(tri.pack(ids[k],r["charge_load"],r["station_load"],r["pv_gen"]))
                elif kind==1:
                    records.extend(tri.pack(ids[k],r["num_vehicle"],r["num_vehicle_c"],
                                            math.nan if r["avg_soc"] is None else r["avg_soc"]))
                else:
                    records.extend(five.pack(ids[k],types[r["pile_type"]],r["pile_total"],
                                        r["pile_occupied"],r["pile_free"],r["pile_power"],r["swap_orders"]))
            blob=zlib.compress(records,3)
            if len(blob)>950000 or zlib.decompress(blob)!=records:
                raise ValueError("invalid tick batch")
            (RUN/f"tick-{slot}-{kind}.bin").write_bytes(blob)
            stats.append(dict(records=len(rows),bytes=len(blob),sha256=hashlib.sha256(blob).hexdigest()))
        print(slot, [i['records'] for i in stats],sum(i["bytes"] for i in stats), flush=True)
        meta["slots"][slot]=stats
    (RUN/"ticks.json").write_text(json.dumps(meta),encoding="utf8")


if __name__=="__main__":
    prepare()
