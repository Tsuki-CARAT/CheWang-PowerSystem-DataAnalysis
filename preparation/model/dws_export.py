"""Read-only Hive metadata and HDFS input. Apply the checked-in DWS view SQL with Spark."""
from pathlib import Path
import json,sys,re,hashlib
from pyspark.sql import SparkSession,functions as F
sp=SparkSession.builder.appName('CPW-DWS-training-snapshot').getOrCreate()
sp.sparkContext.setLogLevel('ERROR')
j=sp._jvm
p=j.java.util.Properties()
p.setProperty('user','spark')
c=j.org.apache.hive.jdbc.HiveDriver().connect('jdbc:hive2://hiveserver2:10000/cpw_dws',p)
def query(q):
    s=c.createStatement()
    try:
        r=s.executeQuery(q)
        n=r.getMetaData().getColumnCount()
        rows=[]
        while r.next():rows.append([(r.getString(i+1) or '').strip() for i in range(n)])
        return rows
    finally:s.close()
dst=Path(sys.argv[1])
dst.mkdir(exist_ok=False)
base=Path('/warehouse')
views=(base/'dws_views.sql').read_text(encoding='utf8')
mapping=json.loads((base/'dws_channels.json').read_text(encoding='utf8'))
aliases=[r['hive_alias'] for r in mapping]
physical=[r['field'] for r in mapping]
loc=next(v for k,v,*_ in query('DESCRIBE FORMATTED dws_panel') if k=='Location:')
assert loc.rstrip('/')=='hdfs://namenode:8020/cpw/dws/dws_panel'
days=['2026090'+str(d) for d in range(1,8)]
assert sorted(r[0] for r in query('SHOW PARTITIONS dws_panel'))==['dt='+d for d in days]
spec={}
for name,cols in [('dws_model_82',['dt','grid_id','data_date','slot','p96','time_idx']+aliases),
                  ('dws_target_h1',['dt','grid_id','slot','time_idx','input_time_idx','target_kw','split_name'])]:
    names=[r[0] for r in query('DESCRIBE '+name) if r[0] and not r[0].startswith('#')]
    assert names==cols,(name,names[:8],len(names))
    detail=query('DESCRIBE FORMATTED '+name)
    start=next(i for i,r in enumerate(detail) if r[0]=='Original Query:')
    end=next(i for i,r in enumerate(detail) if r[0]=='Expanded Query:')
    orig='\n'.join([detail[start][1]]+[r[2] for r in detail[start+1:end]])
    compiled=views.split('cpw_dws.'+name+' AS',1)[1].split(';',1)[0].strip()
    print(name,len(orig),len(compiled),orig[:100],flush=True)
    if ' '.join(orig.split())!=' '.join(compiled.replace('`','').split()):
        raise ValueError((orig[-120:],compiled[-120:]))
    spec[name]=orig
c.close()
src=sp.read.orc(loc)
src.createOrReplaceTempView('panel')
def view(n):
    return sp.sql(spec[n].replace('cpw_dws.dws_panel','panel'))
features=view('dws_model_82')
labels=view('dws_target_h1')
keys=['grid_id','dt','slot','time_idx']
quality=['dirty','missing_power','missing_pile','missing_vehicle','missing_15min','fault_window','capacity_kw','pile_cnt','normal_capacity_kw','normal_pile_cnt']
# Separate exports avoid a wide join. Validate alignment again on the host.
for n,df in [('x',features),('y',labels),('quality',src.select(*(keys+quality)))]:
    df.repartition(7,'dt').write.partitionBy('dt').parquet(str(dst/n))
    print('WROTE',n,flush=True)
manifest=dict(spark=sp.version,location=loc,days=days,views=spec,view_sha256=hashlib.sha256(views.encode()).hexdigest())
(dst/'source.json').write_text(json.dumps(manifest,indent=2),encoding='utf8')
sp.stop()