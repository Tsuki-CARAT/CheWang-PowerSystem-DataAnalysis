"""Run in cpw-spark. All writes confined to a unique test subtree under /tmp."""
import csv,json,sys,re,time,hashlib
from pathlib import Path
from pyspark.sql import SparkSession,functions as F

tag=sys.argv[1]
if not re.fullmatch("qa1710_[0-9a-f]{12}",tag): raise ValueError(tag)
root=Path("/warehouse")
base="hdfs://namenode:8020"
dest=base+"/tmp/"+tag+"_spark"
spark=(SparkSession.builder.appName("cpw-1710-"+tag)
    .config("spark.sql.sources.partitionColumnTypeInference.enabled","false")
    .config("spark.sql.shuffle.partitions","12").config("spark.sql.session.timeZone","Asia/Shanghai")
    .config("spark.sql.orc.compression.codec","zstd").getOrCreate())
spark.sparkContext.setLogLevel("ERROR")
j=spark._jvm
conf=spark._jsc.hadoopConfiguration()
p=j.org.apache.hadoop.fs.Path
fs=p(base+"/cpw").getFileSystem(conf)
def check(test,msg):
    if not test:raise ValueError(str(msg))
def emit(**d):
    print("EVIDENCE "+json.dumps(dict(at=time.time(),**d),ensure_ascii=False),flush=True)
def read(name):return (root/name).read_text(encoding="utf-8-sig")
def digest(path):
    f=fs.open(p(path))
    try:return j.org.apache.commons.codec.digest.DigestUtils.sha256Hex(f)
    finally:f.close()
def copy(src,target):
    check(target.startswith(dest+"/") and ".." not in target and not fs.exists(p(target)),target)
    fs.mkdirs(p(target).getParent())
    check(j.org.apache.hadoop.fs.FileUtil.copy(fs,p(src),fs,p(target),False,False,conf),target)
def raw():
    items=json.loads(read("dim_manifest.json"))+json.loads(read("ods_manifest.json"))
    check(len(items)==25,"manifest")
    for a in items:
        src=base+a["hdfs"]
        target=dest+"/raw"+a["hdfs"][4:]
        check(a["hdfs"].startswith(("/cpw/ods/","/cpw/dim/")) and ".." not in src,src)
        h=digest(src)
        check(h==a["sha256"],src)
        action="unchanged"
        if not fs.exists(p(target)):
            copy(src,target)
            action="copied"
        check(digest(target)==h and fs.getFileStatus(p(target)).getLen()==a["size"],target)
        df=spark.read.options(header="true",mode="FAILFAST").csv(target)
        check(len(df.columns)==len(a["columns"]),target)
        df=df.toDF(*a["columns"])
        k=a.get("key",[])
        result=df.agg(F.count("*"),F.count("grid_id") if not k else F.countDistinct(*k)).first()
        check(result[0]==result[1]==a["rows"],(target,result))
        emit(raw=a["hdfs"],sha256=h,rows=result[0],keys_or_grid_nonnull=result[1],action=action)
    emit(raw_done=True)

try:raw()
finally:spark.stop()
