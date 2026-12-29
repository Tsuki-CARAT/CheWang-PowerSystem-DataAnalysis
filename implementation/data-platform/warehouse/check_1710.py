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
def differences(a,b,keys):
    from functools import reduce
    cond=reduce(lambda x,y:x&y,[F.col("a."+k).eqNullSafe(F.col("b."+k)) for k in keys])
    joined=a.withColumn("_seen",F.lit(1)).alias("a").join(b.withColumn("_seen",F.lit(1)).alias("b"),cond,"full")
    aggs=[F.count("*").alias("pairs"),F.sum(F.col("a._seen").isNull().cast("int")+
            F.col("b._seen").isNull().cast("int")).alias("absent")]
    for k,t in a.dtypes:
        x,y=F.col("a."+k),F.col("b."+k)
        bad=~x.eqNullSafe(y)
        if t=="double":
            aggs.append(F.max(F.abs(x-y)).alias("delta_"+k))
            bad=bad & (x.isNull()|y.isNull()|(F.abs(x-y)>1e-8))
        aggs.append(F.sum(bad.cast("int")).alias("bad_"+k))
    return {k:v for k,v in joined.agg(*aggs).first().asDict().items() if v}


qa=base+"/tmp/"+tag
expected={"dim_grid_capacity":{"all":28110},"dim_street":{"all":226}}
keys={"dim_grid_capacity":["grid_id"],"dim_street":["xzq_name","jd_name"]}
for r in csv.DictReader(read("ads_audit.csv").splitlines()):
    name=r["table"]
    check(re.fullmatch("ads_[a-z0-9_]+",name),name)
    expected.setdefault(name,{})[r["dt"]]=int(r["expected"])
    keys[name]=r["key_within_dt"].replace("coalesce(xzq_name,'-')","xzq_name").split(",")
    if "dt" not in keys[name]:keys[name].append("dt")

def sums(df,name):
    missing=sum(F.col(k).isNull().cast("long") for k in df.columns)
    mask=F.xxhash64(*[F.col(k).isNull() for k in df.columns])
    stats=df.groupBy("dt").agg(F.count("*").alias("rows"),
        F.countDistinct(F.struct(*keys[name])).alias("unique"),
        F.sum(missing).alias("nulls"),
        F.sum(F.xxhash64(*df.columns,mask).cast("decimal(30,0)")).alias("digest"),
        F.sum(mask.cast("decimal(30,0)")).alias("null_digest"))
    return {r.dt:[int(x) for x in r[1:]] for r in stats.collect()}

def fetch(prefix,name):
    df=spark.read.orc(prefix+"/"+name)
    if name.startswith("dim_"):df=df.withColumn("dt",F.lit("all"))
    return df

def compare(name):
    a=fetch(qa,name)
    b=fetch(base+"/cpw/"+name[:3],name)
    check(a.dtypes==b.dtypes,name+" schema")
    s,t=sums(a,name),sums(b,name)
    exact=s==t
    detail={} if exact else differences(a,b,keys[name])
    ok=(set(s)==set(t)==set(expected[name]) and all(
        s[d][:2]==t[d][:2]==[n,n] and s[d][2]==t[d][2] and s[d][4]==t[d][4] for d,n in expected[name].items())
        and (exact or (detail["pairs"]==sum(expected[name].values())
        and not any(k.startswith("bad_") or k=="absent" for k in detail))))
    emit(table=name,trial=s,original=t,detail=detail,exact=exact,ok=ok)
    return ok

def energy():
    loads=fetch(qa,"ads_grid_15min").groupBy("dt","slot").agg(
        F.sum("charge_load").alias("kw"),F.sum("missing_15min").alias("missing"),
        F.sum("dirty").alias("dirty"))
    recomputed=loads.groupBy("dt").agg((F.sum("kw")*.25).alias("energy_kwh"),F.max("kw").alias("peak_kw"),
        F.sum("missing").alias("missing_15min"),F.sum("dirty").alias("dirty"))
    detail=differences(recomputed,fetch(qa,"ads_kpi").select(*recomputed.columns),["dt"])
    emit(kpi=[x.asDict() for x in recomputed.orderBy("dt").collect()],detail=detail)
    check(detail["pairs"]==7 and not any(k.startswith("bad_") or k=="absent" for k in detail),detail)

def failure():
    # New HDFS snapshot, emulate a process failure after six complete days.
    test=dest+"/recovery_"+str(time.time_ns())
    tmp=test+"/building"
    ready=test+"/verified"
    def promote():
        check(sums(spark.read.orc(tmp),"ads_kpi")==sums(fetch(qa,"ads_kpi"),"ads_kpi"),"incomplete")
        check(not fs.exists(p(ready)) and fs.rename(p(tmp),p(ready)),"publish")
    def day(i):
        part="/dt=2026090"+str(i)
        copy(qa+"/ads_kpi"+part,tmp+part)
    for i in range(1,7):day(i)
    try:promote()
    except ValueError as e:
        check(str(e)=="incomplete" and not fs.exists(p(ready)),"failure barrier")
    else:raise ValueError("partial publication accepted")
    day(7)
    promote()
    check(not fs.exists(p(tmp)) and spark.read.orc(ready).count()==7,"recovery")
    emit(rejected_days=6,recovered_days=7,recovery_path=ready)

try:
    check(json.loads(read(tag+"/hive.json"))["status"]=="written","Hive incomplete")
    passed=[compare(name) for name in expected]
    check(all(passed) and len(passed)==12,"check ADS differences")
    energy()
    failure()
    emit(verified=True)
finally:spark.stop()
