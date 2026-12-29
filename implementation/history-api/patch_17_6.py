from pathlib import Path
m=Path("../../preparation/model")
p=m/"dws_api.py"
s=p.read_text(encoding="utf-8")
a=s.index("class PredictRequest")
b=s.index('@app.get("/health")')
block=s[a:b]
(m/"dws_schema.py").write_text('from __future__ import annotations\nimport datetime as dt\nfrom typing import Literal, Optional\nimport numpy as np\nfrom pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator\nfrom dws_release import MODEL, RELEASE\n\n'+block,encoding="utf-8")
p.write_text(s[:a]+"from dws_schema import PredictRequest\n\n"+s[b:],encoding="utf-8")
p=Path("forecast.py")
s=p.read_text(encoding="utf-8")
s=s.replace("from uuid import uuid4","from uuid import uuid4\nimport sys\nfrom typing import Literal\nimport httpx\nsys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'preparation/model'))\nimport dws_release\nfrom dws_schema import PredictRequest")
s=s.replace('weight_sha256=WEIGHT_SHA, interval_method=INTERVAL)', 'interval_method=INTERVAL, **dws_release.metadata())')
s=s.replace('count=0))','count=0,risk_level=None,status="missing"))')
s=s.replace('both=int((over&waiting).sum())))','both=int((over&waiting).sum()),\n                            risk_level="critical" if over.any() else "warning" if waiting.any() else "normal",status="ok"))')
s=s.replace('level="overload" if over[i] else "queue"))','level="overload" if over[i] else "queue",\n                         risk_level="critical" if over[i] else "warning",status="ok"))')
s=s.replace('queue:float=Query(.8,ge=0,le=2)):', 'queue:float=Query(.8,gt=0,le=1),mode:Literal["official","trial"]="official"):')
s=s.replace('    a=archive_for(report)\n    items,windows=evaluate', '    if mode=="official" and (overload,queue)!=(.9,.8):\n        raise HTTPException(422,"正式 P0/P1 规则为 90%/80%，临时阈值请显式指定 mode=trial")\n    a=archive_for(report)\n    items,windows=evaluate')
s=s.replace('trial=(overload,queue)!=(report["rules"]["overload"],report["rules"]["queue"])', 'trial=mode=="trial"')
s=s.replace('thresholds=dict(overload=overload,queue=queue,trial=trial)', 'thresholds=dict(overload=overload,queue=queue,trial=trial,mode=mode,\n                           official_overload=.9,official_queue=.8)')
s += """
\n\n@router.get("/release")
def release_contract():
    with reader() as q:
        report=release(q)
    return output(dws_release.contract(),report,1,["ads_forecast_metrics"])


@router.post("/predict")
def predict_request(body: PredictRequest,queue:float=Query(.8,gt=0,le=1)):
    # GPU inference stays in the isolated model process. GET replay never depends on it.
    try:
        with httpx.Client(base_url="http://127.0.0.1:8014",trust_env=False,timeout=90) as c:
            res=c.post("/api/v1/forecast/predict",params=dict(queue=queue),json=body.model_dump(mode="json"))
        if res.status_code==200:
            meta=res.json()["meta"]
            require(meta["release_id"]==dws_release.RELEASE and
                    meta["source_mode"]=="historical_context_inference" and not meta["placeholder"],
                    "推理发布版本不匹配")
        return Response(res.content,status_code=res.status_code,media_type="application/json",
                        headers={"Cache-Control":"no-store"})
    except (httpx.HTTPError,KeyError,ValueError):
        return Response(orjson.dumps(dict(data=None,meta=dict(status="unavailable",
            data_unavailable=True,placeholder=False,release_id=dws_release.RELEASE,
            trace_id=uuid4().hex,message="正式 DWS 推理服务不可用"))),
            status_code=503,media_type="application/json",headers={"Cache-Control":"no-store"})
"""
p.write_text(s,encoding="utf-8")
# Explicit trial on the deprecated worker alias, preserving adjustable queue.
p=m/"dws_api.py"
s=p.read_text(encoding="utf-8").replace('queue=queue,horizon=4))','queue=queue,horizon=4,mode="trial" if queue!=.8 else "official"))')
p.write_text(s,encoding="utf-8")
# Existing regression must exercise the new explicit scenario mode.
p=Path("test_forecast.py")
s=p.read_text(encoding="utf-8").replace('slot=72,**{name:delta}', 'slot=72,mode="trial",**{name:delta}')
p.write_text(s,encoding="utf-8")
