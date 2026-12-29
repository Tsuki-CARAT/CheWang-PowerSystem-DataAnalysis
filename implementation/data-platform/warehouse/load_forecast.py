"""Local Docker ADS import for the verified 20260907 v5 cut. No overwrites."""
import datetime,hashlib,json,re,subprocess,sys,uuid
from pathlib import Path
from load_dwd import HERE,ROOT,HS,execute,preamble,proc
V=ROOT/'preparation/model/runs/p4-dws-v5/validated'
ORC=V/'hive_orc'
DT='20260907'
BASE='/cpw/ads/'
SP='cpw-spark'
TABLES={'ads_forecast':(480000,'grid_id data_date slot horizon'),
        'ads_forecast_series':(96,'data_date slot horizon'),
        'ads_forecast_metrics':(1,'data_date horizon model_version')}
def check(test,name):
    if not test:raise ValueError(str(name))
def digest(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def read(f):return json.loads(f.read_text(encoding='utf8'))
def save(f,obj):f.write_text(json.dumps(obj,indent=2,ensure_ascii=False,allow_nan=False),encoding='utf8')
def inputs():
    m=read(V/'stage_manifest.json')
    v=read(V/'verified.json')
    ddl=HERE/'ads_ddl.sql'
    check(v['passed'] and v['stage_sha']==digest(V/'stage_manifest.json') and v['stage_sha']=='63dc369943ed2ba5e04f98a44f6cefbd212656c2242d3271fe9fc9c0e8263cad','not approved cut')
    check(digest(ddl)==m['ddl_sha'] and m['dt']==DT,'schema')
    for rel,h in m['files'].items():check(digest(V/rel)==h,rel)
    spec={}
    for t,(n,k) in TABLES.items():
        s=ddl.read_text(encoding='utf8').split('cpw_ads.'+t+' (',1)[1].split(') PARTITIONED',1)[0]
        types=[[a,b.lower()] for a,b in re.findall(r'[\x60](\w+)[\x60] (\w+)',s)]
        rel=f'stage/{t}/dt={DT}/data.parquet'
        check(v['tables'][t]==n,t)
        spec[t]=dict(schema=types,sha256=m['files'][rel],path=rel,rows=n,key=k.split())
    return spec
def convert():
    spec=inputs()
    check(not ORC.exists(),'ORC already prepared')
    uid='/tmp/cpw-forecast-'+uuid.uuid4().hex
    proc(['docker','exec',SP,'mkdir',uid])
    proc(['docker','exec','-i',SP,'tee',uid+'/spec.json'],json.dumps(spec).encode())
    for t,item in spec.items():
        proc(['docker','cp',str(V/item['path']),SP+':'+uid+'/'+t+'.parquet'])
    print('Parquet SHA and stage verified, starting Spark',flush=True)
    cmd=['docker','exec',SP,'/opt/spark/bin/spark-submit','--master','local[4]','--driver-memory','2304m',
         '--conf','spark.ui.enabled=false','--conf','spark.sql.shuffle.partitions=6',
         '--conf','spark.sql.session.timeZone=Asia/Shanghai','--conf','spark.ui.showConsoleProgress=false',
         '/warehouse/forecast_orc.py',uid]
    log=proc(cmd,timeout=600)
    print(log[-600:],flush=True)
    hashes={t:h for t,h in re.findall(r'ORC_OK (\w+) \d+ ([0-9a-f]{64})',log)}
    check(set(hashes)==set(TABLES),'not all tables converted')
    proc(['docker','cp',SP+':'+uid+'/orc',str(ORC)])
    for t,h in hashes.items():
        files=list((ORC/t).glob('*.orc'))
        check(len(files)==1 and digest(files[0])==h,t)
    save(ORC/'receipt.json',dict(hashes=hashes,source=digest(V/'stage_manifest.json'),spark=digest(HERE/'forecast_orc.py')))
    print('Converted',hashes,flush=True)

def hdfs(*args):
    return subprocess.run(['docker','exec',HS,'/opt/hadoop/bin/hdfs','dfs',*args],
                          check=True,capture_output=True,timeout=120).stdout
def target(t):return BASE+t+'/dt='+DT
def inventory(spec,hashes):
    query='\n'.join(f"SELECT 'START_{t}'; SHOW CREATE TABLE cpw_ads.{t}; SHOW PARTITIONS cpw_ads.{t} PARTITION (dt='{DT}'); SELECT 'END_{t}';" for t in TABLES)
    raw=execute(query)
    paths=hdfs('-ls','-R',*[BASE+t for t in TABLES]).decode()
    paths=[line.split()[-1] for line in paths.splitlines() if line.startswith(('-','d'))]
    state={}
    for t in TABLES:
        section=raw.split('START_'+t+'\n',1)[1].split('END_'+t+'\n',1)[0]
        loc='hdfs://namenode:8020'+BASE+t
        actual=re.findall(r'[\x60](\w+)[\x60] (\w+)',section.split('PARTITIONED BY',1)[0])
        check([list(z) for z in actual]==spec[t]['schema'] and "'"+loc+"'" in section and 'OrcInputFormat' in section,t+' live DDL')
        valid='dt='+DT in section.splitlines()
        partition=target(t)
        data=partition+'/swin-v5.orc'
        found={p for p in paths if p==partition or p.startswith(partition+'/')}
        if not valid and not found:state[t]='empty'
        elif valid and found=={partition,data}:
            check(hashlib.sha256(hdfs('-cat',data)).hexdigest()==hashes[t],'HDFS data conflict '+t)
            state[t]='identical'
        else:raise RuntimeError('Existing data or partition conflict '+t+str(found))
    check(len(set(state.values()))==1,'Partial publication, inspect before continuing')
    if 'identical' in state.values():
        details=execute('\n'.join(f"DESCRIBE FORMATTED cpw_ads.{t} PARTITION (dt='{DT}');" for t in TABLES))
        for t in TABLES:check('hdfs://namenode:8020'+target(t) in details,'unexpected partition '+t)
    return state

def publish():
    spec=inputs()
    receipt=read(ORC/'receipt.json')
    check(receipt['source']==digest(V/'stage_manifest.json') and receipt['spark']==digest(HERE/'forecast_orc.py'),'receipt')
    hashes=receipt['hashes']
    files={}
    for t in TABLES:
        f,=list((ORC/t).glob('*.orc'))
        check(digest(f)==hashes[t],t)
        files[t]=f
    state=inventory(spec,hashes)
    print('Preflight',state,flush=True)
    if all(s=='empty' for s in state.values()):
        uid='/tmp/cpw-forecast-'+uuid.uuid4().hex
        proc(['docker','exec',HS,'mkdir',uid])
        for t,f in files.items():
            proc(['docker','cp',str(f),HS+':'+uid+'/'+t+'.orc'])
            check(proc(['docker','exec',HS,'sha256sum',uid+'/'+t+'.orc']).split()[0]==hashes[t],'container copy '+t)
        hdfs('-mkdir',*[target(t) for t in TABLES])
        for t in TABLES:
            path=target(t)+'/swin-v5.orc'
            hdfs('-put',uid+'/'+t+'.orc',path)
            check(hashlib.sha256(hdfs('-cat',path)).hexdigest()==hashes[t],t)
            print('Uploaded and verified',path,flush=True)
        sql='\n'.join(f"ALTER TABLE cpw_ads.{t} ADD PARTITION (dt='{DT}') LOCATION 'hdfs://namenode:8020{target(t)}';" for t in TABLES)
        execute(sql)
        action='added'
    else:action='skip_identical'
    result=dict(action=action,at=datetime.datetime.now(datetime.timezone.utc).isoformat(),before=state,dt=DT,
                source=receipt['source'],sha256=hashes,loader=digest(HERE/'load_forecast.py'))
    with (HERE/'forecast_import.jsonl').open('a',encoding='utf8') as f:print(json.dumps(result),file=f)
    print('Publish',result,flush=True)
if __name__=='__main__':
    if sys.argv[1:]==['convert']:convert()
    elif sys.argv[1:]==['publish']:publish()
    else:raise SystemExit('Expected convert or publish')
