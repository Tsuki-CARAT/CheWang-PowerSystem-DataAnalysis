"""Publish the verified H1 cut only. Existing tables are compared, never replaced."""
import hashlib,json,math,re,uuid,os
from pathlib import Path
from pyspark.sql import functions as F

from sync import (sql,quoted,url,props,spark,hive,mysql,now,digest,emit,root)
from check_history import require,index_info,lock,FORECAST
dt='20260907'
owner='cpw_spark_forecast_v1'
keys={'ads_forecast':'grid_id data_date slot horizon','ads_forecast_series':'data_date slot horizon',
      'ads_forecast_metrics':'data_date horizon model_version'}
indexes={'ads_forecast':{'uq_grid_slot':'grid_id data_date slot','ix_time':'data_date slot grid_id','ix_dt':'dt slot grid_id'},
         'ads_forecast_series':{'ix_dt':'dt slot'},'ads_forecast_metrics':{'ix_dt':'dt horizon'}}
aliases={'charge_load':'charge_load_kw','pred_load':'charge_load_kw','actual_load':'actual_kw',
         'pv_gen':'NULL','station_load':'NULL'}
sizes={'grid_id':32,'p96':5,'source':128,'model_version':80,'trained_at':48,'updated_at':48}
def ddl(table,df):
    pk=keys[table].split()
    parts=[]
    for col,typ in df.dtypes:
        require(re.fullmatch('[a-z_0-9]+',col),col)
        if typ=='string':
            if col=='dt':kind='CHAR(8)'
            elif col=='report':kind='LONGTEXT'
            else:kind=f'VARCHAR({sizes[col]})'
        else:kind={'date':'DATE','double':'DOUBLE','int':'INT'}[typ]
        parts.append(quoted([col])+' '+kind+(' NULL' if col=='actual_kw' else ' NOT NULL'))
    if table=='ads_forecast':
        for alias,expr in aliases.items():
            parts.append(alias+' DOUBLE GENERATED ALWAYS AS ('+expr+') VIRTUAL')
        parts.append('CHECK (horizon=1 AND placeholder=0 AND charge_load_kw>=0 AND slot BETWEEN 1 AND 96)')
    parts.append('PRIMARY KEY ('+quoted(pk)+')')
    for idx,cols in indexes[table].items():
        parts.append(('UNIQUE ' if idx.startswith('uq_') else '')+'INDEX '+idx+' ('+quoted(cols.split())+')')
    return 'CREATE TABLE '+table+' (\n  '+',\n  '.join(parts)+f"\n) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin COMMENT='{owner}'"

def source(name,audit):
    path='hdfs://namenode:8020/cpw/ads/'+name
    require([v[0].strip() for v in sql('SHOW PARTITIONS '+name,hive)]==['dt='+dt],name+' scope')
    rows=sql("DESCRIBE FORMATTED "+name+" PARTITION (dt='"+dt+"')",hive)
    part=next(r[1].strip().rstrip('/') for r in rows if (r[0] or '').strip()=='Location:')
    require(part==path+'/dt='+dt,'Hive partition path')
    hashes=spark.read.format('binaryFile').load(part).select(F.sha2('content',256)).collect()
    require([r[0] for r in hashes]==[audit['repeat']['sha256'][name]],'unapproved ORC '+name)
    df=spark.read.option('basePath',path).orc(part)
    require(df.where("data_date <> DATE '2026-09-07' OR horizon <> 1 OR model_version <> 'cpw-swin-v5'").count()==0,name+' scope')
    return df

def verify_table(tbl,name,df,ref):
    idx=index_info().get(tbl,{})
    require(idx=={'PRIMARY':keys[name],**indexes[name]},(tbl,idx))
    parts=['1=1']
    if name=='ads_forecast':
        parts=[f"dt='20260907' AND slot BETWEEN {i} AND {i+7}" for i in range(1,97,8)]+["dt<>'20260907' OR slot NOT BETWEEN 1 AND 96"]
    stream=url.replace('useServerPrepStmts=false','useServerPrepStmts=true&useCursorFetch=true')
    back=spark.read.jdbc(stream,tbl,predicates=parts,properties={**props,'fetchsize':'2500'}).select(*df.columns)
    require(df.dtypes==back.dtypes,(name,df.dtypes,back.dtypes))
    path='file:///tmp/cpw_verify_'+uuid.uuid4().hex
    back.write.mode('errorifexists').parquet(path)
    emit('readback snapshot ready',tbl)
    snapshot=spark.read.parquet(path).select(*df.columns)
    actual=digest(snapshot)
    require(actual==ref,(name,actual,ref))
    emit('column checksums match',tbl)
    require(not df.exceptAll(snapshot).take(1) and not snapshot.exceptAll(df).take(1),'row mismatch '+tbl)
    return dict(mysql=actual,indexes=idx,full_comparison=True)

