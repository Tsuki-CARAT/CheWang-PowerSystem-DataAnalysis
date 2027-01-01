"""Local read-only acceptance. No actual Flink stop, DB writes, or remote LLM."""
import json
import os
import subprocess as sp
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from unittest.mock import patch

import integrated as run

config = Path(os.getenv("CPW_INTEGRATION_CONFIG",str(run.ROOT))).resolve()
summary = {}


def ask(agent, model, q, expected="ok",sid=None):
    body = dict(question=q, context=dict(forecast_model=model))
    if sid:
        body["session_id"] = sid
    r = run.request(agent,"chat/turn",body)
    assert r["status"] == expected, (q,r.get("answer"))
    if expected=="ok":
        assert r["trace"]["forecast_model"]==model
    return r


def predictions(api, agent, model):
    key = "cpw-swin-v5" if model=="v5" else "cpw-swin-full82-v1"
    n, first, total = (451070,24.42,934) if model=="v5" else (436371,22.64,700)
    def get(path):
        r = run.request(api,path+("&" if "?" in path else "?")+"model="+model)
        assert r["meta"]["model_version"] == key and not r["meta"]["placeholder"]
        return r["data"]
    archive = get("forecast/grids/100_119/outlook?slot=72")
    grid = get("forecast/grids/100_119")
    city = get("forecast/series")
    points = get("heatmap?source=forecast&slot=73&metric=charge_load")["points"]
    assert len(points)==5000 and len(city["points"])==96
    assert len(get("heatmap?source=forecast&slot=73&metric=charge_load&mode=district")["points"])==16
    gridpoint=next(p for p in points if p["id"]=="100_119")
    assert round(gridpoint["value"],2)==first==round(grid["points"][72]["pred_kw"],2)
    assert grid["points"][72]["p96"]=="18:00"
    metrics=get("forecast/metrics")["metrics"]
    assert metrics==city["metrics"] and metrics["n"]==n
    assert get("forecast/alerts?slot=72")["total"]==total
    def chat(q):
        r=ask(agent,model,q)
        assert r["trace"]["model_version"]==key and r["trace"]["release_id"]
        return r
    assert key in chat("预测模型版本")["answer"]
    q="2026-09-07 网格100_119 slot72"
    r=chat(q+"下一时段预测负荷")
    assert len(r["rows"])==1 and r["rows"][0]["slot"]==73 and round(r["rows"][0]["kW"],2)==first
    r=chat("2026年9月7日，网格100_119在17:45之后一小时的预测充电负荷是多少？")
    assert [row["kW"] for row in r["rows"]]==[p["pred_kw"] for p in archive["points"]]
    assert chat(q+"下一时段预测充电车辆")["rows"][0]["预测充电车辆数(辆)"]==archive["points"][0]["pred_veh"]
    assert abs(chat("2026-09-07 全市预测误差")["rows"][0]["WAPE(%)"]-100*metrics["wape"])<1e-7
    assert abs(chat("2026-09-07 全市slot73预测负荷")["rows"][0]["kW"]-city["points"][72]["pred_kw"])<1e-7
    cityq="2026-09-07 全市 slot72 未来四个时段预警"
    assert sum(p["预警条数"] for p in chat(cityq)["rows"])==total
    trial=get("forecast/alerts?slot=72&mode=trial&queue=0.95")["total"]
    assert sum(p["预警条数"] for p in chat(cityq+" 排队阈值试算95%")["rows"])==trial
    assert get("forecast/alerts?slot=72")["total"]==total
    ask(agent,model,"2026-09-07 网格100_119 slot96未来四个时段预测负荷","empty")
    if model=="full82":
        assert get("forecast/grids/100_134")["points"][72]["pred_kw"] is None
        ask(agent,model,"2026-09-07 网格100_134 slot72下一时段预测负荷","empty")
        ask(agent,model,q+" v5预测负荷","unsupported")
    summary[model]=dict(version=key,release=r["trace"]["release_id"],grid="100_119",input_slot=72,
                        first_kw=first,alerts=total,trial_95=trial,metrics=metrics)
    print(model,summary[model],flush=True)


def realtime(api,agent,mode):
    records=[]
    for attempt in range(18):
        before=run.request(api,"realtime/current")
        run.check_source(before,mode)
        r=ask(agent,"full82","全市最新完整窗口实时充电负荷是多少？")
        after=run.request(api,"realtime/current")
        d=before["data"]
        if d["window_updated_at"]!=after["data"]["window_updated_at"]:
            continue
        assert d["slot"]==r["link"]["slot"]
        assert abs(d["realtime"]["charge_load"]-r["rows"][0]["窗口负荷(kW)"])<1e-6
        meta=r["trace"]["requests"][-1]["meta"]
        assert meta["source_mode"]==before["meta"]["source_mode"]
        item=dict(slot=d["slot"],kw=d["realtime"]["charge_load"],mode=meta["source_mode"],status=meta["status"],
                  sequence=d.get("demo",{}).get("sequence_no"),updated=d["window_updated_at"])
        if not records or item["slot"]!=records[-1]["slot"]:records.append(item)
        if mode=="formal" or len(records)>=2:break
        time.sleep(.7)
    assert len(records)==(1 if mode=="formal" else 2)
    if mode=="fast":
        assert records[1]["sequence"]>records[0]["sequence"]
    print(mode,records,flush=True)
    summary[mode]=records


def guard_checks():
    # Synthetic checks cover mode refusal and stop ownership without any side effect.
    import realtime_demo
    sample={"meta":{"source_mode":"continuous_demo"},"data":{"demo":{"ingest":{"sample_interval":10,"target_seconds":0}}}}
    run.check_source(sample,"complete")
    for wrong in ("fast","formal"):
        try:run.check_source(sample,wrong)
        except RuntimeError:pass
        else:raise AssertionError("wrong stream accepted")
    with patch.object(realtime_demo,"load_state",return_value={"job_id":"other"}),patch.object(sp,"run") as proc:
        run.stop_owned(None)
        try:run.stop_owned("mine")
        except RuntimeError:pass
        else:raise AssertionError("ownership ignored")
        proc.assert_not_called()
    summary["synthetic_checks"]=["complete 10s x 90","mode mismatch rejected","foreign job stop rejected"]


def main():
    guard_checks()
    for mode in ("formal","fast"):
        with run.stack(mode,config,True,web=True) as (api,agent,ui):
            if mode=="formal":
                for model in ("v5","full82"):predictions(api,agent,model)
                try:run.request(api,"forecast/metrics?model=v4")
                except HTTPError as err:assert err.code==422
                else:raise AssertionError("unknown model accepted")
                q="2026-09-07 网格100_119 slot72下一时段预测负荷"
                for model in ("v5","full82","v5"):
                    r=ask(agent,model,q,sid="switch")
                    assert round(r["rows"][0]["kW"],2)==summary[model]["first_kw"]
                with ThreadPoolExecutor(max_workers=4) as pool:
                    def concurrent(model):
                        assert ask(agent,model,q)["trace"]["release_id"]==summary[model]["release"]
                    list(pool.map(concurrent,["full82","v5"]*4))
                summary["parallel_requests"]=8
            realtime(api,agent,mode)
            sp.run(["node","tests/model-sync.mjs",mode],cwd=run.WEB,check=True)
    (run.LOG/"acceptance.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf8")

if __name__=="__main__":
    main()
