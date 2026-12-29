#!/usr/bin/env python3
"""Prepare 82-channel (grid, 15-min) data for horizon=1 charge-load forecasting."""
from __future__ import annotations
import argparse, json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable
import numpy as np
import pandas as pd

PILE_TYPES = ["v2g_30","v2g_60","v2g_120","v2g_inf","ac","dc_30","dc_60","dc_120","dc_250","dc_480","dc_1k","dc_inf"]
VEHICLE_TYPES = ["出租车","网约车","私家车","重型卡车","轻重型卡车","公交车"]
VEHICLE_METRICS = ["num_vehicle","num_vehicle_d","num_vehicle_p","num_vehicle_c","avg_soc"]
POWER_CHANNELS = ["charge_load","pv_gen","station_load"]
PILE_CHANNELS = [f"{p}_{m}" for p in PILE_TYPES for m in ("t","o","f","p")] + ["swap_orders"]
VEHICLE_CHANNELS = [f"{t}__{m}" for t in VEHICLE_TYPES for m in VEHICLE_METRICS]
FEATURE_NAMES = [f"power__{x}" for x in POWER_CHANNELS] + [f"pile__{x}" for x in PILE_CHANNELS] + [f"vehicle__{x}" for x in VEHICLE_CHANNELS]
assert len(FEATURE_NAMES) == 82
SPLITS = {"train":{"20260902","20260903","20260904"}, "val":{"20260905","20260906"}, "test":{"20260907"}}


def find_day_file(root: Path, kind: str, date: str, filename: str) -> Path:
    hits = [p for p in (root/"ods"/kind).rglob(filename) if f"dt={date}" in str(p.parent)]
    if not hits: raise FileNotFoundError(f"missing {kind}/{date}/{filename}")
    return hits[0]


def grid_and_capacity(root: Path, max_grids: int|None):
    d = root/"dim"
    valid = set(pd.read_csv(d/"sh_grid_500m.csv", usecols=["grid_id"], dtype={"grid_id":"string"})["grid_id"].dropna().astype(str))
    prof = pd.read_csv(d/"grid_pile_profile.csv", usecols=["grid_id","pile_cnt"], dtype={"grid_id":"string"})
    prof["pile_cnt"] = pd.to_numeric(prof["pile_cnt"], errors="coerce").fillna(0)
    cnt = prof[prof.grid_id.astype(str).isin(valid)].groupby(prof.grid_id.astype(str)).pile_cnt.sum()
    ids = sorted([str(g) for g,n in cnt.items() if n>0])
    if max_grids: ids = ids[:max_grids]
    pi = pd.read_csv(d/"pile_info.csv", usecols=["grid_id","rated_power_kw"], dtype={"grid_id":"string"})
    pi["rated_power_kw"] = pd.to_numeric(pi.rated_power_kw, errors="coerce").fillna(0)
    cap = pi.groupby(pi.grid_id.astype(str)).rated_power_kw.sum().reindex(ids).fillna(0)
    return ids, cap


def full_index(ids):
    return pd.MultiIndex.from_product([ids, range(1,97)], names=["grid_id","slot"])


def clean_nonnegative(df: pd.DataFrame, cols: Iterable[str], soc=False):
    for c in cols:
        df[c] = pd.to_numeric(df[c], errors="coerce")
        if soc: df.loc[(df[c]<0)|(df[c]>100),c] = np.nan
        else: df.loc[df[c]<0,c] = np.nan
    return df


def load_power(path, grids):
    cols=["grid_id","slot",*POWER_CHANNELS]
    df=pd.read_csv(path,usecols=cols,dtype={"grid_id":"string"}); df.grid_id=df.grid_id.astype(str)
    df=df[df.grid_id.isin(grids)].copy(); df.slot=pd.to_numeric(df.slot,errors="coerce").astype("Int64")
    df=df.dropna(subset=["slot"]).drop_duplicates(["grid_id","slot"],keep="last")
    before=df[POWER_CHANNELS].notna().all(axis=1); df=clean_nonnegative(df,POWER_CHANNELS)
    return df.set_index(["grid_id","slot"]), {"rows":int(len(df)),"dirty_nonnegative":int((before & ~df[POWER_CHANNELS].notna().all(axis=1)).sum())}


