"""Freeze two validation-selected models, issue a single H1 replay for the winner."""
import csv
import json
from datetime import datetime,timezone
import numpy as np
import torch
from full82_data import (HERE,RUN,CACHE,PANEL,VERSION,sha,read,save,check,check_source,
                         features,targets,info,SOURCE_SHA)
from full82_net import Full82,regions,apply_public_mask,infer,calibrate
from course82 import OUT,NAME,encode
from spatial import SpatialFusion
from demand import score

RESULT=RUN/"evaluation"
V5=HERE/"runs/p4-dws-v5/validated"


def physical_projection(p):
    """Reconcile the 12 pile-type counts without consulting any future measurement."""
    out=np.maximum(p,0.)
    out[...,56::5]=np.minimum(100.,out[...,56::5])
    a=out[...,3:51].reshape(*out.shape[:-1],12,4)
    # Keep forecast total fixed, find nearest compatible nonnegative occupied/free pair.
    t,o,f=a[...,0],a[...,1],a[...,2]
    occ=np.clip((o+t-f)/2,0,t)
    a[...,1]=occ
    a[...,2]=t-occ
    out[...,3:51]=a.reshape(*out.shape[:-1],48)
    return out


def measures(y,p,valid=None):
    mask=np.isfinite(y)&np.isfinite(p)
    if valid is not None:mask&=valid
    if not mask.any():return dict(n=0,WAPE=None,MAE=None,RMSE=None)
    a=y[mask].astype("d");d=p[mask].astype("d")-a
    den=abs(a).sum()
    return dict(n=len(a),WAPE=float(abs(d).sum()/den) if den>0 else None,
                MAE=float(abs(d).mean()),RMSE=float(np.sqrt((d*d).mean())))


def compare_load(y,p,ref,base,allowed):
    y=np.where(allowed,y,np.nan)
    return {n:score(y,a) for n,a in (("candidate",p),("v5",ref),("baseline",base))}


def check_weights(folder,stats):
    sel=read(folder/"selected.json")
    check(sel["test_day_opened"] is False and sha(folder/"best.pt")==sel["sha256"],"checkpoint changed")
    cfg=read(folder/"config.json")
    check(cfg["data_sha"]==sha(RUN/"data.json"),"training data reference mismatch")
    for file,h in {**stats["hashes"],**cfg["hashes"]}.items():
        check(sha(HERE/file)==h,file)
    if folder==OUT:check(sha(OUT/"stats.json")==cfg["stats_sha"],"stats changed")
    check(sel["metrics"]["n"]==914987,"validation keys changed")
    m=sel["metrics"]
    check(abs(sel["objective"]-(m["WAPE"]+.012*m["RMSE"]+.2*m["city_WAPE"]))<1e-9,"objective mismatch")
    return sel


def restore(folder,stats,device="cuda"):
    sel=check_weights(folder,stats)
    ck=torch.load(folder/"best.pt",weights_only=True,map_location="cpu")
    check(ck["ids"]==info()["ids"] and ck["epoch"]==sel["epoch"],"grid or epoch mismatch")
    check(ck["cfg"]==read(folder/"config.json"),"config mismatch")
    if folder==RUN:
        check(ck["channels"]==info()["channels"],"channels")
        net=Full82(stats)
    else:
        check(ck["cfg"]["channels"]==info()["channels"],"channels")
        net=SpatialFusion(regions(),230,dim=512,depth=24)
    net.load_state_dict(ck["state"])
    check(len(net.blocks)==24 and [i+1 for i,b in enumerate(net.blocks) if b.expert]==[5,11,17,23],"MoE layout")
    return net.to(device).eval(),sel,ck["trained_at"]


@torch.no_grad()
def issue(net,folder,sel,x,available,city,day):
    if folder==RUN:
        pred=infer(net,x)
    else:
        stats=read(OUT/"stats.json")
        u,base=encode(x,available,day,stats)
        seq=[]
        for k in range(0,len(u),8):
            z=torch.tensor(u[k:k+8],device="cuda")
            with torch.autocast("cuda",dtype=torch.bfloat16):
                p,_=net(z.transpose(1,2).contiguous().transpose(1,2))
            seq.append(p.cpu().numpy())
        pred=np.concatenate(seq)*np.asarray(stats["sd"],"f")
        pred[...,:3]+=base
        pred[...,3:]+=np.asarray(stats["mean"][3:],"f")
        pred=pred.clip(0)
    pred[...,0]=calibrate(pred[...,0],city,sel["blend"],sel["power"])
    pred=physical_projection(pred)
    check(pred.shape==x.shape[:2]+(82,) and np.isfinite(pred).all() and pred.min()>=0,"invalid prediction")
    return pred


def calibration_check(net,folder,sel):
    pred=[];obs=[];available=[]
    for d in (5,6):
        x=np.load(CACHE/f"x{d}.npy",mmap_mode="r")
        y=np.load(CACHE/f"y{d}.npy",mmap_mode="r")
        with np.load(CACHE/f"meta{d}.npz") as m:
            mask=m["input_available"]
            p=issue(net,folder,sel,x,mask,m["city"],d)
        pred.append(p[...,0].copy())
        obs.append(y[...,0].copy())
        available.append(mask[...,0].copy())
        del x,y,p,mask
    obs=np.concatenate(obs);pred=np.concatenate(pred)
    available=np.concatenate(available)&np.isfinite(obs)
    m=score(obs,pred)
    check(abs(m["WAPE"]-sel["metrics"]["WAPE"])<.001,"validation reload drift")
    return dict(reloaded=m,n_public=int(available.sum()),public_residual_quantiles=np.quantile(
                (obs-pred)[available],[.05,.95]).tolist())


