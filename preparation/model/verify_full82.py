"""Read-only verification of frozen H1 forecasts. No training, service or warehouse writes."""
from pathlib import Path
import json
import csv
import numpy as np
import polars as pl
from full82_data import HERE,RUN,CACHE,SOURCE_SHA,PANEL,read,save,sha,check,info,targets
from evaluate_full82 import RESULT,V5,OUT,measures
from dws_release import WEIGHT_SHA,MANIFEST_SHA

def verify():
    r=read(RESULT/"metrics.json")
    check(r["evaluation_source_sha256"]==sha(HERE/"evaluate_full82.py"),"evaluation implementation changed")
    for f,h in r["files"].items():check(sha(RESULT/f)==h,f)
    selection=read(RESULT/"selection.json")
    check(selection["winner"]==min(selection["candidates"],key=lambda x:x["objective"])["version"],"selection")
    check(selection["winner"]==r["version"],"wrong winner")
    check(sha(HERE/"runs/swin-v5/best.pt")==WEIGHT_SHA and sha(V5/"stage_manifest.json")==MANIFEST_SHA,"v5 changed")
    old=read(V5/"metrics.json")
    for key,digest in old["sources"].items():check(sha(HERE/key)==digest,key)
    mask=np.empty((96,5000,82),dtype=bool)
    for d,sl,dst in [(6,slice(-1,None),slice(0,1)),(7,slice(0,-1),slice(1,None))]:
        a=np.load(PANEL/f"2026090{d}.npy",mmap_mode="r")[sl]
        bad=np.load(PANEL/f"2026090{d}-dirty.npy")[sl]
        mask[dst]=np.isfinite(a)&~bad[...,None]
    dense=np.load(RESULT/"audit_dense.npy",mmap_mode="r")
    with np.load(RESULT/"public_82.npz",allow_pickle=False) as a:
        p=a["forecast"]
        check(np.array_equal(a["channels"],info()["channels"]),"channel order")
        check(np.array_equal(a["grid_id"],info()["ids"]),"grid order")
        check(np.array_equal(a["input_time_idx"]+1,a["target_time_idx"]),"H1")
        check(np.array_equal(a["target_time_idx"],np.arange(576,672)),"time coverage")
        check(np.array_equal(a["available"],mask),"mask provenance")
        check(np.array_equal(np.isfinite(p),mask) and not np.isinf(p).any(),"NaN encoding")
        check(np.array_equal(p[mask],dense[mask]),"public/dense")
        for q,name in zip(r["public_grid_band"],["lower_kw","upper_kw"]):
            check(np.allclose(a[name],np.maximum(0,p[...,0]+q),equal_nan=True),"interval")
    check(p.shape==(96,5000,82) and np.nanmin(p)>=0,"forecast")
    check(np.nanmax(p[...,56::5])<=100,"SOC")
    error=np.nanmax(abs(p[...,3:51:4]-p[...,4:51:4]-p[...,5:51:4]))
    check(error<.001,"pile count conservation")
    actual=targets(7)
    rows=list(csv.DictReader((RESULT/"channel_metrics.csv").open(encoding="utf-8-sig")))
    check(len(rows)==82,"metric rows")
    for j,row in enumerate(rows):
        check(row["channel"]==info()["channels"][j],"label")
        valid=np.isfinite(actual[...,j])&np.isfinite(p[...,j])
        check(int(valid.sum())==int(row["model_n"]),"denominator")
        err=(p[...,j][valid].astype("d")-actual[...,j][valid])
        check(abs(np.mean(abs(err))-float(row["model_MAE"]))<1e-8,"channel MAE")
        check(abs(np.sqrt(np.mean(err**2))-float(row["model_RMSE"]))<1e-8,"channel RMSE")
    with np.load(V5/"forecast.npz",allow_pickle=False) as f:
        for name,allowed in [("full",np.ones((96,5000),bool)),("public",mask[...,0])]:
            for key,pred in [("candidate",dense[...,0]),("baseline",f["baseline"]),("v5",f["pred"])]:
                m=measures(actual[...,0],pred,allowed)
                for k,v in m.items():
                    check(abs(v-r["comparisons"][name][key][k])<1e-7,"metric "+name+" "+key+" "+k)
    # Columnar export is isolated from all live API and ADS paths. NaN becomes a real Parquet NULL.
    export=RESULT/"replay_82.parquet"
    fields=info()["channels"]
    data=dict(grid_id=np.tile(np.array(info()["ids"]),96),
              data_date=np.repeat("2026-09-07",480000),slot=np.repeat(np.arange(1,97,dtype="i2"),5000),
              time_idx=np.repeat(np.arange(576,672,dtype="i2"),5000),
              input_time_idx=np.repeat(np.arange(575,671,dtype="i2"),5000))
    for j,key in enumerate(fields):
        data[key]=pl.Series(key,p[...,j].reshape(-1),nan_to_null=True)
    table=pl.DataFrame(data).with_columns(pl.lit(1,dtype=pl.Int8).alias("horizon"),
        pl.lit(r["version"]).alias("model_version"),pl.lit(False).alias("placeholder"))
    check(table.height==480000 and table.select("grid_id","time_idx").n_unique()==480000,"duplicate")
    table.write_parquet(export,compression="zstd")
    del table,data
    back=pl.read_parquet(export)
    check(back.height==480000 and back.columns[5:87]==fields,"parquet order")
    for j,key in enumerate(fields):
        check(back[key].null_count()==int((~mask[...,j]).sum()),"parquet missing")
        check(np.array_equal(back[key].to_numpy(),p[...,j].reshape(-1),equal_nan=True),"parquet value")
    digest=dict(passed=True,model=r["version"],v5_unchanged=True,shape=list(p.shape),
        scoring_rows=r["comparisons"]["full"]["candidate"]["n"],strict_rows=r["comparisons"]["strict"]["candidate"]["n"],
        issued_kw=int(mask[...,0].sum()),null_kw=int((~mask[...,0]).sum()),
        all_channels_checked=82,all_channels_nulls=int((~mask).sum()),parquet_rows=back.height,
        unique_grid_target_keys=480000,pile_max_abs_error=float(error),soc_max=float(np.nanmax(p[...,56::5])),
        artifact_sha256=sha(export),checkpoint_hash=r["checkpoint_sha256"],dataset_sha256=SOURCE_SHA,
        examples=[dict(grid_id=info()["ids"][i],slot=k+1,charge_load_kw=float(p[k,i,0]),
            pv_gen_kw=float(p[k,i,1]),station_load_kw=float(p[k,i,2])) for k in [3,71,92]
            for i in [int(np.flatnonzero(mask[k,:,:3].all(1))[0])]])
    save(RESULT/"verified.json",digest)
    print(json.dumps(digest,ensure_ascii=False))

if __name__=="__main__":verify()