def metrics(names,audit):
    t,s,m=[names[n] for n in FORECAST]
    summary=sql(f"""SELECT COUNT(*),COUNT(actual_kw),SUM(placeholder),SUM(scored),
        SUM(ABS(charge_load_kw-actual_kw))/SUM(ABS(actual_kw)),AVG(ABS(charge_load_kw-actual_kw)),
        SQRT(AVG(POW(charge_load_kw-actual_kw,2))),
        SUM(IF((charge_load <=> charge_load_kw) AND (pred_load <=> charge_load_kw)
           AND (actual_load <=> actual_kw) AND pv_gen IS NULL AND station_load IS NULL
           AND time_idx=575+slot AND scored=(actual_kw IS NOT NULL)
           AND lower_kw<=charge_load_kw AND upper_kw>=charge_load_kw,0,1))
        FROM {t}""")[0]
    ref=audit['second']
    require(summary[:4]==['480000','451070','0','451070'] and summary[7]=='0',summary)
    saved=sql(f"""SELECT wape,mae,rmse,baseline_wape,n_scored,JSON_UNQUOTE(JSON_EXTRACT(report,'$.training.weight_sha'))
                  FROM {m}""")[0]
    for i,k in enumerate(['wape','mae','rmse','baseline_wape']):
        for v in ([saved[i],summary[4+i]] if i<3 else [saved[i]]):
            require(math.isclose(float(v),ref[k],abs_tol=1e-8),k)
    require(saved[4:]==['451070',ref['weight_sha']],saved)
    slots=sql(f"""SELECT COUNT(*),SUM(IF(g.n=5000 AND g.sc=s.n_scored AND s.n_predicted=5000
            AND ABS(g.p-s.pred_sum)<0.0001 AND ABS(g.a-s.actual_sum)<0.0001,0,1))
            FROM (SELECT slot,COUNT(DISTINCT grid_id) AS n,SUM(scored) AS sc,
               SUM(IF(scored=1,charge_load_kw,0)) AS p,SUM(actual_kw) AS a FROM {t} GROUP BY slot) g
            JOIN {s} s ON g.slot=s.slot""")
    require(slots==[['96','0']],slots)
    return dict(rows=480000,slots=96,valid=451070,placeholder=0,wape=float(summary[4]),mae=float(summary[5]),
        rmse=float(summary[6]),baseline_wape=float(saved[3]),weight_sha=saved[5],invalid_slots=0)

def publish():
    spark.conf.set('spark.sql.adaptive.enabled','false')
    lock()
    resume=os.getenv('CPW_FORECAST_RESUME','')
    require(not resume or re.fullmatch('[0-9a-f]{10}',resume),'invalid resume id')
    uid=resume or uuid.uuid4().hex[:10]
    audit=json.loads((root/'forecast_verified.json').read_text())
    require(audit['passed'] and audit['dt']==dt and audit['first']['rows']==[480000,96,1],'Hive audit')
    history=json.loads(Path('/tmp/step16_history.json').read_text())
    require(history['passed'] and len(history['tables'])==10,'history not confirmed')
    out=dict(start=now(),run=uid,spark=spark.version,dt=dt,history_checked=history['end'],tables={},
             script_sha=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    present=dict(sql("SELECT table_name,table_comment FROM information_schema.tables WHERE table_schema='cpw_app'"))
    exists=set(FORECAST)&present.keys()
    require(not exists or exists==set(FORECAST),'partial forecast release, stop')
    require(all(present[t]==owner for t in exists),'preexisting tables, stop')
    data={};schemas=[]
    for i,name in enumerate(FORECAST):
        df=source(name,audit)
        ref=digest(df)
        require(list(ref)==[dt] and ref[dt][0]==audit['first']['rows'][i],name)
        data[name]=df
        out['tables'][name]=dict(source=ref,fields=df.columns,orc_sha=audit['repeat']['sha256'][name])
        schemas.append(ddl(name,df)+';')
        emit('verified Hive',name,ref[dt][0])
    names={t:t if exists else 'stg_'+t+'_'+uid for t in FORECAST}
    for name,df in data.items():
        target=names[name]
        if not exists and target in present:
            require(resume and present[target]==owner,'staging conflict '+target)
            emit('resume verification',target)
        elif not exists:
            emit('write stage',target)
            sql(ddl(name,df).replace('CREATE TABLE '+name,'CREATE TABLE '+target,1))
            batch=df.repartition(4,'slot') if name=='ads_forecast' else df.coalesce(1)
            batch.sortWithinPartitions(*keys[name].split()).write.jdbc(url,target,mode='append',
                properties={**props,'batchsize':'1000','isolationLevel':'READ_COMMITTED'})
        emit('read back',target)
        record=out['tables'][name]
        record.update(verify_table(target,name,df,record['source']))
        emit('full parity',name)
    out['before']=metrics(names,audit)
    if not exists:
        sql('SET SESSION lock_wait_timeout=30')
        sql('RENAME TABLE '+','.join(v+' TO '+k for k,v in names.items()))
    out['action']='unchanged' if exists else 'published'
    out['after']=metrics({t:t for t in FORECAST},audit)
    for name in FORECAST:
        require(int(sql('SELECT COUNT(*) FROM '+name)[0][0])==out['tables'][name]['source'][dt][0],name)
    out['kpi']=sql("SELECT dt,energy_kwh,peak_kw,peak_slot FROM ads_kpi WHERE dt='20260907'")
    out['district']=sql("SELECT xzq_name,energy_kwh FROM ads_district_supply WHERE dt='20260907' AND energy_rank=1")
    out['gap']=sql("SELECT grid_id,gap_score FROM ads_grid_gap WHERE dt='20260907' AND gap_rank=1")
    out['end']=now()
    out['passed']=True
    Path('/tmp/cpw_forecast_schema.sql').write_text('\n'.join(schemas))
    Path('/tmp/cpw_forecast_'+uid+'.json').write_text(json.dumps(out,indent=2,ensure_ascii=False))
    emit('SUCCESS',uid,out['action'],out['after'])
if __name__=='__main__':
    try:publish()
    finally:
        hive.close();mysql.close();spark.stop()
