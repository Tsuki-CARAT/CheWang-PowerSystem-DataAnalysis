"""DWS-only 82-channel targets and train-only statistics. Never change a frozen release."""
from pathlib import Path
from functools import lru_cache
import json
import hashlib
import numpy as np

HERE = Path(__file__).resolve().parent
SOURCE = HERE/"runs/dws-h1"
PANEL = SOURCE/"panel"
RUN = HERE/"runs/swin-full82-v1"
CACHE = RUN/"data"
VERSION = "cpw-swin-full82-v1"
SPLITS = {2:"train",3:"train",4:"train",5:"validation",6:"validation",7:"test"}
STARTS = {2:1,3:0,4:0,5:1,6:0,7:1}  # zero-based target slots
SOURCE_SHA = "e89ecdfc746a838a2cbfeda47face943305427aa10cb8984a35d11da9496f048"
SEED = 821731


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save(path, data):
    Path(path).write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")


def sha(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for b in iter(lambda:f.read(4<<20),b""):h.update(b)
    return h.hexdigest()


def check(value, message):
    if not value:raise ValueError(message)


@lru_cache(maxsize=1)
def info():
    return read(PANEL/"panel.json")


def check_source(test=False):
    check(sha(SOURCE/"manifest.json")==SOURCE_SHA,"DWS manifest changed")
    m=read(SOURCE/"manifest.json")
    for name,h in m["files"].items():
        pos=name.replace("\\","/")
        if pos.startswith("panel/") and (test or "20260907" not in pos):
            check(sha(SOURCE/name)==h,"DWS panel changed "+name)
    check(sha(HERE/"feature_contract.json")==m["contracts"]["feature_contract.json"],"channel contract")
    check(info()["source"]=="cpw_dws.dws_model_82","source")
    f=read(HERE/"feature_contract.json")
    check(info()["channels"]==sum((f["groups"][s] for s in ("power","pile","vehicle")),[]),"82 channel order")


def targets(day):
    """Current targets for loss/scoring only. These never enter the feature function."""
    x=np.load(PANEL/f"2026090{day}.npy",mmap_mode="r")
    bad=np.load(PANEL/f"2026090{day}-dirty.npy")
    y=np.where(bad[:,:,None],np.nan,x)
    check(not np.isinf(y).any() and np.nanmin(y)>=0,"invalid unmasked target")
    check(np.nanmax(y[:,:,56::5])<=100,"invalid target SOC")
    return y


def features(day):
    """Last completed frame and prior-day aggregates only. Do not look at target masks."""
    import demand as dm
    import swin5 as sw
    dm.DATA=sw.DATA=PANEL
    prior,city=sw.history(day)
    prev=sw.frame(day-1)[-1:]
    current=sw.frame(day)[:-1]
    lag=np.concatenate([prev,current])
    x=sw.assemble(prior,lag)
    check(x.shape==(96,5000,230) and np.isfinite(x).all(),"nonfinite features")
    return x,city,lag


def profile(train_days=(2,3,4)):
    """Train-label-only seasonal means, no validation fallback."""
    sums=np.zeros((96,5000,82),"d")
    count=np.zeros(sums.shape,"u1")
    global_sum=np.zeros(82,"d")
    global_count=np.zeros(82,"i8")
    for day in train_days:
        check(day in (2,3,4),"only training days may fit the profile")
        y=targets(day)
        y[:STARTS[day]]=np.nan
        good=np.isfinite(y)
        sums+=np.where(good,y,0)
        count+=good
        global_sum+=np.nansum(y,axis=(0,1),dtype="d")
        global_count+=good.sum((0,1))
        del y,good
    avg=global_sum/global_count.clip(1)
    return np.where(count>0,sums/count.clip(1),avg).astype("f"),global_count


def channel_statistics(y):
    good=np.isfinite(y)
    z=np.log1p(np.where(good,y,0)).astype("d")
    n=good.sum((0,1))
    sums=(z*good).sum((0,1))
    sq=(z*z*good).sum((0,1))
    return n,sums,sq


def prepare():
    check(not RUN.exists(),"Independent run already exists")
    check_source(False)
    RUN.mkdir()
    CACHE.mkdir()
    total=np.zeros(230,"d");squares=total.copy();n=0
    yn=np.zeros(82,"i8");ys=np.zeros(82,"d");yq=ys.copy()
    details=[]
    for day in range(2,7):
        x,city,lag=features(day)
        y=targets(day)
        slots=np.arange(STARTS[day],96)
        x,city,lag,y=x[slots],city[slots],lag[slots],y[slots]
        with np.load(PANEL/f"2026090{day}-h1.npz") as h:
            check(np.array_equal(y[:,:,0],h["target_kw"][slots],equal_nan=True),"load target semantics")
        ti=(day-1)*96+slots
        check(all(SPLITS[int(t)//96+1]==SPLITS[day] for t in ti-1),"split crossing")
        if day<=4:
            for k in range(0,len(x),4):
                a=x[k:k+4][np.isfinite(y[k:k+4,:,0])].astype("d")
                n+=len(a);total+=a.sum(0);squares+=(a*a).sum(0)
                c,s,q=channel_statistics(y[k:k+4]);yn+=c;ys+=s;yq+=q
        np.save(CACHE/f"x{day}.npy",x)
        np.save(CACHE/f"y{day}.npy",y)
        np.savez(CACHE/f"meta{day}.npz",city=city,slots=slots,
                 input_time_idx=ti-1,target_time_idx=ti,input_available=np.isfinite(lag))
        details.append(dict(day=day,split=SPLITS[day],frames=len(slots),load_targets=int(np.isfinite(y[:,:,0]).sum()),
                            channel_targets=np.isfinite(y).sum((0,1)).tolist()))
        print(json.dumps(dict(prepared=day,frames=len(slots),load_targets=details[-1]["load_targets"])),flush=True)
        del x,y,lag
    mu=total/n
    sd=np.sqrt(np.maximum(0,(squares-total*mu)/(n-1))).clip(.15)
    ym=ys/yn.clip(1)
    yd=np.sqrt(np.maximum(0,(yq-ys*ym)/(yn-1).clip(1))).clip(.15)
    base,pn=profile()
    np.save(CACHE/"train_profile.npy",base)
    train_ref=read(SOURCE/"train_normalization.json")
    check(n==train_ref["n"] and np.allclose(mu,train_ref["mean"],atol=1e-5)
          and np.allclose(sd,train_ref["sd"],atol=1e-5),"train-only X statistics mismatch")
    config=dict(version=VERSION,seed=SEED,source="cpw_dws.dws_model_82",source_manifest_sha256=SOURCE_SHA,
        days=details,input_features=230,dynamic_channels=82,output_channels=82,pre_len=1,
        channels=info()["channels"],ids=info()["ids"],x_mean=mu.tolist(),x_sd=sd.tolist(),
        y_log_mean=ym.tolist(),y_log_sd=yd.tolist(),y_train_counts=yn.tolist(),profile_train_counts=pn.tolist(),
        train_load_targets=n,profile_sha256=sha(CACHE/"train_profile.npy"),
        feature_history="completed input frame plus prior-day summaries, fixed legacy weekend factors; no target availability in X",
        missing_policy="labels retain NaN, loss per observed channel; public outputs mask each unavailable input channel",
        split=dict(train=[2,3,4],validation=[5,6],test=[7],history=[1]),
        hashes={f:sha(HERE/f) for f in ("full82_data.py","feature_contract.json","demand.py","swin5.py","spatial.py","network.py")},
        files={p.name:sha(p) for p in CACHE.iterdir() if p.is_file()})
    save(RUN/"data.json",config)
    print("PREPARED",VERSION,n,flush=True)


if __name__=="__main__":prepare()