def evaluate():
    check(not (RESULT/"metrics.json").exists(),"already evaluated, do not retune on test")
    stats=read(RUN/"data.json")
    check(sha(CACHE/"train_profile.npy")==stats["profile_sha256"],"baseline changed")
    choices={f:check_weights(f,stats) for f in [RUN,OUT]}
    best=min(choices,key=lambda f:choices[f]["objective"])
    selection=dict(rule="minimum validation WAPE + .012 RMSE + .2 city_WAPE, on 914987 common targets",
        validation_only=True,winner=choices[best]["version"],candidates=list(choices.values()))
    RESULT.mkdir(exist_ok=True)
    frozen=RESULT/"selection.json"
    if frozen.exists():check(read(frozen)==selection,"selection changed after freeze")
    else:save(frozen,selection)
    print("LOCKED",selection["winner"],flush=True)
    torch.set_float32_matmul_precision("high")
    net,sel,trained_at=restore(best,stats)
    reloaded=calibration_check(net,best,sel)
    check_source(True)
    x,city,lag=features(7)
    available=np.isfinite(lag)
    pred=issue(net,best,sel,x,available,city,7)
    public=apply_public_mask(pred,lag)
    check(np.array_equal(np.isfinite(public),available),"missing output semantics")
    check(np.max(abs(pred[...,3:51:4]-pred[...,4:51:4]-pred[...,5:51:4]))<.001,"pile arithmetic")
    check(np.nanmax(public[...,56::5])<=100,"SOC bound")
    lo,hi=[np.maximum(0,public[...,0]+q) for q in sel["public_grid"]]
    # Save predictions before opening the target frame for scoring.
    np.save(RESULT/"audit_dense.npy",pred)
    np.savez_compressed(RESULT/"public_82.npz",grid_id=np.array(info()["ids"]),channels=np.array(info()["channels"]),
                        input_time_idx=np.arange(575,671),target_time_idx=np.arange(576,672),
                        forecast=public,available=available,lower_kw=lo,upper_kw=hi)
    del x,lag
    actual=targets(7)
    ref_report=read(V5/"metrics.json")
    check(sha(V5/"forecast.npz")==ref_report["arrays"]["forecast.npz"],"v5 archive changed")
    with np.load(V5/"forecast.npz") as f:
        check(np.array_equal(f["grid_id"],info()["ids"]),"grid mismatch")
        check(np.array_equal(f["actual"],actual[...,0],equal_nan=True),"v5 scoring key drift")
        base=f["baseline"];v5=f["pred"]
    profile=np.load(CACHE/"train_profile.npy",mmap_mode="r")
    check(np.allclose(profile[...,0],base,rtol=1e-5,atol=1e-5),"training baseline mismatch")
    y=actual[...,0]
    avail=available[...,0]
    slot=np.arange(1,97)[:,None]
    fault=(slot>=69)&(slot<=80)
    masks=dict(full=np.ones_like(avail),strict=slot>1,public=avail,public_strict=avail&(slot>1),
               fault=fault,outside_fault=~fault)
    comparisons={name:compare_load(y,pred[...,0],v5,base,mask) for name,mask in masks.items()}
    check(comparisons["full"]["candidate"]["n"]==451070 and comparisons["strict"]["candidate"]["n"]==446268,
          "test population")
    scored=avail&np.isfinite(y)
    rows=[]
    for j,name in enumerate(info()["channels"]):
        row=dict(index=j,channel=name,side="power" if j<3 else "pile" if j<52 else "vehicle",
                 train_observed=stats["y_train_counts"][j],available=int(available[...,j].sum()),
                 test_observed=int(np.isfinite(actual[...,j]).sum()))
        for label,p in [("model",public[...,j]),("baseline",profile[...,j])]:
            row.update({label+"_"+k:v for k,v in measures(actual[...,j],p,available[...,j]).items()})
        check(row["model_n"]==row["baseline_n"] and row["model_n"]>0,name)
        rows.append(row)
    with (RESULT/"channel_metrics.csv").open("w",newline="",encoding="utf-8-sig") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    report=dict(version=sel["version"],checkpoint_sha256=sel["sha256"],dataset_manifest_sha256=SOURCE_SHA,
        trained_at=trained_at,evaluated_at=datetime.now(timezone.utc).isoformat(),source="cpw_dws.dws_model_82",
        shape=list(public.shape),output_layout="[target_slot,grid,channel], pre_len=1",
        sample_replay="2026-09-07 historical rolling H1, not a blind holdout",
        missing="forecast channel masked on missing or dirty input; exclude missing or dirty target from scoring",
        channel_map="feature_contract.json",physical_constraints="nonnegative, SOC <=100, pile occupancy+free=total",
        comparisons=comparisons,validation_reload=reloaded,
        predicted_public=int(avail.sum()),null_public=int((~avail).sum()),public_grid_band=sel["public_grid"],
        public_interval_coverage=float(((y>=lo)&(y<=hi))[scored].mean()),
        evaluation_source_sha256=sha(HERE/"evaluate_full82.py"),
        files={f:sha(RESULT/f) for f in ("selection.json","audit_dense.npy","public_82.npz","channel_metrics.csv")})
    save(RESULT/"metrics.json",report)
    print(json.dumps(report,allow_nan=False),flush=True)


if __name__=="__main__":evaluate()
