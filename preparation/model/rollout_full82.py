"""Step 17.8: frozen full82 rollouts. Arrays indexed by [lead-1, target_slot-1, grid]."""
from datetime import datetime, timezone
import numpy as np
import torch
import demand
import swin5
from full82_data import RUN, HERE, PANEL, SOURCE_SHA, VERSION, check_source, info, read, save, sha, check
from evaluate_full82 import RESULT, V5, issue, restore, measures
import dws_release as v5

DEST=RUN/"rollout-17.8"


def charging(frame):
    # Same semantics as DWS: sum reported types only. Preserve wholly absent vehicle side.
    a=frame[...,55::5]
    return np.where(np.isfinite(a).any(-1),np.nansum(a,axis=-1),np.nan)


def roll(net,sel,hist,city,first):
    # Each row is a distinct origin. No access to day-7 observations during recursion.
    p=first
    for j in range(4):
        yield j,p
        if j<3:
            lag=p[:-1]
            x=swin5.assemble(hist[j+1:],lag)
            mask=np.isfinite(lag)
            nxt=issue(net,RUN,sel,x,mask,city[j+1:],7)
            p=np.where(mask,nxt,np.nan)
            del lag,x,nxt,mask


def classification(y,p,limit,subset=None):
    valid=np.isfinite(y)
    if subset is not None:valid &= subset
    known=valid & np.isfinite(p)
    a=valid & (y>limit)
    b=known & (p>limit)
    tp=int((a&b).sum())
    pos=int((a&known).sum())
    return dict(valid_actual=int(valid.sum()),paired=int(known.sum()),missing_prediction=int((valid&~known).sum()),
        observed_all=int(a.sum()),observed_paired=pos,predicted_paired=int(b.sum()),hits=tp,
        false_positive=int(b.sum())-tp,false_negative_paired=pos-tp,
        precision=tp/int(b.sum()) if b.any() else None,recall=tp/pos if pos else None,
        recall_including_missing=tp/int(a.sum()) if a.any() else None)


def evaluate(load,cars,cap,piles):
    v=v5.report()
    for f,h in v["arrays"].items():check(sha(V5/f)==h,f)
    with np.load(V5/"forecast.npz") as f:
        check(f["grid_id"].tolist()==info()["ids"] and np.array_equal(f["piles"],piles)
              and np.array_equal(f["capacity"],cap),"grid layout")
        kw,veh=f["actual"],f["actual_cars"]
    with np.load(V5/"warnings.npz") as f: oldkw,oldveh=f["load"],f["cars"]
    report=[]
    for j in range(4):
        a,b=load[j,j:],cars[j,j:]
        ok=np.isfinite(a)&np.isfinite(b)
        over=a>.9*cap
        waiting=b>.8*piles
        row=dict(lead=j+1,minutes=15*(j+1),in_day=int(a.size),out_of_day=5000*j,
            complete=int(ok.sum()),missing_either=int((~ok).sum()),missing_load=int(np.isnan(a).sum()),
            missing_cars=int(np.isnan(b).sum()),normal=int((ok&~over&~waiting).sum()),
            overload=int(over.sum()),queue=int(waiting.sum()),both=int((over&waiting).sum()),
            alerts=int((over|waiting).sum()),unknown_without_hit=int((~ok&~over&~waiting).sum()))
        for key,y,p,ref,limit in [("load",kw[j:],a,oldkw[j,j:],.9*cap),
                                  ("vehicles",veh[j:],b,oldveh[j,j:],.8*piles)]:
            valid=np.isfinite(p)
            row[key]=dict(candidate=measures(y,p),v5_common=measures(y,ref,valid),
                event=classification(y,p,limit),v5_common_event=classification(y,ref,limit,valid),
                v5_all_event=classification(y,ref,limit))
        check(row["normal"]+row["alerts"]+row["unknown_without_hit"]==row["in_day"],"classification")
        report.append(row)
    return report


def main():
    check(not DEST.exists(),"refuse to replace existing rollout")
    check_source(True)
    m=read(RESULT/"metrics.json")
    verify=read(RESULT/"verified.json")
    check(verify["passed"] and m["version"]==VERSION and m["dataset_manifest_sha256"]==SOURCE_SHA,"release mismatch")
    check(sha(RESULT/"public_82.npz")==m["files"]["public_82.npz"],"H1 archive")
    check(sha(HERE/"evaluate_full82.py")==m["evaluation_source_sha256"],"decoder changed")
    check(sha(HERE/"runs/swin-v5/best.pt")==v5.WEIGHT_SHA,"v5 changed")
    torch.set_float32_matmul_precision("high")
    net,sel,trained=restore(RUN,read(RUN/"data.json"))
    check(sel["sha256"]==verify["checkpoint_hash"]==m["checkpoint_sha256"],"weight")
    demand.DATA=swin5.DATA=PANEL
    hist,city=swin5.history(7)
    with np.load(RESULT/"public_82.npz",allow_pickle=False) as f:
        first=f["forecast"]
        lower=f["lower_kw"];upper=f["upper_kw"]
        check(f["grid_id"].tolist()==info()["ids"] and f["channels"].tolist()==info()["channels"],"channels")
        check(np.array_equal(f["input_time_idx"],np.arange(575,671)),"origins")
    cap=np.array(info()["capacity"],dtype="d");piles=np.array(info()["pile_count"],dtype="i4")
    check((cap>0).all() and (piles>0).all(),"denominator")
    load=np.full((4,96,5000),np.nan,dtype="f")
    cars=np.full_like(load,np.nan)
    types=np.zeros(load.shape,dtype="u1")
    for j,p in roll(net,sel,hist,city,first):
        check(np.array_equal(np.isfinite(p),np.isfinite(first[:96-j])),"future availability entered rollout")
        check(not np.isinf(p).any() and np.nanmin(p)>=0,"negative or infinite")
        load[j,j:]=p[...,0]
        cars[j,j:]=charging(p)
        types[j,j:]=np.isfinite(p[...,55::5]).sum(-1)
        print("finished lead",j+1,"load present",int(np.isfinite(load[j]).sum()),flush=True)
    report=evaluate(load,cars,cap,piles)
    DEST.mkdir()
    f=DEST/"four_steps.npz"
    np.savez_compressed(f,load=load,cars=cars,reported_types=types,capacity=cap,piles=piles,
        grid_id=np.asarray(info()["ids"]),lower=lower,upper=upper)
    r=dict(model_version=VERSION,scenario=True,trained_at=trained,generated_at=datetime.now(timezone.utc).isoformat(),
        input_schema="cpw-dws-inference-v1",source="cpw_dws.dws_model_82",dataset_id=v5.DATASET,
        dataset_sha256=SOURCE_SHA,weight_sha256=sel["sha256"],h1_sha256=m["files"]["public_82.npz"],
        archive_sha256=sha(f),generator_sha256=sha(HERE/"rollout_full82.py"),
        reference_release=v5.RELEASE,release_id="full82-20260907-"+sha(f)[:16],
        date="2026-09-07",leads=report,interval_h1=sel["public_grid"],
        method="H1 frozen masked full82; H2-H4 recursive 82 channels with original input mask and prior days only",
        rules=dict(overload=.9,queue=.8,operator=">"))
    save(DEST/"manifest.json",r)
    print("MANIFEST",sha(DEST/"manifest.json"),r["release_id"])
    for item in report:print(item["lead"],item["alerts"],item["load"]["event"],item["vehicles"]["event"])


if __name__=="__main__":main()
