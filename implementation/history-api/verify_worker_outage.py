"""Controlled local GPU-worker outage, used by the PowerShell wrapper."""
import json,sys
from pathlib import Path
import httpx
e=Path("evidence")
file=e/"dws-worker-outage.json"
body=json.loads((e/"dws-request-example.json").read_text(encoding="utf-8"))
with httpx.Client(base_url="http://127.0.0.1:8320",trust_env=False,timeout=100) as c:
    if sys.argv[1]=="before":
        res=c.post("/api/v1/forecast/predict",json=body)
        assert res.status_code==200
        result=dict(before=res.json()["data"],phases=["before"])
    else:
        result=json.loads(file.read_text(encoding="utf-8"))
        if sys.argv[1]=="down":
            res=c.post("/api/v1/forecast/predict",json=body)
            assert res.status_code==503 and res.json()["data"] is None,res.text
            assert res.json()["meta"]["data_unavailable"] and not res.json()["meta"]["placeholder"]
            get=c.get("/api/v1/forecast/metrics")
            assert get.status_code==200 and get.json()["data"]["n"]==451070
            result.update(down_http=503,replay_get_http=200,stale_prediction_returned=False)
        else:
            res=c.post("/api/v1/forecast/predict",json=body)
            assert res.status_code==200 and res.json()["data"]==result["before"]
            result.update(recovered_http=200,recovered_same_data=True,passed=True)
        result["phases"].append(sys.argv[1])
file.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
print(sys.argv[1],res.status_code)
