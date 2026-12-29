from urllib.request import urlopen
import json,sys
base='http://127.0.0.1:8320/api/v1/'
paths=['health','meta/overview?dt=2026-09-07','kpi?dt=2026-09-07','quality?dt=2026-09-07','heatmap?dt=2026-09-07','grids/100_119?dt=2026-09-07','timeseries?dt=2026-09-07','rankings/districts?dt=2026-09-07','rankings/streets?dt=2026-09-07','supply-demand/gaps?dt=2026-09-07','realtime/current','rules','alerts','forecast/metrics?dt=2026-09-07','forecast/series?dt=2026-09-07','forecast/grids/100_119?dt=2026-09-07','forecast/alerts?dt=2026-09-07','forecast/release','forecast/grids/100_119/outlook?slot=72','forecast/grids/100_119/outlook?slot=72&model=full82']
result=[]
for path in paths:
 with urlopen(base+path,timeout=30) as r:
  data=json.loads(r.read());result.append({'path':path,'status':r.status,'source':data.get('meta',{}).get('source')})
print(json.dumps(result,ensure_ascii=False,indent=2))
if any(r['status']!=200 for r in result):sys.exit(1)
