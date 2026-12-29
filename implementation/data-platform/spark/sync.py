"""CPW full-week history delivery. Hive metadata -> Spark ORC -> verified MySQL snapshot."""
import csv, json, os, re, time, uuid
from pathlib import Path
from datetime import datetime,timezone
from pyspark.sql import SparkSession,functions as F

keys={
'ads_kpi':'dt','ads_quality':'dt slot','ads_pile_structure':'dt pile_group',
'ads_district_supply':'dt xzq_name','ads_street_daily':'dt xzq_name jd_name',
'ads_region_series':'dt scope region_key slot','ads_street_series':'dt xzq_name jd_name slot',
'ads_grid_heatmap':'dt grid_id','ads_grid_gap':'dt grid_id','ads_grid_15min':'dt slot grid_id'}
indexes={'ads_grid_15min':['grid_id dt slot','dt xzq_name slot'],'ads_grid_gap':['dt gap_rank','dt idle_rank','dt pile_cnt gap_rank'],
'ads_street_daily':['dt city_rank','dt xzq_name district_rank'],'ads_grid_heatmap':['dt xzq_name jd_name'],
'ads_district_supply':['dt energy_rank']}
owner='cpw_spark_history_v1'
root=Path('/warehouse')
days=['2026090'+str(i) for i in range(1,8)]
expect={name:{} for name in keys}
with (root/'ads_audit.csv').open(encoding='utf-8-sig') as f:
    for r in csv.DictReader(f):
        assert int(r['rows'])==int(r['unique_keys'])==int(r['expected'])
        expect[r['table']][r['dt']]=int(r['expected'])
assert all(sorted(r)==days for r in expect.values())
assert not json.loads((root/'ads_week.json').read_text())['errors']
spark=SparkSession.builder.appName('CPW-ads-mysql').getOrCreate()
spark.sparkContext.setLogLevel('ERROR')
j=spark._jvm
url='jdbc:mysql://mysql:3306/cpw_app?sslMode=REQUIRED&rewriteBatchedStatements=true&useServerPrepStmts=false&characterEncoding=UTF-8&connectionTimeZone=Asia/Shanghai&connectTimeout=10000&socketTimeout=1200000'
props={'user':'cpw_app_user','password':Path('/run/secrets/cpw_app_password').read_text().strip(),'driver':'com.mysql.cj.jdbc.Driver'}
def properties(obj):
    p=j.java.util.Properties()
    for k,v in obj.items():p.setProperty(k,v)
    return p
mysql=j.com.mysql.cj.jdbc.Driver().connect(url,properties(props))
hive=j.org.apache.hive.jdbc.HiveDriver().connect('jdbc:hive2://hiveserver2:10000/cpw_ads',properties({'user':'spark'}))
def sql(q,con=mysql):
    s=con.createStatement()
    try:
        if not s.execute(q):return []
        rs=s.getResultSet()
        n=rs.getMetaData().getColumnCount()
        result=[]
        while rs.next():result.append([rs.getString(i+1) for i in range(n)])
        return result
    finally:s.close()
def quoted(cols):
    return ','.join('~'+x+'~' for x in cols).replace('~',chr(96))
def ddl(name,df):
    pk=keys[name].split()
    fields=[]
    for col,typ in df.dtypes:
        assert re.fullmatch('[a-z_0-9]+',col)
        t={'int':'INT','bigint':'BIGINT','double':'DOUBLE','string':'VARCHAR(96)'}[typ]
        if col=='dt':t='CHAR(8)'
        if col=='p96':t='CHAR(5)'
        if col=='grid_id':t='VARCHAR(32)'
        if col=='scope':t='VARCHAR(12)'
        fields.append(quoted([col])+' '+t+(' NOT NULL' if col in pk else ' NULL'))
    fields.append('PRIMARY KEY ('+quoted(pk)+')')
    for i,cols in enumerate(indexes.get(name,[])):fields.append(f'INDEX idx_{i} ('+quoted(cols.split())+')')
    return 'CREATE TABLE '+name+' (\n  '+',\n  '.join(fields)+f"\n) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin COMMENT='{owner}'"
def source(name):
    parts=sql('SHOW PARTITIONS '+name,hive)
    if sorted(x[0] for x in parts)!=['dt='+d for d in days]:raise ValueError((name,parts))
    meta=sql('DESCRIBE FORMATTED '+name,hive)
    location=next(r[1].strip().rstrip('/') for r in meta if (r[0] or '').strip()=='Location:')
    if location!='hdfs://namenode:8020/cpw/ads/'+name:raise ValueError(location)
    df=spark.read.option('basePath',location).orc([location+'/dt='+day for day in days])
    if name=='ads_region_series':
        df=df.withColumn('region_key',F.coalesce('xzq_name',F.lit('')))
    return df
def digest(df):
    h=F.xxhash64(*[F.col(n) for n in df.columns],F.concat(*[F.col(n).isNull().cast('int').cast('string') for n in df.columns]))
    rows=df.select('dt',h.alias('h')).groupBy('dt').agg(F.count('*'),F.sum(F.col('h').cast('decimal(30,0)')),F.min('h'),F.max('h')).collect()
    return {r[0]:[int(x) for x in r[1:]] for r in rows}
