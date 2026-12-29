"""PPT 24-27 DWS reference. Single GPU, no deployment or test access during training."""
import os,time,json
from datetime import datetime, timezone
import torch
import numpy as np
from scipy import sparse
from full82_data import HERE,RUN,CACHE,SEED,check,sha,save,read,info,check_source,STARTS
from full82_net import regions,calibrate
from spatial import SpatialFusion
from demand import score

OUT=RUN/"course"
NAME="cpw-course82-v1"

def log(**values):
    line=json.dumps(values,allow_nan=False)
    print(line,flush=True)
    with (OUT/"progress.jsonl").open("a") as f:print(line,file=f)


def stats_fit():
    n=np.zeros(82,dtype="i8");s=np.zeros(82);sq=np.zeros(82)
    for d in (2,3,4):
        y=np.load(CACHE/f"y{d}.npy",mmap_mode="r")
        for i in range(0,len(y),6):
            a=y[i:i+6].astype("d")
            n+=np.isfinite(a).sum((0,1))
            v=np.nan_to_num(a)
            s+=v.sum((0,1));sq+=np.square(v).sum((0,1))
    mean=s/n
    sd=np.sqrt(np.maximum(0,sq/n-mean**2))
    sd[sd<.001]=1.
    return dict(mean=mean.tolist(),sd=sd.tolist(),n=n.tolist(),days=[2,3,4])


def encode(a,available,d,stats,raw_disk=None):
    mu=np.array(stats["mean"],"f");sd=np.array(stats["sd"],"f")
    lag=np.expm1(a[...,:82])
    if raw_disk is not None:
        # CSR stores raw pile values, observation bits are retained separately.
        path=raw_disk/f"pile{d}.npz"
        pile=sparse.csr_matrix(lag[...,3:52].reshape(-1,49))
        sparse.save_npz(path,pile,compressed=False)
        lag[...,3:52]=sparse.load_npz(path).toarray().reshape(len(a),5000,49)
    base=np.where(available[...,:3],lag[...,:3],mu[:3])
    # x 83+24 is causal same-slot load mean from completed days in demand.build.
    base[...,0]=np.expm1(a[...,107])*(.82 if d in (5,6) else 1.)
    x=np.empty_like(a)
    x[...,:82]=np.where(available,(lag-mu)/sd,0.)
    x[...,82:]=(a[...,82:]-np.asarray(stats["hx"],"f"))/np.asarray(stats["hs"],"f")
    return x.clip(-10,10),base


def data(stats):
    x=torch.empty(478,230,5000,device="cuda")
    y=torch.empty(478,82,5000,device="cuda")
    starts=[];cities=[];j=0
    m=np.array(stats["mean"],"f");sd=np.array(stats["sd"],"f")
    for d in range(2,7):
        a=np.load(CACHE/f"x{d}.npy",mmap_mode="r")
        target=np.load(CACHE/f"y{d}.npy",mmap_mode="r")
        with np.load(CACHE/f"meta{d}.npz") as z:
            available=z["input_available"]
            if d>4:cities.append(z["city"])
        u,b=encode(a,available,d,stats,OUT)
        t=(target-m)/sd
        t[...,:3]=(target[...,:3]-b)/sd[:3]
        for k in range(0,len(a),8):
            end=min(len(a),k+8)
            x[j+k:j+end]=torch.tensor(u[k:end].transpose(0,2,1),device="cuda")
            y[j+k:j+end]=torch.tensor(t[k:end].transpose(0,2,1),device="cuda")
        if d>4:starts.append(b[...,0].copy())
        j+=len(a);del u,t,b
    check(j==478 and int(y[:287,0].isfinite().sum())==1376133,"training keys")
    return x,y,np.concatenate(starts),np.vstack(cities)


def loss_fn(pred,y,aux):
    valid=y.isfinite()
    se=(pred-y.nan_to_num()).square()*valid
    def domain(a,b):
        return se[...,a:b].sum()/valid[...,a:b].sum().clamp_min(1)
    return domain(0,1)+.1*domain(1,3)+.1*domain(3,52)+.1*domain(52,82)+.01*aux


@torch.no_grad()
def validate(net,x,y,base,sd):
    net.eval();total=0.;raw=[]
    for k in range(287,478,8):
        with torch.autocast("cuda",dtype=torch.bfloat16):
            p,aux=net(x[k:k+8].transpose(1,2))
        total+=loss_fn(p,y[k:k+8].transpose(1,2),aux)*len(p)
        raw.append(p[...,0])
    pred=(torch.cat(raw).cpu().numpy()*sd+base).clip(0)
    obs=base+y[287:,0].cpu().numpy()*sd
    return float(total)/191,obs,pred


