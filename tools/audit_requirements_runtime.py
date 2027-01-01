"""Non-destructive GET checks. Writes audit files only, never modifies stores."""
from pathlib import Path
from datetime import datetime
import json
import time
import httpx

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'delivery/requirements-audit'
CASES={
 'runtime':'http://127.0.0.1:8197/api/v1/runtime',
 'health':'http://127.0.0.1:8320/api/v1/health',
 'overview':'http://127.0.0.1:8320/api/v1/meta/overview',
 'kpi':'http://127.0.0.1:8197/api/v1/kpi?dt=2026-09-07',
 'quality':'http://127.0.0.1:8320/api/v1/quality?dt=2026-09-07',
 'districts':'http://127.0.0.1:8320/api/v1/rankings/districts?dt=2026-09-07',
 'streets':'http://127.0.0.1:8320/api/v1/rankings/streets?dt=2026-09-07',
 'curve':'http://127.0.0.1:8320/api/v1/timeseries?dt=2026-09-07',
 'grid':'http://127.0.0.1:8320/api/v1/grids/92_131?dt=2026-09-07',
 'gaps':'http://127.0.0.1:8320/api/v1/supply-demand/gaps?dt=2026-09-07',
 'forecast_metrics':'http://127.0.0.1:8320/api/v1/forecast/metrics?dt=2026-09-07',
 'forecast_series':'http://127.0.0.1:8320/api/v1/forecast/series?dt=2026-09-07',
 'outlook_v5':'http://127.0.0.1:8320/api/v1/forecast/grids/100_119/outlook?dt=2026-09-07&slot=72',
 'outlook_full82':'http://127.0.0.1:8320/api/v1/forecast/grids/100_119/outlook?dt=2026-09-07&slot=72&model=full82',
 'alerts_80':'http://127.0.0.1:8320/api/v1/forecast/alerts?dt=2026-09-07&slot=72',
 'alerts_95_trial':'http://127.0.0.1:8320/api/v1/forecast/alerts?dt=2026-09-07&slot=72&queue=0.95&mode=trial',
 'realtime_official':'http://127.0.0.1:8197/api/v1/realtime/current',
 'realtime_demo':'http://127.0.0.1:8198/api/v1/realtime/current',
 'rules':'http://127.0.0.1:8320/api/v1/rules',
 'agent_tools':'http://127.0.0.1:8198/api/v1/agent/tools',
 'gpu_health':'http://127.0.0.1:8014/health',
 'flink_jobs':'http://127.0.0.1:18081/jobs/overview',
}

def main():
 OUT.mkdir(parents=True,exist_ok=True)
 rows=[]
 with httpx.Client(trust_env=False,timeout=40) as c:
  for name,url in CASES.items():
   start=time.perf_counter()
   row={'name':name,'url':url}
   try:
    r=c.get(url)
    row.update(http_status=r.status_code,elapsed_ms=round((time.perf_counter()-start)*1000),headers={k:v for k,v in r.headers.items() if k.lower() in ('x-request-id','x-elapsed-ms','content-type')})
    data=r.json()
    (OUT/f'get-{name}.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    row['meta']=data.get('meta')
    if name=='flink_jobs': row['jobs']=[{'name':j['name'],'state':j['state'],'jid':j['jid']} for j in data.get('jobs',[])]
   except Exception as e: row['error']=str(e)
   rows.append(row)
   print(json.dumps(row,ensure_ascii=False),flush=True)
 report={'checked_at':datetime.now().astimezone().isoformat(),'scope':'GET only, no service stops, no database writes','checks':rows}
 (OUT/'runtime-get-summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')

if __name__=='__main__': main()
