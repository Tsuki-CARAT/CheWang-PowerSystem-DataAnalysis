"""Train full82 from scratch; no test-day feature or target access."""
import os,time,json
from datetime import datetime,timezone
import numpy as np
import torch
from full82_data import RUN,CACHE,VERSION,SEED,HERE,sha,check,read,save,check_source
from full82_net import Full82,objective,calibrate,infer
from demand import score


def log(**d):
    line=json.dumps(d,allow_nan=False)
    print(line,flush=True)
    with (RUN/"progress.jsonl").open("a",encoding="utf-8") as f:print(line,file=f)


def load_data(stats):
    x=torch.empty(478,5000,230,device="cuda")
    y=torch.empty(478,5000,82,device="cuda")
    city=[];j=0
    for d in range(2,7):
        a=np.load(CACHE/f"x{d}.npy",mmap_mode="r")
        b=np.load(CACHE/f"y{d}.npy",mmap_mode="r")
        for i in range(0,len(a),8):
            sl=slice(i,min(len(a),i+8))
            x[j+i:j+i+len(a[sl])]=torch.tensor(a[sl],device="cuda")
            y[j+i:j+i+len(a[sl])]=torch.tensor(b[sl],device="cuda")
        if d>4:
            with np.load(CACHE/f"meta{d}.npz") as data:city.append(data["city"])
        j+=len(a)
    check(j==478 and int(y[:287,:,0].isfinite().sum())==1376133 and
          int(y[287:,:,0].isfinite().sum())==914987,"training split mismatch")
    return x,y,np.vstack(city)


def validate(net,x,y,city):
    net.eval()
    pred=[];loss=0.
    with torch.no_grad():
        for k in range(0,len(x),8):
            sl=slice(k,k+8)
            with torch.autocast("cuda",dtype=torch.bfloat16):
                raw,aux=net(x[sl])
            loss+=objective(raw,y[sl],aux,net.y_log_sd)*len(x[sl])
            pred.append(net.physical(raw)[...,0])
    p=torch.cat(pred).cpu().numpy()
    metric=score(y[...,0].cpu().numpy(),calibrate(p,city,1.,1.))
    return metric,float(loss)/len(x),p


