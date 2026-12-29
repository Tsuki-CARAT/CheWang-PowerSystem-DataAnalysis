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


def register(name,df):
    df.createOrReplaceTempView(name)

def sources(day):
    for a in json.loads(read("ods_manifest.json"))+json.loads(read("dim_manifest.json")):
        if a.get("dt",day)!=day or a.get("table","") not in ("","dim_grid","dim_pile_info"):continue
        check(a["hdfs"].startswith(("/cpw/ods/","/cpw/dim/")) and ".." not in a["hdfs"],a["hdfs"])
        df=spark.read.options(header="true",mode="FAILFAST").schema(
            ",".join(chr(96)+k+chr(96)+" STRING" for k in a["columns"])).csv(base+a["hdfs"])
        if "side" in a:
            register("ods_"+a["side"]+"_15min",df.withColumn("dt",F.lit(day)))
        else:register(a["table"],df)
    register("dim_grid_capacity",spark.read.orc(base+"/tmp/"+tag+"/dim_grid_capacity"))

def spec(layer,day):
    pattern=r"INSERT (?:OVERWRITE|INTO) TABLE cpw_"+layer+r"\.(\w+) PARTITION \(dt='"+day+r"'\)\s+(SELECT.*)"
    queries={}
    for statement in read(layer+"_"+day+".sql").split(";"):
        s=statement.strip()
        if not s or s.startswith("SET "):continue
        mat=re.fullmatch(pattern,s,re.S)
        check(mat,s[:120])
        name,q=mat.groups()
        check(re.fullmatch("[a-z_0-9]+",name) and name in counts,name)
        q=re.sub(r"cpw_(?:dim|ods|dwd|dws)\.","",q)
        queries.setdefault(name,[]).append(q)
    return queries

counts={"vehicle_keyed":"keyed","dwd_vehicle_15min":"vehicle_clean","dwd_power_15min":"power_rows",
        "dwd_pile_15min":"pile_rows","dwd_pile_long":"long_rows","tri_aligned":"aligned",
        "dwd_quality_audit":"audit_rows","dws_source":"source_rows","dws_panel":"panel_rows"}
def stats(df,name):
    # Sum two 64-bit hashes, including null positions. Normalize only aggregate roundoff.
    floating=[n for n,t in df.dtypes if t=="double"]
    cols=[F.bround(n,6) if n in floating and name in ("tri_aligned","dws_panel","dws_source")
          else F.col(n) for n in df.columns]
    nulls=[F.col(n).isNull().cast("long") for n in df.columns]
    mask=F.xxhash64(*nulls)
    simple=[F.count("*").alias("rows"),F.sum(sum(nulls)).alias("nulls"),
            F.sum(F.xxhash64(*cols,mask).cast("decimal(30,0)")).alias("hash_sum"),
            F.sum(mask.cast("decimal(30,0)")).alias("null_hash")]
    for k in ("dirty","missing_15min","invalid_grid","duplicate_count","negative_power","over_rating"):
        if k in df.columns:simple.append(F.sum(k).alias(k))
    return {k:int(v) for k,v in df.agg(*simple).first().asDict().items()}

def replay(day):
    check(re.fullmatch("2026090[1-7]",day),day)
    sources(day)
    for layer in ("dwd","dws"):
        reference=json.loads(read(layer+"_week.json"))["metrics"][day]
        queries=spec(layer,day)
        check(len(queries)==(7 if layer=="dwd" else 2),queries.keys())
        for name,parts in queries.items():
            suffix="/"+name+"/dt="+day
            original=spark.read.option("recursiveFileLookup","true").orc(base+"/cpw/"+layer+suffix)
            target=dest+"/week"+suffix
            if not fs.exists(p(target)):
                emit(begin=name,dt=day)
                frame=spark.sql("\nUNION ALL\n".join(parts)).toDF(*original.columns)
                frame=frame.select(*[F.col(k).cast(t).alias(k) for k,t in original.dtypes])
                frame.write.mode("errorifexists").orc(target)
            check(fs.exists(p(target+"/_SUCCESS")),target)
            result=spark.read.orc(target)
            check(original.dtypes==result.dtypes,name)
            register(name,result.withColumn("dt",F.lit(day)))
            actual=stats(result,name)
            prior=stats(original,name)
            ok=actual==prior and actual["rows"]==reference[counts[name]]
            detail={}
            if not ok and name in ("tri_aligned","dws_source","dws_panel"):
                detail=differences(result,original,["grid_id","slot"])
                ok=(detail["pairs"]==actual["rows"]==prior["rows"]==reference[counts[name]] and
                     not any(k.startswith("bad_") or k=="absent" for k in detail))
            emit(table=name,dt=day,actual=actual,reference=prior,detail=detail,ok=ok)
            if not ok:
                check(actual["rows"]==reference[counts[name]],name+" row mismatch")
        spark.catalog.clearCache()
    emit(day_done=day)

try:
    for day in sys.argv[2:]:replay(day)
finally:spark.stop()