def readback(tbl,df):
    # Restrict result sizes even if a different driver buffers a complete result set.
    preds=['1=1']
    if tbl.endswith('15min') or 'grid_15min' in tbl:
        preds=[f"dt='{d}' AND slot BETWEEN {i} AND {i+7}" for d in days for i in range(1,97,8)]
        preds.append("dt NOT IN ("+','.join(repr(d) for d in days)+") OR slot NOT BETWEEN 1 AND 96")
    streaming=url.replace('useServerPrepStmts=false','useServerPrepStmts=true&useCursorFetch=true')
    back=spark.read.jdbc(streaming,tbl,predicates=preds,properties={**props,'fetchsize':'3000'}).select(*df.columns)
    if df.dtypes!=back.dtypes:raise TypeError((tbl,df.dtypes,back.dtypes))
    return digest(back)
def check(name,actual,reference):
    if actual!=reference:
        raise ValueError((name,'checksum mismatch',[(d,actual.get(d),reference.get(d)) for d in reference if reference[d]!=actual.get(d)][:2]))
def emit(*s):print('CPW',*s,flush=True)
def now():return datetime.now(timezone.utc).isoformat()
def job():
    if sql("SELECT GET_LOCK('cpw_app_history_sync',0)")!=[['1']]:raise RuntimeError('sync already active')
    resume=os.getenv('CPW_RESUME','')
    if resume and not re.fullmatch('[0-9a-f]{10}',resume):raise ValueError('invalid run id')
    suffix=resume or uuid.uuid4().hex[:10]
    evidence={'start':now(),'spark':spark.version,'run':suffix,'tables':{}}
    present=dict(sql("SELECT table_name,table_comment FROM information_schema.tables WHERE table_schema='cpw_app'"))
    for n in keys:
        if n in present and present[n]!=owner:raise ValueError('unmanaged target: '+n)
    rename=[]
    backup=[]
    schemas=[]
    for name in keys:
        t=time.monotonic()
        emit('source',name)
        df=source(name)
        schema=ddl(name,df)
        schemas.append(schema+';')
        reference=digest(df)
        if {k:v[0] for k,v in reference.items()}!=expect[name]:raise ValueError(('invalid count',name))
        out={'columns':df.columns,'primary_key':keys[name],'source':reference}
        evidence['tables'][name]=out
        if name in present:
            actual=readback(name,df)
            if actual==reference:
                out.update(status='unchanged',mysql=actual)
                emit('unchanged',name,round(time.monotonic()-t,1))
                continue
        stage='sync_'+name+'_'+suffix
        if stage in present:
            if not resume or present[stage]!=owner:raise ValueError(stage)
            emit('resume',stage)
        else:
            sql(schema.replace('CREATE TABLE '+name,'CREATE TABLE '+stage,1))
            if name=='ads_grid_15min':
                data=df.repartition(4,'dt','slot').sortWithinPartitions(*keys[name].split())
            else:data=df.coalesce(1).sortWithinPartitions(*keys[name].split())
            emit('write',stage)
            data.write.jdbc(url,stage,mode='append',properties={**props,'batchsize':'1500','isolationLevel':'READ_COMMITTED'})
        emit('readback',stage)
        actual=readback(stage,df)
        check(name,actual,reference)
        out.update(status='staged',mysql=actual)
        if name in present:
            old='prior_'+name+'_'+suffix
            backup.append(old)
            rename.append(name+' TO '+old)
        rename.append(stage+' TO '+name)
        emit('verified',name,sum(expect[name].values()),round(time.monotonic()-t,1))
    if rename:
        sql("SET SESSION lock_wait_timeout=30")
        sql('RENAME TABLE '+','.join(rename))
        for item in evidence['tables'].values():
            if item['status']=='staged':item['status']='published'
    for name in keys:
        counts=dict(sql('SELECT dt, COUNT(*) FROM '+name+' GROUP BY dt'))
        if {k:int(v) for k,v in counts.items()}!=expect[name]:raise ValueError(name)
        evidence['tables'][name]['published_counts']=counts
    evidence['kpi']=sql("SELECT dt,energy_kwh,peak_kw,peak_slot,load_ratio,fault_rate_all,fault_rate_piled FROM ads_kpi ORDER BY dt")
    evidence['district']=sql("SELECT xzq_name,energy_kwh FROM ads_district_supply WHERE dt='20260907' AND energy_rank=1")
    evidence['backup']=backup
    evidence['end']=now()
    Path('/tmp/cpw_schema.sql').write_text('\n'.join(schemas))
    Path('/tmp/cpw_sync.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2))
    emit('SUCCESS',suffix,len(keys),sum(sum(e.values()) for e in expect.values()),'replaced',len(rename)-len(backup))
if __name__=='__main__':
    try:job()
    finally:
        hive.close()
        mysql.close()
        spark.stop()
