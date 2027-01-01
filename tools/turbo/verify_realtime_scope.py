"""Read-only same-window checks through the speed90 gateway. No external model needed."""
import json
from pathlib import Path
import time
import math
import host
from urllib.error import HTTPError


def check(port=18572):
    request = host.ig.request
    def get(path):
        return request(port, path)["data"]
    sid = request(port, "chat/sessions", {"context":{"forecast_model":"v5"}})["session_id"]
    def ask(question):
        return request(port, "chat/sessions/"+sid+"/ask", {"question":question,"context":{"forecast_model":"v5"}})
    results = {}
    start = time.monotonic()
    while len(results)<5 and time.monotonic()-start<100:
        x = get("realtime/current")
        slot = x["slot"]
        if slot in results:
            time.sleep(.45)
            continue
        seq = x["demo"]["sequence_no"]
        pairs = {}
        try:
            for metric in ("load_ratio","charge_load"):
                for source in ("realtime","history"):
                    rows = get(f"heatmap?mode=district&slot={slot}&metric={metric}&dt=2026-09-07&source={source}")["points"]
                    pairs[metric,source] = {r["id"]:r for r in rows}
            grid = get(f"heatmap?mode=grid&slot={slot}&metric=load_ratio&dt=2026-09-07&source=realtime")["points"]
        except HTTPError as e:
            if e.code==404 and get("realtime/current")["demo"]["sequence_no"]!=seq:
                continue
            raise
        answer = ask("全市最新完整窗口实时充电负荷是多少？")
        alarm = ask("全市最新实时告警有多少条？")
        current = request(port,"realtime/current")
        y = current["data"]
        if seq != y["demo"]["sequence_no"]:
            continue
        assert current["meta"]["status"]=="running"
        assert all(y["delta"][k]==0 for k in ("charge_load","veh","chg_veh"))
        assert answer["status"]=="ok" and answer["link"]["slot"]==slot
        assert "cpw_speed90.rt_window" in str(answer["trace"]["requests"])
        assert answer["rows"][0]["窗口负荷(kW)"]==x["realtime"]["charge_load"]
        assert alarm["status"]=="ok" and alarm["link"]["slot"]==slot,alarm["answer"][:110]
        assert alarm["rows"][0]["告警数"]==len(x["alerts"])==x["realtime"]["alert_count"]
        assert len(grid)==5000 and sum(g["missing"] for g in grid)==x["realtime"]["missing_grids"]
        for metric in ("load_ratio","charge_load"):
            r,h = pairs[metric,"realtime"], pairs[metric,"history"]
            assert len(r)==16 and set(r)==set(h)
            for name,area in r.items():
                assert area["missing"]==h[name]["missing"]
                if not area["missing"]:
                    assert math.isclose(area["value"],h[name]["value"],abs_tol=1e-7)
                assert area["observed_count"] + area["missing_count"] == area["grid_count"]
        info = pairs["load_ratio","realtime"]
        assert sum(p["capacity_kw"] for p in info.values())==7176144
        assert sum(p["missing_count"] for p in info.values())==x["realtime"]["missing_grids"]
        assert math.isclose(sum(p["charge_load"] or 0 for p in info.values()),x["realtime"]["charge_load"],abs_tol=1e-6)
        results[slot]=dict(sequence=seq,slot=slot,load=x["realtime"]["charge_load"],
            delta=y["delta"],agent_kw=answer["rows"][0]["窗口负荷(kW)"],agent_alerts=alarm["rows"][0]["告警数"],
            missing=x["realtime"]["missing_grids"],pudong=info["浦东新区"],districts=len(info))
        print(slot,seq,results[slot]["agent_kw"],flush=True)
    assert set(results)==set(range(69,74))
    return results


if __name__=="__main__":
    path=host.ig.WEB/".runtime/18.9"
    path.mkdir(exist_ok=True,parents=True)
    (path/"live.json").write_text(json.dumps(check(),ensure_ascii=False,indent=2),encoding="utf8")
