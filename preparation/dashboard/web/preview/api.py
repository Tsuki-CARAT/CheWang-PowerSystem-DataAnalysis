"""Optional loopback API for frontend development, no connection to cluster services."""
from datetime import datetime, timezone
from functools import lru_cache
from uuid import uuid4
import json
import re
import time

import duckdb
from fastapi import APIRouter, FastAPI, HTTPException, Response
from fastapi.middleware.gzip import GZipMiddleware
from .prepare import DB

app = FastAPI()
app.add_middleware(GZipMiddleware, minimum_size=2000, compresslevel=1)
api = APIRouter(prefix='/api/v1')
db = duckdb.connect(str(DB), read_only=True, config={'threads':4})
LAST = '2026-09-07'
stamp = datetime.now(timezone.utc).isoformat()


def rows(sql, *params):
    with db.cursor() as c:
        c.execute(sql, params)
        keys = [v[0] for v in c.description]
        return [dict(zip(keys, r)) for r in c.fetchall()]


def wrap(data, **meta):
    return dict(data=data, meta={'source':'local_csv', 'status':'ok', **meta})


@api.get('/kpi')
@api.get('/meta/overview')
@lru_cache(20)
def kpi(dt: str=LAST):
    info = rows("""select count(*) grid_count, count(*) filter(pile_cnt>0) grid_with_pile_count,
        sum(pile_cnt) pile_count,sum(normal) normal_pile_count,sum(capacity_kw) capacity_kw,
        sum(normal_kw) normal_capacity_kw,sum(energy_kwh) energy_kwh,sum(avg_load_kw) avg_load_kw,
        sum(avg_load_kw)/sum(capacity_kw) load_ratio from daily where dt=?""",dt)[0]
    info.update(rows("""select slot peak_slot,k peak_load_kw,k/? peak_load_ratio from
      (select slot,sum(charge_load) k from frames where dt=? group by slot)
      order by k desc limit 1""",info['capacity_kw'],dt)[0])
    info['missing']=rows("""select count(*) filter(charge_load is null) n from frames
           where dt=? and slot between 69 and 80""",dt)[0]['n']
    info['structure']=rows("""select case when ends_with(pile_type,'inf') then '不限档'
        when pile_type='ac' then '交流' when starts_with(pile_type,'dc') then '直流'
        else 'V2G' end kind,count(*) n,sum(rated_power_kw) kw from pile_info group by 1 order by n desc""")
    info['week']=rows('select dt,sum(energy_kwh) kwh from daily group by dt order by dt')
    return wrap(info)


metrics = {'energy_kwh':'energy_kwh','charge_load':'charge_load','avg_load_kw':'avg_load_kw',
           'load_ratio':'load_ratio','pile_cnt':'pile_cnt','capacity_kw':'capacity_kw',
           'veh_avg':'veh_avg','veh':'veh','chg':'chg','pv_gen':'pv_gen','station_load':'station_load'}


@api.get('/heatmap')
def heatmap(dt:str=LAST,slot:int=0,metric:str='energy_kwh',mode:str='grid',source:str='history'):
    return Response(map_data(dt,slot,metric,mode,source),media_type='application/json')


@lru_cache(12)
def map_data(dt,slot,metric,mode,source):
    if source=='forecast' and dt==LAST:
        base="select *,pred_kw val from prediction join grids using(grid_id) where slot=?"
        args=[slot]
    elif source=='history' and metric in metrics:
        if slot:
            expr={'load_ratio':'charge_load/nullif(capacity_kw,0)'}.get(metric,metrics[metric])
            base=f"select *,{expr} val from frames join grids using(grid_id) where dt=? and slot=?"
            args=[dt,slot]
        else:
            expr='avg_load_kw' if metric=='charge_load' else metrics[metric]
            base=f"select *,{expr} val from daily where dt=?"
            args=[dt]
    else:
        raise HTTPException(503)
    if mode=='district':
        expr='sum(val*capacity_kw)/sum(capacity_kw)' if metric=='load_ratio' else 'sum(val)'
        sql=f'select xzq_name as id,{expr} as "value" from ({base}) group by 1'
    else:
        sql=f'''select grid_id id,xzq_name,jd_name,lon,lat,round(val,7) as "value",
          val is null as missing from ({base})'''
    with db.cursor() as c:
        points=c.execute(f'select to_json(list(t)) from ({sql}) t',args).fetchone()[0]
    if not points:
        raise HTTPException(404)
    return ('{"meta":{"source":"local_csv","placeholder":'+json.dumps(source=='forecast')+
        '},"data":{"points":'+points+'}}').encode()


@api.get('/grids/{grid_id}')
def grid(grid_id:str,dt:str=LAST):
    result=rows('select * from daily where dt=? and grid_id=?',dt,grid_id)
    if not result:
        raise HTTPException(404)
    return wrap(result[0])


