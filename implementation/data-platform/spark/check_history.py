"""Read-only Hive -> cpw_app comparison. No calls to the history publisher."""
import json
from pathlib import Path
from sync import (keys, indexes, owner, now, emit, sql, mysql, hive, spark, source,
                  digest, readback, expect, check)
FORECAST=['ads_forecast','ads_forecast_series','ads_forecast_metrics']
def require(ok,detail):
    if not ok:raise ValueError(detail)
def index_info():
    info={}
    for name,index,cols in sql("""SELECT table_name,index_name,group_concat(column_name order by seq_in_index separator ' ')
     FROM information_schema.statistics WHERE table_schema='cpw_app' GROUP BY table_name,index_name"""):
        info.setdefault(name,{})[index]=cols
    return info
def lock():
    require(sql("SELECT GET_LOCK('cpw_app_history_sync',0)")==[['1']],'another sync is running')
def inspect():
    lock()
    inv=dict(sql("SELECT table_name,table_comment FROM information_schema.tables WHERE table_schema='cpw_app'"))
    emit('cpw_app tables',sorted(inv))
    out=dict(start=now(),spark=spark.version,tables={},inventory=sorted(inv))
    for name in FORECAST:
        if name in inv:
            emit('existing forecast',name,sql('SELECT COUNT(*) FROM '+name))
            require(inv[name]=='cpw_spark_forecast_v1','preexisting forecast table: '+name)
    idx=index_info()
    for name,pk in keys.items():
        require(inv.get(name)==owner,'history ownership: '+name)
        require(idx[name]['PRIMARY']==pk and set(indexes.get(name,[]))<=set(idx[name].values()),'index '+name)
    for name in keys:
        emit('checking',name)
        df=source(name)
        a=digest(df)
        require({dt:v[0] for dt,v in a.items()}==expect[name],name)
        b=readback(name,df)
        check(name,b,a)
        out['tables'][name]=dict(status='unchanged',indexes=idx[name],source=a,mysql=b)
        emit('unchanged',name,sum(x[0] for x in a.values()))
    out['end']=now()
    out['passed']=True
    Path('/tmp/step16_history.json').write_text(json.dumps(out,indent=2))
    emit('history parity confirmed',len(keys),sum(sum(x.values()) for x in expect.values()))
if __name__=='__main__':
    try:inspect()
    finally:
        hive.close();mysql.close();spark.stop()