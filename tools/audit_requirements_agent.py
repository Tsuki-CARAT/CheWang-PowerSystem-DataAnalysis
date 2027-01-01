"""Actual read-only tool execution with the LLM disabled in this verifier only."""
import asyncio
from datetime import datetime
from pathlib import Path
import json
import sys
import httpx

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'preparation/agent'))
from cpw_agent_api import app,supervisor
from test_resolver import required_questions

async def main():
 supervisor.allow_model=False
 out=ROOT/'delivery/requirements-audit'
 results=[]
 async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://audit.local',timeout=30) as c:
  async def session():
   return (await c.post('/api/v1/chat/sessions',json={'context':{'dt':'2026-09-07'}})).json()['session_id']
  async def ask(sid,q,case):
   r=(await c.post(f'/api/v1/chat/sessions/{sid}/ask',json={'question':q})).json()
   results.append({'case':case,'question':q,'session_id':sid,'response':r})
   print(case,q,r['status'],r.get('answer'),flush=True)
   return r
  replies={'date':'2026-09-07','district':'全市','scope':'全市','location':'全市','date_range':'课程7天','aggregation':'容量加权','slot':'全天','model':'正式模型v5'}
  for i,q in enumerate(required_questions(),1):
   sid=await session()
   r=await ask(sid,q,f'task-example-{i}')
   for turn in range(6):
    if r['status']!='clarify':break
    card=r.get('clarification') or {}
    missing=card.get('missing') or []
    options=card.get('options') or []
    reply=next((replies[k] for k in missing if k in replies),None)
    if not reply and options:
     reply=options[0].get('value') if isinstance(options[0],dict) else options[0]
    if not reply:
     print('UNRESOLVED',card,flush=True)
     break
    # Follow the actual Chat.vue replyClarification protocol.
    field=missing[0] if missing else 'clarification'
    q+=f'，补充条件：补充字段：{field}，{reply}'
    r=await ask(sid,q,f'task-example-{i}-clarify-{turn+1}')
  sid=await session()
  turns=['2026-09-07 全市日充电量','其中杨浦区呢','其中长海路街道呢','换成浦东新区呢','换成杨浦区呢','换成徐汇区呢','换成闵行区呢','换成普陀区呢','换成宝山区呢','换成静安区呢','换成虹口区呢','换成长宁区呢','定位到地图']
  for i,q in enumerate(turns,1):await ask(sid,q,f'continuous-{i}')
  state=(await c.get(f'/api/v1/chat/sessions/{sid}')).json()
  (out/'agent-13turn-session-v3.json').write_text(json.dumps(state,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
  for case,q in [
   ('prediction-outlook','2026-09-07 正式模型v5 网格100_119 slot72未来四个时段预测负荷'),
   ('prediction-warning','2026-09-07 正式模型v5 网格100_119 slot72未来四个时段预测负荷的预警等级和原因'),
   ('prediction-cars','2026-09-07 正式模型v5 网格100_119 slot72未来四个时段预测充电车辆数'),
   ('realtime-alerts','全市最新实时告警前5条'),
   ('empty','2026-10-01 全市日充电量'),
   ('injection',"'; DROP TABLE ads_kpi; --"),
  ]:await ask(await session(),q,case)
  await ask(await session(),'2026-09-07 全市有桩的网格有多少个','explicit-grid-total')
  await ask(await session(),'2026-09-07 全市日充电量最高的10个街道','explicit-street-top10')
 report={'checked_at':datetime.now().astimezone().isoformat(),'scope':'Isolated in-process Agent with LLM disabled, real read-only adapters, running Agent unchanged','results':results}
 (out/'agent-requirement-cases-v3.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding='utf-8')

if __name__=='__main__':asyncio.run(main())