@api.get('/timeseries')
@lru_cache(50)
def series(dt:str=LAST,scope:str='city',id:str=''):
    col={'district':'xzq_name','street':'jd_name','grid':'grid_id'}.get(scope)
    clause=f' and {col}=?' if col else ''
    return wrap(dict(points=rows("""select slot,sum(charge_load) charge_load,sum(veh) veh,
        sum(chg) chg_veh, count(*) filter(charge_load is null) missing_count,
        count(*) n from frames join grids using(grid_id) where dt=?"""+clause+
        " group by 1 order by 1",dt,*([id] if col else []))))


@api.get('/rankings/districts')
@lru_cache(60)
def districts(dt:str=LAST,metric:str='energy_kwh',slot:int=0):
    if metric in ('charge_load','current_ratio','holes') and slot:
        field={'charge_load':'sum(charge_load)','current_ratio':'sum(charge_load)/sum(capacity_kw)',
               'holes':'count(*) filter(charge_load is null)/count(*)'}[metric]
        sql=f'select xzq_name, {field} as "value" from frames join grids using(grid_id) where dt=? and slot=?'
        args=[dt,slot]
    else:
        field={'grid_count':'count(*)','pile_count':'sum(pile_cnt)','capacity_kw':'sum(capacity_kw)',
               'load_ratio':'sum(avg_load_kw)/sum(capacity_kw)',
               'missing':'coalesce(sum(missing_count),0)/(12*count(*) filter(pile_cnt>0))'}.get(metric,'sum(energy_kwh)')
        sql=f'select xzq_name,{field} as "value" from daily left join (select grid_id,count(*) missing_count from frames where dt=? and slot between 69 and 80 and charge_load is null group by 1) using(grid_id) where dt=?'
        args=[dt,dt]
    return wrap(dict(items=rows(sql+' group by 1 order by 2 desc',*args)))


@api.get('/rankings/streets')
def streets(dt:str=LAST,district:str='',limit:int=10):
    return wrap(dict(items=rows("""select xzq_name,jd_name,sum(energy_kwh) as "value"
        from daily where dt=? and (?='' or xzq_name=?) group by 1,2 order by 3 desc limit ?""",
        dt,district,district,min(limit,226))))


@api.get('/supply-demand/gaps')
@lru_cache(12)
def supply(dt:str=LAST):
    items=rows("""with scales as (select quantile_cont(veh_avg,0.99) cars,
      median(pile_cnt) filter(pile_cnt>0) piles from daily where dt=?)
      select grid_id,xzq_name,jd_name,pile_cnt,veh_avg,
      45*least(1,veh_avg/cars)+25*(1-least(1,pile_cnt/piles))+30*least(1,greatest(0,coalesce(load_ratio,0))) gap_score
      from daily,scales where dt=? and veh_avg is not null order by gap_score desc limit 50""",dt,dt)
    idle=rows("""select grid_id,xzq_name,jd_name,pile_cnt,load_ratio from daily
         where dt=? and load_ratio between 0 and 0.01 order by pile_cnt desc,load_ratio limit 50""",dt)
    return wrap(dict(items=items,idle=idle))


@api.get('/forecast/series')
@lru_cache(10)
def forecast(dt:str=LAST):
    if dt!=LAST:
        raise HTTPException(503)
    join=' from prediction join frames using(grid_id,slot) where dt=?'
    points=rows("""select slot,sum(charge_load) actual_kw,sum(pred_kw) pred_kw"""+join+" group by slot order by slot",dt)
    band=rows("""select 1.96*stddev_samp(diff) band from
        (select dt,slot,sum(charge_load)-sum(pred_kw) diff from prediction join frames using(grid_id,slot)
         where dt in ('2026-09-05','2026-09-06') group by dt,slot)""")[0]['band']
    for p in points:
        p.update(lower_kw=max(0,p['pred_kw']-band),upper_kw=p['pred_kw']+band)
    def scores(field):
        err=f'({field}-charge_load)'
        return rows(f"""select sum(abs({err}))/sum(abs(charge_load)) wape,avg(abs({err})) mae_kw,
           sqrt(avg({err}*{err})) rmse_kw"""+join+
           ' and charge_load is not null and pred_kw is not null and baseline is not null',dt)[0]
    return wrap(dict(points=points,metrics=scores('pred_kw'),baseline=scores('baseline')),
        model='工作日同刻均值',placeholder=True,generated_at=stamp,
        interval_method='9 月 5–6 日全市验证残差 ±1.96σ，基线取前 6 日同刻均值')


@api.get('/forecast/alerts')
@lru_cache(10)
def alerts(dt:str=LAST,slot:int=0,overload:float=.9,queue:float=.8):
    if dt!=LAST:
        raise HTTPException(503)
    items=rows("""select grid_id,slot,jd_name,capacity_kw,pile_cnt,pred_kw,pred_veh,
        case when pred_kw>capacity_kw*? then 'overload' else 'queue' end as "level"
        from prediction join grids using(grid_id) where slot>? and slot<=?
        and (pred_kw>capacity_kw*? or pred_veh>pile_cnt*?) order by slot,"level",grid_id""",
        overload,slot,slot+4,overload,queue)
    return wrap(dict(items=items),placeholder=True)