def load_pile(path, grids):
    cols=["grid_id","slot",*PILE_CHANNELS]
    df=pd.read_csv(path,usecols=cols,dtype={"grid_id":"string"}); df.grid_id=df.grid_id.astype(str)
    df=df[df.grid_id.isin(grids)].copy(); df.slot=pd.to_numeric(df.slot,errors="coerce").astype("Int64")
    df=df.dropna(subset=["slot"]).drop_duplicates(["grid_id","slot"],keep="last")
    before=df[PILE_CHANNELS].notna().all(axis=1); df=clean_nonnegative(df,PILE_CHANNELS)
    return df.set_index(["grid_id","slot"]), {"rows":int(len(df)),"dirty_nonnegative":int((before & ~df[PILE_CHANNELS].notna().all(axis=1)).sum())}


def load_vehicle(path, grids, chunk_size):
    cols=["start_time_15min","grid_id","vehicle_type",*VEHICLE_METRICS]; chunks=[]; bad=0
    for c in pd.read_csv(path,usecols=cols,dtype={"grid_id":"string","vehicle_type":"string"},chunksize=chunk_size):
        c.grid_id=c.grid_id.astype(str); bad += int((~c.grid_id.isin(grids)).sum())
        c=c[c.grid_id.isin(grids) & c.vehicle_type.isin(VEHICLE_TYPES)].copy()
        ts=pd.to_datetime(c.start_time_15min,errors="coerce"); c["slot"]=((ts.dt.hour*60+ts.dt.minute)//15+1).astype("Int64")
        chunks.append(c.drop(columns=["start_time_15min"]))
    if not chunks: return pd.DataFrame(), {"rows":0,"bad_grid":bad}
    df=pd.concat(chunks,ignore_index=True).dropna(subset=["slot"]).drop_duplicates(["grid_id","slot","vehicle_type"],keep="last")
    df=clean_nonnegative(df,["num_vehicle","num_vehicle_d","num_vehicle_p","num_vehicle_c"])
    df=clean_nonnegative(df,["avg_soc"],soc=True)
    keys=["grid_id","slot","vehicle_type"]
    # After key de-duplication, most groups contain one row. A vectorized
    # weighted SOC aggregation avoids a Python callback for millions of groups.
    df["_soc_w"] = df["avg_soc"].fillna(0) * df["num_vehicle"].fillna(0)
    df["_soc_n"] = df["num_vehicle"].where(df["avg_soc"].notna(), 0).fillna(0)
    agg=df.groupby(keys,sort=False).agg({"num_vehicle":"sum","num_vehicle_d":"sum","num_vehicle_p":"sum","num_vehicle_c":"sum","_soc_w":"sum","_soc_n":"sum"})
    agg["avg_soc"] = agg["_soc_w"].div(agg["_soc_n"].where(agg["_soc_n"]>0))
    agg=agg.drop(columns=["_soc_w","_soc_n"])
    return agg, {"rows":int(len(df)),"bad_grid":bad}


def vehicle_wide(agg, idx):
    out=[]
    for t in VEHICLE_TYPES:
        if len(agg) and t in agg.index.get_level_values("vehicle_type"):
            x=agg.xs(t,level="vehicle_type",drop_level=True).reindex(idx)
        else: x=pd.DataFrame(index=idx,columns=VEHICLE_METRICS)
        x.columns=[f"{t}__{m}" for m in VEHICLE_METRICS]; out.append(x)
    return pd.concat(out,axis=1).reindex(idx)


def build_day(root, date, ids, cap, chunk_size):
    idx=full_index(ids); grids=set(ids)
    pile,pm=load_pile(find_day_file(root,"pile",date,"charge_15min.csv"),grids)
    power,wm=load_power(find_day_file(root,"power",date,"power_15min.csv"),grids)
    veh,vm=load_vehicle(find_day_file(root,"vehicle",date,"vehicle_15min.csv"),grids,chunk_size)
    p= pile.reindex(idx); w=power.reindex(idx); v=vehicle_wide(veh,idx)
    # Keep raw kW magnitude for labels and features. Capacity is retained in the
    # dimension layer for downstream overload rules, not used to rewrite targets.
    w["charge_load"]=w["charge_load"].clip(lower=0)
    w["station_load"]=w["station_load"].clip(lower=0)
    w["pv_gen"]=w["pv_gen"].clip(lower=0)
    xdf=pd.concat([w[POWER_CHANNELS].add_prefix("power__"),p[PILE_CHANNELS].add_prefix("pile__"),v.add_prefix("vehicle__")],axis=1).reindex(columns=FEATURE_NAMES)
    miss=xdf.isna().to_numpy(); X=xdf.fillna(0).to_numpy(dtype=np.float32)
    # Labels are aligned across dates in main(). Keeping the observed current
    # load here lets slot 96 use next-day slot 1 when both dates belong to the
    # same split, while preventing a train target from crossing into validation.
    y=np.full(len(idx),np.nan,dtype=np.float32)
    y.reshape(len(ids),96)[:,:95]=w.charge_load.to_numpy(dtype=np.float32).reshape(len(ids),96)[:,1:]
    current_load=w.charge_load.to_numpy(dtype=np.float32)
    meta={"date":date,"rows":len(idx),"label_available":int(np.isfinite(y).sum()),"feature_missing_rate":float(miss.mean()),"group_missing_rate":{"power":float(miss[:,:3].mean()),"pile":float(miss[:,3:52].mean()),"vehicle":float(miss[:,52:].mean())},"source":{"pile":pm,"power":wm,"vehicle":vm}}
    return X,y,miss.any(axis=1),meta,current_load


def save_split(out, split, parts, ids):
    if not parts: return {"split":split,"samples":0}
    X=np.concatenate([p[0] for p in parts]); y=np.concatenate([p[1] for p in parts]); m=np.concatenate([p[2] for p in parts])
    dates=np.concatenate([np.repeat(p[3],len(p[0])) for p in parts])
    grids=np.tile(np.repeat(np.asarray(ids,dtype="U32"),96),len(parts)); slots=np.tile(np.tile(np.arange(1,97,dtype=np.int16),len(ids)),len(parts))
    keep=np.isfinite(y)
    np.savez_compressed(out/f"{split}.npz",X=X[keep],y=y[keep],grid_id=grids[keep],date=dates[keep],slot=slots[keep],missing_row=m[keep])
    return {"split":split,"samples":int(keep.sum()),"dropped_missing_label":int((~keep).sum()),"x_shape":[int(keep.sum()),int(X.shape[1])]}


def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--data-root",type=Path,required=True); ap.add_argument("--out-dir",type=Path,required=True); ap.add_argument("--dates",nargs="+",default=sorted(set().union(*SPLITS.values()))); ap.add_argument("--max-grids",type=int); ap.add_argument("--chunk-size",type=int,default=500000); a=ap.parse_args()
    a.out_dir.mkdir(parents=True,exist_ok=True); ids,cap=grid_and_capacity(a.data_root,a.max_grids); parts={k:[] for k in SPLITS}; days=[]; built={}
    for date in a.dates:
        X,y,m,meta,current=build_day(a.data_root,date,ids,cap,a.chunk_size); days.append(meta); split=next((s for s,ds in SPLITS.items() if date in ds),None)
        if split: built[date]=(split,X,y,m,current)
    # A row's label is its same-grid next 15-minute load. At midnight, carry
    # next-day slot 1 only when both sample dates are within the same split.
    ordered=sorted(built)
    for pos,date in enumerate(ordered):
        split,X,y,m,current=built[date]
        if pos+1 < len(ordered):
            next_date=ordered[pos+1]; next_split,_,_,_,next_current=built[next_date]
            consecutive=(datetime.strptime(next_date,"%Y%m%d").date()-datetime.strptime(date,"%Y%m%d").date())==timedelta(days=1)
            if split==next_split and consecutive:
                y.reshape(len(ids),96)[:,95]=next_current.reshape(len(ids),96)[:,0]
        parts[split].append((X,y,m,date))
    sm={s:save_split(a.out_dir,s,p,ids) for s,p in parts.items()}
    tr=a.out_dir/"train.npz"
    if tr.exists():
        with np.load(tr,allow_pickle=False) as z: Xt=z["X"].astype(np.float64)
        (a.out_dir/"normalization.json").write_text(json.dumps({"mean":Xt.mean(0).tolist(),"std":np.maximum(Xt.std(0),1e-6).tolist(),"fit_split":"train"},ensure_ascii=False,indent=2),encoding="utf-8")
    manifest={"schema_version":"model-input-v1","feature_count":82,"feature_names":FEATURE_NAMES,"feature_groups":{"power":3,"pile":49,"vehicle":30},"target":{"name":"charge_load_next_15min_kw","source":"power_15min.charge_load","horizon":1},"grid_count":len(ids),"grid_ids":ids,"splits":{k:sorted(v) for k,v in SPLITS.items()},"split_meta":sm,"days":days,"missing_fill":0.0,"normalization":"normalization.json","notes":["09-01 is warm-up only and excluded from splits.","Rows without next-slot labels are excluded.","Only grids with pile_cnt > 0 are modeled."]}
    (a.out_dir/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8"); print(json.dumps({"grid_count":len(ids),"splits":sm},ensure_ascii=False))

if __name__ == "__main__": main()
