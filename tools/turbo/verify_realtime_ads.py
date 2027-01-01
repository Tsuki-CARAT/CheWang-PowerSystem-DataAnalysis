"""Verify five completed cpw_app ODS replay windows against the published ADS tables."""
from collections import Counter, defaultdict
from pathlib import Path
import json
import math

EPS=1e-6
FIELDS=("charge_load","station_load","pv_gen","veh","chg_veh","avg_soc","charge_ratio","pile_cnt",
        "capacity_kw","load_ratio","online_piles","pile_occupied","pile_free","pile_power",
        "missing_power","missing_vehicle","missing_pile")
ALIASES={"online_piles":"pile_total","pile_power":"pile_power_kw"}


def same(a,b):
    if a is None or b is None:
        return a is b
    return math.isclose(a,b,rel_tol=0,abs_tol=EPS)


def aggregate(rows):
    vals={}
    for k in ("charge_load","veh","chg_veh","capacity_kw","online_piles"):
        obs=[r[k] for r in rows if r[k] is not None]
        vals[k]=math.fsum(obs) if obs else None
    vals["load_ratio"]=vals["charge_load"]/vals["capacity_kw"] if vals["capacity_kw"] and vals["charge_load"] is not None else None
    vals["missing_power"]=sum(r["charge_load"] is None for r in rows)
    return vals


def check(q):
    reports=[]
    for slot in range(69,74):
        window=f"2026-09-07 {(slot-1)//4:02d}:{(slot-1)%4*15:02d}:00"
        live=q("SELECT * FROM rt_grid_15min WHERE window_start=%s",window)
        summary=q("SELECT * FROM rt_window WHERE window_start=%s",window)[0]
        ads=q("SELECT * FROM ads_grid_15min WHERE dt='20260907' AND slot=%s",slot)
        lookup={r["grid_id"]:r for r in ads}
        assert len(live)==len(lookup)==len(ads)==len(set(x["grid_id"] for x in live))==5000
        diff=Counter()
        streets,districts=defaultdict(list),defaultdict(list)
        negative=[]
        for row in live:
            g=lookup[row["grid_id"]]
            for k in FIELDS:
                if not same(row[k],g[ALIASES.get(k,k)]):diff[k]+=1
            for k in ("power","vehicle"):
                if row[k+"_ticks"]!=(0 if g["missing_"+k] else 90):diff[k+"_ticks"]+=1
            if row["dirty"]!=g["dirty"]:diff["dirty_flag_scope"]+=1
            if row["charge_load"] is not None and row["charge_load"]<0:
                negative.append([row["grid_id"],row["charge_load"],row["dirty"],g["dirty"]])
            assert row["source_mode"]=="ods_replay"
            streets[g["xzq_name"],g["jd_name"]].append(row)
            districts[g["xzq_name"]].append(row)
        assert len(streets)==164 and len(districts)==16
        street_ads=q("SELECT * FROM ads_street_series WHERE dt='20260907' AND slot=%s",slot)
        region_ads=q("SELECT * FROM ads_region_series WHERE dt='20260907' AND slot=%s",slot)
        assert len(street_ads)==226 and len(region_ads)==17
        for r in street_ads+region_ads:
            if r.get("scope")=="city": group=live
            elif r.get("scope")=="district": group=districts[r["xzq_name"]]
            else: group=streets.get((r["xzq_name"],r["jd_name"]))
            if not group:
                assert r["capacity_kw"]==0 and r["charge_load_kw"]==0 and r["load_ratio"] is None
                continue
            group_sum=aggregate(group)
            for k in ("charge_load","capacity_kw","load_ratio","missing_power"):
                if not same(group_sum[k],r["charge_load_kw" if k=="charge_load" else k]):
                    diff[(r.get("scope") or "street")+"_"+k]+=1
        region=next(r for r in region_ads if r["scope"]=="city")
        city=aggregate(live)
        for k in ("charge_load","veh","chg_veh","online_piles"):
            assert same(city[k],summary[k])
        assert same(city["missing_power"],summary["missing_grids"])
        assert same(summary["missing_ratio"],city["missing_power"]/5000)
        for k in ("charge_load","veh","chg_veh","online_piles"):
            city[k]=round(city[k],6)
        reports.append(dict(slot=slot,grid_count=len(live),city=city,negative=negative,
            missing_vehicle=sum(r["missing_vehicle"] for r in live),missing_pile=sum(r["missing_pile"] for r in live),
            vehicle_all_grids=region["vehicle_count"],vehicle_piled_only=city["veh"],
            no_capacity_streets=sum(r["capacity_kw"]==0 for r in street_ads),
            all_missing_streets=sum(r["charge_load_kw"] is None for r in street_ads),
            rt_dirty=sum(r["dirty"] for r in live),ads_dirty=sum(r["dirty"] for r in ads),differences=dict(diff)))
        print(slot,city,diff,flush=True)
    return dict(source="cpw_app",abs_tolerance=EPS,fields=FIELDS,windows=reports)


if __name__=="__main__":
    import host,sys,os
    os.environ.update(host.config())
    os.environ["CPW_REALTIME_DB"]="cpw_app"
    sys.path.insert(0,str(host.ig.API))
    from database import reader
    with reader() as query:
        result=check(query)
    path=host.ig.WEB/".runtime/18.9"
    path.mkdir(parents=True,exist_ok=True)
    (path/"formal.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")
    assert all(not (set(r["differences"])-{"dirty_flag_scope"}) for r in result["windows"])