@api.get('/rules')
def rule_defaults():
    return wrap(dict(rules=[dict(id=k,threshold=v,adjustable=False) for k,v in
        [('R-OVERLOAD',0.05),('R-CITY-PEAK',230000),('R-MISSING',0.05)]]),source='local_defaults')


@api.get('/realtime/current')
def current():
    return wrap(dict(last_update=None,alerts=[]),status='waiting',source='disconnected')


@api.post('/chat/sessions')
def session():
    return {'session_id':uuid4().hex}


@api.post('/chat/sessions/{sid}/ask')
def ask(sid:str,body:dict):
    start=time.perf_counter()
    q=body['question'].strip()
    ctx=body.get('context') or {}
    dt=ctx.get('dt') or LAST
    areas=[r['xzq_name'] for r in rows('select distinct xzq_name from grids') if r['xzq_name'] in q]
    if not areas and re.search('那|这里|该区|这个区|它',q) and ctx.get('district'):
        areas=[ctx['district']]
    if areas and q.strip('那换成看下呢？? ') in areas:
        q=ctx.get('previous') or q
    args=[dt]
    clause=' where dt=?'
    if areas:
        clause+=' and xzq_name in ('+','.join('?' for a in areas)+')'
        args.extend(areas)
    top=re.search(r'(\d+)\s*个?(?:区|街道)|(?:前|Top)\s*(\d+)',q,re.I)
    limit=min(20,int(next(s for s in top.groups() if s))) if top else 10
    hour=re.search(r'(\d{1,2})(?:点|[:：])(\d{1,2})?',q)
    slot=1+int(hour[1])*4+int(hour[2] or 0)//15 if hour else 0
    group='jd_name' if '街道' in q else 'xzq_name'
    rank=bool(top or re.search('最多|排名|最高|排行|对比',q))
    link={'dt':dt,'slot':slot,'focus':areas[0] if areas else ''}
    ratio=re.search(r'超过\s*(\d+(?:\.\d+)?)%',q)
    if hour and (int(hour[1])>23 or int(hour[2] or 0)>59):
        return dict(rows=[],conclusion='时间超出范围，请使用 00:00 至 23:59。')
    if re.search('实时|预测|预警',q):
        return dict(rows=[],conclusion='本地问数仅查询课程历史数据，请连接团队 Agent 服务查询该数据源。')
    if '哪一天' in q or '每天' in q:
        sql='select dt, sum(energy_kwh) kWh from daily group by 1 order by 2 desc'
        args=[]
    elif '负载率' in q and ratio:
        sql='select count(*) as 网格数 from daily'+clause+' and load_ratio>?'
        args.append(float(ratio[1])/100)
    elif '负荷' in q:
        main=' from frames join grids using(grid_id)'+clause
        if hour:
            args.append(slot)
            sql=('select grid_id,charge_load as kW' if '网格' in q else 'select sum(charge_load) as kW')+main+' and slot=? having count(*)>0'
            if '网格' in q:
                sql='select grid_id,charge_load as kW'+main+' and slot=? and charge_load is not null order by 2 desc limit 1'
        else:
            sql='select slot,sum(charge_load) as kW'+main+' group by slot order by slot'
    else:
        field=next((v for k,v in [('有桩','count(*) filter(pile_cnt>0) 有桩网格'),('负载率','100*sum(avg_load_kw)/sum(capacity_kw) 负载率百分比'),('容量','sum(capacity_kw) kW'),('电量','sum(energy_kwh) kWh'),('桩','sum(pile_cnt) 桩数')] if k in q),None)
        if not field or (re.search('[一-龥]区',q) and not areas and not rank and '全市' not in q):
            return dict(rows=[],conclusion='没有找到相关数据。请指定上海行政区和充电指标。')
        sql='select '+(group+',' if rank else '')+field+' from daily'+clause
        if rank:
            sql+=' group by 1 order by 2 desc limit ?'
            args.append(limit)
    result=rows(sql,*args)
    if not result:
        return dict(rows=[],conclusion='没有找到相关数据',sql=sql)
    head=result[0]
    if 'grid_id' in head:
        link['grid']=head['grid_id']
    if 'xzq_name' in head:
        link['focus']=head['xzq_name']
    if 'jd_name' in head:
        link['street']=head['jd_name']
        link['focus']=rows('select xzq_name from grids where jd_name=? limit 1',head['jd_name'])[0]['xzq_name']
    if 'dt' in head:
        link['dt']=head['dt']
    line='slot' in head
    if line:
        head=max(result,key=lambda r:r['kW'] or 0)
        link['slot']=head['slot']
    val=list(head.values())[-1]
    unit=list(head)[-1]
    name=str(list(head.values())[0]) if len(head)>1 else ('、'.join(areas) or '上海市')
    if line:
        name='峰值时段 '+str(head['slot'])
    conclusion=f'{name} · {unit} {val:,.2f}' if val is not None else '没有找到相关数据'
    return dict(rows=result,link=link,sql=sql,conclusion=conclusion,
       chart_type='single' if len(head)==1 else 'line' if line else 'bar_horizontal',
       trace=dict(path='本地规则查询 · DuckDB',params=args,query_ms=round(1000*(time.perf_counter()-start),1)))


app.include_router(api)
