"""Integration regression for P4. Only writes to p4-test.sqlite3."""
import json
import subprocess
import shutil
from datetime import datetime
import httpx
import p4_preview as preview

BASE="http://127.0.0.1:18672"
client=httpx.Client(base_url=BASE+"/api/v1/",timeout=15,trust_env=False)
def get(route):
    return client.get(route).raise_for_status().json()["data"]

def patch(route, payload, expect=200, origin=BASE):
    r=client.patch("forecast/"+route,json=payload,headers={"Origin":origin})
    assert r.status_code==expect,(route, r.status_code,r.text[:150])
    if expect==200:return r.json()["data"]

def save(percent, rev, code=200):
    return patch("policy",dict(percent=percent,revision=rev,operator="验收"),code)

def alerts(m="v5", trial=""):
    return get("forecast/alerts?slot=72&model="+m+trial)

def check_agent(m, n, trial_count):
    base="chat/sessions"
    ctx={"forecast_model":m}
    sid=client.post(base,json=dict(context=ctx)).raise_for_status().json()["session_id"]
    for q,count in [("2026-09-07 全市 slot72 未来四个时段预警",n),("那排队阈值改为80%试算呢？",trial_count)]:
        x=client.post(base+"/"+sid+"/ask",json=dict(question=q,context=ctx)).raise_for_status().json()
        print(x["answer"][:140],flush=True)
        assert x["status"]=="ok" and sum(r["预警条数"] for r in x["rows"])==count
        assert "95%" in x["answer"] and x["trace"]["forecast_model"]==m

def run(build=True):
    results={"checked":datetime.now().astimezone().isoformat(timespec="seconds")}
    with preview.serve(True,build):
        audit=get("forecast/audit")
        if audit["official_queue"]!=.8:save(80,audit["revision"])
        rev=get("forecast/audit")["revision"]
        assert alerts()["total"]==934 and alerts("full82")["total"]==700
        assert alerts(trial="&mode=trial&queue=.95")["total"]==571
        assert get("forecast/audit")["revision"]==rev
        save(0,rev,422)
        save(101,rev,422)
        save(95,rev+1,409)
        patch("policy",dict(percent=95,revision=rev,operator="验收"),403,"http://localhost:5555")
        patch("policy",dict(percent=95,revision=rev,operator="验收",overload=.8),422)
        assert get("forecast/audit")["revision"]==rev
        subprocess.run([shutil.which("node"),"--input-type=module","-"],cwd=preview.host.ig.WEB,
                       input=(preview.host.HERE/"p4_verify.mjs").read_bytes(),check=True)
        assert get("forecast/audit")["revision"]==rev+1
        results["browser"]="trial, save, confirm, reload, unread filter, model switch, audit"
    with preview.serve(True,False):
        audit=get("forecast/audit")
        assert audit["revision"]==rev+1 and audit["official_queue"]==.95
        latest=audit["items"][0]
        assert latest["action"]=="confirm" and latest["operator"]=="联调验收"
        for m,n,default in [("v5",571,934),("full82",402,700)]:
            x=alerts(m)
            assert x["total"]==n
            checked=[i for i in x["items"] if i.get("confirmation",{}).get("read")]
            assert len(checked)==(1 if m=="v5" else 0)
            assert get("forecast/grids/100_119/outlook?slot=72&model="+m)["thresholds"]["queue"]==.95
            check_agent(m,n,default)
            results[m]=dict(default=default,saved=n,after_restart=n,confirmed=len(checked))
        body={k:latest[k] for k in ("operator","revision","model","release_id","day","origin","target","grid")}
        body.update(version=latest["id"],read=False)
        patch("confirmations",dict(body,release_id="wrong"),409)
        patch("confirmations",dict(body,grid="100_119",target=73),422)
        patch("confirmations",dict(body,version=0),409)
        patch("confirmations",body)
        assert not alerts()["items"][0]["confirmation"]["read"]
        save(80,rev+1)
        assert [alerts(m)["total"] for m in ("v5","full82")]==[934,700]
        assert "confirmation" not in alerts()["items"][0]
        results["events"]=get("forecast/audit")["items"][:4]
        assert [r["action"] for r in results["events"]]==["threshold","reopen","confirm","threshold"]
        results["validation"]="stale writes, invalid values, mismatched release, non-alert and foreign origin rejected"
        results["restored"]=get("forecast/audit")["official_queue"]
        from concurrent.futures import ThreadPoolExecutor
        def compete(percent):
            return client.patch("forecast/policy",headers={"Origin":BASE},
                json=dict(percent=percent,revision=rev+2,operator="并发测试")).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            codes=sorted(pool.map(compete,[85,90]))
        assert codes==[200,409]
        results["parallel_save"]=codes
        save(80,rev+3)
        x=client.get("forecast/alerts?model=full82&slot=72").raise_for_status().json()
        hit=x["data"]["items"][0]
        change=dict(body,revision=rev+4,model="full82",grid=hit["grid_id"],target=hit["slot"],
                    release_id=x["meta"]["release_id"],version=0,read=True)
        receipt=patch("confirmations",change)
        assert alerts("full82")["items"][0]["confirmation"]["read"]
        assert all(not i.get("confirmation") for i in alerts()["items"])
        patch("confirmations",dict(change,version=receipt["version"],read=False))
        results["full82_confirmation"]="confirmed, isolated from v5, reopened"
        assert get("forecast/audit")["official_queue"]==.8
        (preview.host.RUN/"verified.json").write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf8")
        print("P4 OK",flush=True)

if __name__=="__main__":
    run()