def main():
    check(not (RUN/"config.json").exists(),"will not overwrite a previous run")
    stats=read(RUN/"data.json")
    check_source(False)
    for name,h in stats["hashes"].items():check(sha(HERE/name)==h,name)
    for name,h in stats["files"].items():check(sha(CACHE/name)==h,name)
    torch.manual_seed(SEED)
    torch.set_float32_matmul_precision("high")
    check(torch.cuda.is_bf16_supported(),"BF16 required")
    net=Full82(stats).cuda()
    cfg=dict(model_version=VERSION,seed=SEED,initialization="from scratch",train=[2,3,4],val=[5,6],test=[7],
        input_width=230,output=82,horizon=1,depth=24,dim=512,window=8,heads=4,
        moe=[5,11,17,23],experts=4,top_k=2,drop_path=.2,warm=17,epochs=22,patience=9,batch=8,
        criterion="validation WAPE + .012 RMSE + .2 city_WAPE + .002 complete loss",
        calibration="choose by validation WAPE + .012 RMSE + .2 city_WAPE after checkpoint selection",
        torch=str(torch.__version__),device=torch.cuda.get_device_name(),params=sum(p.numel() for p in net.parameters()),
        data_sha=sha(RUN/"data.json"),hashes={f:sha(HERE/f) for f in ("train_full82.py","full82_net.py")})
    save(RUN/"config.json",cfg)
    x,y,city=load_data(stats)
    log(stage="loaded",parameters=cfg["params"],device=cfg["device"],train_frames=287,val_frames=191)
    local=[p for n,p in net.named_parameters() if n.split(".")[0] in ("local","hidden","head","extra","persistence")]
    spatial=[p for p in net.parameters() if all(p is not q for q in local)]
    opt=torch.optim.AdamW(local,lr=.003,weight_decay=.01,fused=True)
    sched=torch.optim.lr_scheduler.CosineAnnealingLR(opt,cfg["warm"],eta_min=.0002)
    fx=x[:287].flatten(0,1);fy=y[:287].flatten(0,1)
    valid=fy.isfinite().any(1).nonzero().flatten()
    for e in range(cfg["warm"]):
        net.train()
        for ix in valid[torch.randperm(len(valid),device="cuda")].split(8192):
            opt.zero_grad(set_to_none=True)
            raw,aux=net(fx[ix],warm=True)
            objective(raw,fy[ix],aux,net.y_log_sd).backward()
            torch.nn.utils.clip_grad_norm_(local,5.,error_if_nonfinite=True)
            opt.step()
        sched.step()
        if e in (0,7,16):
            log(warm_epoch=e+1,loss=float(objective(raw.detach(),fy[ix],aux.detach(),net.y_log_sd)))
    opt=torch.optim.AdamW([dict(params=local,lr=.00042),dict(params=spatial,lr=.000095)],weight_decay=.01,fused=True)
    sched=torch.optim.lr_scheduler.CosineAnnealingLR(opt,cfg["epochs"],eta_min=.000009)
    best=float("inf");epoch=0
    for e in range(1,cfg["epochs"]+1):
        net.train();start=time.monotonic();total=0.
        for step,ix in enumerate(torch.randperm(287,device="cuda").split(cfg["batch"])):
            opt.zero_grad(set_to_none=True)
            with torch.autocast("cuda",dtype=torch.bfloat16):
                raw,aux=net(x[ix])
            loss=objective(raw,y[ix],aux,net.y_log_sd)
            loss.backward()
            if e==1 and step==0:
                routers=[float(b.ff.router.weight.grad.norm()) for b in net.blocks if b.expert]
                log(grad_attention=float(net.blocks[0].qkv.weight.grad.norm()),grad_routers=routers,
                    channels_with_nonzero_gradient=int((net.head.weight.grad.norm(dim=1)>0).sum()))
                check(min(routers)>0 and len(routers)==4,"inactive router")
            torch.nn.utils.clip_grad_norm_(net.parameters(),2.,error_if_nonfinite=True)
            opt.step();total+=loss.detach()*len(ix)
        sched.step()
        m,vl,p=validate(net,x[287:],y[287:],city)
        rank=m["WAPE"]+.012*m["RMSE"]+.2*m["city_WAPE"]+.002*vl
        if rank<best-1e-6:
            best=rank;epoch=e
            torch.save(dict(state=net.state_dict(),version=VERSION,epoch=e,
                cfg=cfg,trained_at=datetime.now(timezone.utc).isoformat(),
                ids=stats["ids"],channels=stats["channels"]),RUN/"saving.tmp")
            os.replace(RUN/"saving.tmp",RUN/"best.pt")
        log(epoch=e,loss=float(total)/287,validation=m,validation_loss=vl,best=epoch,
            seconds=round(time.monotonic()-start,2),peak_mb=int(torch.cuda.max_memory_allocated()/2**20))
        if e-epoch>=cfg["patience"]:break
    ck=torch.load(RUN/"best.pt",weights_only=True,map_location="cpu")
    net.load_state_dict(ck["state"])
    _,_,p=validate(net,x[287:],y[287:],city)
    obs=y[287:,:,0].cpu().numpy()
    choices=[]
    for blend in [0,.35,.6,.8,.9,1.0]:
        for power in [.65,.85,1.,1.15,1.3,1.5]:
            val=calibrate(p,city,blend,power)
            m=score(obs,val)
            choices.append(dict(blend=blend,power=power,metrics=m,
                objective=m["WAPE"]+.012*m["RMSE"]+.2*m["city_WAPE"]))
    choices.sort(key=lambda d:d["objective"])
    save(RUN/"validation.json",choices)
    pick=choices[0].copy()
    val=calibrate(p,city,pick["blend"],pick["power"])
    residual=obs-val
    lag_good=np.concatenate([np.load(CACHE/f"meta{d}.npz")["input_available"][:,:,0] for d in [5,6]])
    mask=np.isfinite(obs)&lag_good
    pick.update(epoch=epoch,version=VERSION,sha256=sha(RUN/"best.pt"),validation_count=int(mask.sum()),
        public_metrics=score(np.where(mask,obs,np.nan),val),
        grid=np.nanquantile(residual,[.05,.95]).tolist(),
        public_grid=np.quantile(residual[mask],[.05,.95]).tolist(),
        validation_days=[5,6],test_day_opened=False)
    save(RUN/"selected.json",pick)
    log(stage="selected",selection=pick)


if __name__=="__main__":main()