def train():
    OUT.mkdir(exist_ok=False)
    check_source(False)
    ref=read(RUN/"data.json")
    for name,h in ref["files"].items():check(sha(CACHE/name)==h,name)
    stats=stats_fit()
    stats.update(hx=ref["x_mean"][82:],hs=ref["x_sd"][82:])
    save(OUT/"stats.json",stats)
    torch.manual_seed(SEED)
    torch.set_float32_matmul_precision("high")
    net=SpatialFusion(regions(),230,dim=512,depth=24).cuda()
    cfg=dict(name=NAME,seed=SEED,epochs=100,patience=10,min_delta=1e-6,batch=2,grad_accum=2,
        optimizer="Adam",lr=.001,loss="masked MSE load + .1 other power + .1 pile + .1 vehicle + .01 MoE",
        channels=ref["channels"],params=sum(p.numel() for p in net.parameters()),
        device=torch.cuda.get_device_name(),torch=str(torch.__version__),
        hashes={n:sha(HERE/n) for n in ("course82.py","full82_data.py","full82_net.py","network.py","spatial.py","demand.py","swin5.py")},
        train=[2,3,4],val=[5,6],test=[7],data_sha=sha(RUN/"data.json"),stats_sha=sha(OUT/"stats.json"),
        channel_order="feature_contract.json: charge_load, pv_gen, station_load, 49 pile, 30 vehicle",
        selection="best validation loss; compare both frozen candidates by validation WAPE + .012 RMSE + .2 city_WAPE")
    save(OUT/"config.json",cfg)
    x,y,b,city=data(stats);sd=stats["sd"][0]
    opt=torch.optim.Adam(net.parameters(),lr=.001,fused=True)
    best=float("inf");be=0
    log(stage="loaded",parameters=cfg["params"])
    for e in range(1,101):
        start=time.monotonic();net.train();total=0.
        order=torch.randperm(287,device="cuda")
        for k in range(0,287,4):
            group=order[k:k+4]
            opt.zero_grad(set_to_none=True)
            for ix in group.split(2):
                with torch.autocast("cuda",dtype=torch.bfloat16):
                    pred,aux=net(x[ix].transpose(1,2))
                loss=loss_fn(pred,y[ix].transpose(1,2),aux)
                (loss*(len(ix)/len(group))).backward()
                total+=loss.detach()*len(ix)
            if e==1 and k==0:
                routers=[b.ff.router.weight.grad.norm().item() for b in net.blocks if b.expert]
                log(router_grad=routers,attention_grad=net.blocks[0].qkv.weight.grad.norm().item(),
                    active_channels=int((net.head[-1].weight.grad.norm(dim=1)>0).sum()))
            torch.nn.utils.clip_grad_norm_(net.parameters(),1.,error_if_nonfinite=True)
            opt.step()
        val,obs,p=validate(net,x,y,b,sd)
        check(np.isfinite(val),"non-finite loss")
        if val<best-1e-6:
            best=val;be=e
            torch.save(dict(state=net.state_dict(),cfg=cfg,epoch=e,ids=ref["ids"],
                trained_at=datetime.now(timezone.utc).isoformat()),OUT/"saving.tmp")
            os.replace(OUT/"saving.tmp",OUT/"best.pt")
        log(epoch=e,train=float(total)/287,val=val,wape=score(obs,p)["WAPE"],best=be,
            seconds=round(time.monotonic()-start,2),peak_mb=int(torch.cuda.max_memory_allocated()/2**20))
        if e-be>=10:break
    ck=torch.load(OUT/"best.pt",weights_only=True,map_location="cpu")
    net.load_state_dict(ck["state"])
    _,obs,p=validate(net,x,y,b,sd)
    obs=np.concatenate([np.load(CACHE/f"y{d}.npy",mmap_mode="r")[...,0] for d in [5,6]])
    choices=[]
    for blend in [0,.35,.6,.8,.9,1.]:
        for power in [.65,.85,1.,1.15,1.3,1.5]:
            m=score(obs,calibrate(p,city,blend,power))
            choices.append(dict(blend=blend,power=power,metrics=m,objective=m["WAPE"]+.012*m["RMSE"]+.2*m["city_WAPE"]))
    choices.sort(key=lambda v:v["objective"]);save(OUT/"validation.json",choices)
    pick=choices[0].copy()
    val=calibrate(p,city,pick["blend"],pick["power"])
    mask=np.concatenate([np.load(CACHE/f"meta{d}.npz")["input_available"][:,:,0] for d in [5,6]])&np.isfinite(obs)
    pick.update(version=NAME,epoch=be,sha256=sha(OUT/"best.pt"),grid=np.nanquantile(obs-val,[.05,.95]).tolist(),
        public_grid=np.quantile((obs-val)[mask],[.05,.95]).tolist(),public_metrics=score(np.where(mask,obs,np.nan),val),
        test_day_opened=False)
    save(OUT/"selected.json",pick)
    log(stage="selected",selection=pick)


if __name__=="__main__":train()
