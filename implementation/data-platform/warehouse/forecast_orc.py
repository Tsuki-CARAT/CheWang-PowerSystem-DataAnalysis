"""Spark local conversion. No writes to warehouse tables or HDFS."""
from pathlib import Path
import hashlib,json,sys
from pyspark.sql import SparkSession,functions as F
root=Path(sys.argv[1])
spec=json.loads((root/'spec.json').read_text())
sp=SparkSession.builder.appName('CPW-v5-forecast-ORC').getOrCreate()
sp.sparkContext.setLogLevel('ERROR')
def require(test,reason):
    if not test:raise ValueError(reason)
for table,meta in spec.items():
    f=root/(table+'.parquet')
    require(hashlib.sha256(f.read_bytes()).hexdigest()==meta['sha256'],table)
    frame=sp.read.parquet(f.as_uri())
    require(frame.dtypes==[tuple(x) for x in meta['schema']],(table,frame.dtypes))
    require(frame.count()==meta['rows'] and frame.select(*meta['key']).distinct().count()==meta['rows'],'rows '+table)
    require(frame.where("data_date <> DATE '2026-09-07' OR horizon <> 1 OR model_version <> 'cpw-swin-v5'").count()==0,'scope')
    if table=='ads_forecast':
        require(frame.filter('placeholder <> 0 OR charge_load_kw < 0 OR charge_load_kw IS NULL OR time_idx <> 575+slot OR slot NOT BETWEEN 1 AND 96 OR scored <> IF(actual_kw IS NULL,0,1)').count()==0,'invalid details')
    dest=root/'orc'/table
    frame.coalesce(1).write.mode('errorifexists').option('compression','zstd').orc(dest.as_uri())
    back=sp.read.orc(dest.as_uri())
    require(frame.dtypes==back.dtypes and back.count()==meta['rows'],'schema '+table)
    require(not frame.exceptAll(back).take(1) and not back.exceptAll(frame).take(1),'ORC changed '+table)
    parts=list(dest.glob('part-*.orc'))
    require(len(parts)==1,'file count')
    print('ORC_OK',table,meta['rows'],hashlib.sha256(parts[0].read_bytes()).hexdigest(),flush=True)
sp.stop()