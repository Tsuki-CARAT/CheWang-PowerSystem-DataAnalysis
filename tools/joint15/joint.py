"""Read-only joint history, forecast, P3/P4 and local Agent checks through the same Vite instance."""
from datetime import datetime
import time
import re
import sys
import json
import httpx
from lab import LAB

BASE="http://127.0.0.1:18772/api/v1/"


def check(c,n):
    def get(url):
        return c.get(url).raise_for_status().json()

    def data(url):
        return get(url)["data"]

    def ask(q,m="v5"):
        r=c.post("chat/turn",json={"question":q,"context":{"forecast_model":m}}).raise_for_status().json()
        if r["status"]!="ok":
            raise ValueError("Agent answer not ok")
        return r

    if get("joint-health").get("service")!="joint15":
        raise RuntimeError("Wrong endpoint")
    item={"round":n,"ms":time.time_ns()//1000000,"boundary_retries":0}
    for attempt in range(4):
        x=data("realtime/current")
        a=ask("全市最新完整窗口实时充电负荷是多少？")
        b=ask("全市最新实时告警有多少条？")
        last=get("realtime/current")
        y=last["data"]
        seq=x["demo"]["sequence_no"]
        if seq!=y["demo"]["sequence_no"]:
            item["boundary_retries"]+=1
            continue
        kw=a["rows"][0]["窗口负荷(kW)"]
        count=b["rows"][0]["告警数"]
        assert a["link"]["slot"]==b["link"]["slot"]==x["slot"]==y["slot"]
        assert kw==y["realtime"]["charge_load"]==x["realtime"]["charge_load"]
        assert count==y["realtime"]["alert_count"]==len(x["alerts"])
        assert last["meta"]["status"]=="running" and all(v==0 for v in y["delta"].values())
        assert "cpw_s5lab.rt_window" in str(a["trace"]["requests"])
        assert "cpw_s5lab." in str(b["trace"]["requests"])
        item.update(seq=seq,slot=y["slot"],kw=kw,alerts=count,live_source="cpw_s5lab.rt_window",
                    agent_kw=kw,agent_alerts=count)
        break
    else:
        raise RuntimeError("No matching window")
    kpi=get("kpi?dt=2026-09-07&slot=72")
    value=kpi["data"]["energy_kwh"]
    hist=ask("2026-09-07 上海市全天充电电量是多少？")
    assert kpi["meta"]["source_mode"]=="historical_ads" and kpi["data"]["grid_cnt"]==28110
    assert "cpw_app.ads_kpi" in str(hist["trace"]["requests"]) and abs(hist["rows"][0]["kWh"]-value)<.001
    assert abs(value-2465487.45)<.001
    item["history_kwh"]=round(value,2)
    audit=data("forecast/audit")
    assert audit["official_queue"]==.8
    item["policy_revision"]=audit["revision"]
    rules=data("rules")["rules"]
    assert len(rules)==3
    item["rule_count"]=len(rules)
    for m,total,first in [("v5",934,24.42),("full82",700,22.64)]:
        outlook=get("forecast/grids/100_119/outlook?slot=72&model="+m)
        alerts=get("forecast/alerts?slot=72&model="+m)
        release=alerts["meta"]["release_id"]
        assert release==outlook["meta"]["release_id"] and alerts["data"]["total"]==total
        points=outlook["data"]["points"]
        assert len(points)==4 and round(points[0]["pred_kw"],2)==first
        alert=ask("2026-09-07 全市 slot72 未来四个时段预警",m)
        pred=ask("2026-09-07 网格100_119 slot72下一时段预测负荷",m)
        assert sum(i["预警条数"] for i in alert["rows"])==total
        for ans in [alert,pred]:
            assert ans["trace"]["forecast_model"]==m and ans["trace"]["release_id"]==release
        assert round(pred["rows"][0]["kW"],2)==first
        item[m]=dict(release=release,alerts=total,pred_kw=first)
    item["done"]=time.time_ns()//1000000
    return item


def run(name):
    if not re.fullmatch("[a-z0-9_-]+",name):
        raise ValueError("bad run name")
    folder=LAB/name
    for _ in range(90):
        if (folder/"ui.jsonl").exists() and '"kind":"begin"' in (folder/"ui.jsonl").read_text("utf8"):
            break
        time.sleep(1)
    else:
        raise RuntimeError("Browser not ready")
    with httpx.Client(base_url=BASE,trust_env=False,timeout=15) as c,(folder/"joint.jsonl").open("x",encoding="utf8") as out:
        start=time.monotonic()
        for n in range(185):
            if (folder/"timers.txt").exists() or time.monotonic()-start>=1797:
                break
            try:
                row=check(c,n)
            except Exception as err:
                import traceback
                row=dict(round=n,ms=time.time_ns()//1000000,error=type(err).__name__,
                         line=traceback.extract_tb(err.__traceback__)[-1].lineno)
            print(json.dumps(row),file=out,flush=True)
            if "error" in row or n%30==0:
                print("Joint",row,flush=True)
            time.sleep(max(.25,start+(n+1)*10-time.monotonic()))


if __name__=="__main__":
    if sys.argv[1]=="test":
        with httpx.Client(base_url=BASE,trust_env=False,timeout=15)as c:
            print(check(c,0))
    else:
        run(sys.argv[1])
