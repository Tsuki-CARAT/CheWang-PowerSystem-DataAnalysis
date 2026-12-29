"""Read Hive ORC and publish a versioned HDFS import set for HBase; no upstream mutations."""
from pyspark.sql import SparkSession,functions as F,Window
from pathlib import Path
from datetime import datetime, timezone
import csv, json, math
sp=SparkSession.builder.appName("cpw-hbase-export").getOrCreate()
sp.sparkContext.setLogLevel("ERROR")
base="hdfs://namenode:8020/cpw/"
stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')
out=base+'hbase-export/'+stamp
days=['2026090'+str(i) for i in range(1,8)]
def read(name):
    return sp.read.orc(base+name)
def ads(name):
    return read('ads/ads_'+name).filter(F.col('dt').isin(days))
loc=['xzq_name','jd_name']
st=read("dim/dim_street")
st=st.withColumn("district_code",F.format_string('%02d',F.dense_rank().over(Window.orderBy("xzq_name"))))
st=st.withColumn("street_id",F.concat("district_code",F.format_string('%03d',F.row_number().over(Window.partitionBy("xzq_name").orderBy("jd_name"))))).cache()
codes=st.select(*loc,"district_code","street_id")
assert st.count()==226 and st.select('district_code').distinct().count()==16
with open('/tmp/street_dim.csv','w',encoding='utf-8-sig',newline='') as f:
    writer=csv.writer(f)
    writer.writerow(st.columns)
    writer.writerows(st.orderBy("street_id").collect())
dim=read("dim/dim_grid_capacity").select('grid_id',*loc)
power=read('dwd/dwd_power_15min').filter(F.col('dt').isin(days)).select('dt','grid_id','slot','station_load','pv_gen')
extras=power.join(F.broadcast(dim),'grid_id').groupBy(*loc,'dt','slot').agg(F.sum('station_load').alias('station_load'),F.sum('pv_gen').alias('pv_gen'))
pile=ads('grid_15min').groupBy(*loc,'dt','slot').agg(F.sum('pile_occupied').alias('pile_occupied'),F.sum('pile_free').alias('pile_free'))
k=loc+['dt','slot']
series=(ads('street_series').join(extras,k,'left').join(pile,k,'left')
    .join(F.broadcast(st.select(*loc,'district_code','street_id','pile_cnt')),loc)
    .withColumn('num_vehicle',F.col('vehicle_count')).withColumn('veh',F.col('vehicle_count'))
    .withColumn('num_charging',F.col('chg_veh')).withColumn('charge_load',F.col('charge_load_kw'))
    .withColumn('data_date',F.date_format(F.to_date('dt','yyyyMMdd'),'yyyy-MM-dd')).cache())
rollup=series.groupBy(*loc,'dt').agg(F.sum('veh').alias('veh_day'),F.sum('chg_veh').alias('chg_day'),
    F.max('charge_load').alias('load_peak'),(F.sum('charge_load')/96).alias('load_avg'),
    F.countDistinct('slot').alias('slots'),F.sum('fault_window').alias('fault_slots'))
daily=(ads('street_daily').join(rollup,loc+['dt']).join(F.broadcast(codes),loc)
    .withColumn('piles',F.col('pile_cnt')).withColumn('data_date',F.date_format(F.to_date('dt','yyyyMMdd'),'yyyy-MM-dd')).cache())
last=days[-1]
grid=(ads('grid_heatmap').filter(F.col('dt')==last)
    .join(power.filter(F.col('dt')==last).groupBy('grid_id').agg(F.sum('station_load').alias('station_load'),F.sum('pv_gen').alias('pv_gen')),'grid_id','left')
    .join(F.broadcast(codes),loc).withColumn('veh',F.round(F.col('veh_avg')*96).cast('long'))
    .withColumn('chg',F.round(F.col('chg_avg')*96).cast('long'))
    .withColumn('data_date',F.date_format(F.to_date('dt','yyyyMMdd'),'yyyy-MM-dd')).cache())
def key(*args):return F.concat_ws('|',*args)
evidence={'run':stamp,'source':base,'tables':{}}
def emit(name,df,rowkey,n):
    df=df.select(rowkey.alias('rk'),'*')
    stats=df.agg(F.count('*'),F.countDistinct('rk'),F.min('rk'),F.max('rk')).first()
    if stats[0]!=n or stats[1]!=n:raise ValueError((name,stats))
    evidence['tables'][name]=dict(rows=n,first=stats[2],last=stats[3],columns=df.columns)
    # One deterministic, sorted UTF-8 file per table. Empty cells denote absent values.
    (df.coalesce(1).sortWithinPartitions('rk').write.option('header',True).option('sep','\t')
      .option('emptyValue','').option('nullValue','').csv(out+'/'+name))
    print("EXPORT",name,n,flush=True)
emit('street_dim',st,F.col('street_id'),226)
emit('street_15min',series,key('street_id','dt',F.format_string('%02d',F.col('slot'))),151872)
assert not daily.filter('slots <> 96 or abs(load_avg*24-energy_kwh)>0.001 or abs(veh_day-veh_avg*96)>0.01 or abs(chg_day-chg_avg*96)>0.01').take(1)
emit('street_daily',daily,key('street_id','dt'),1582)
emit('grid_latest',grid,F.col('grid_id'),28110)
energies={r[0]:r[1] for r in daily.groupBy('dt').sum('energy_kwh').collect()}
ref={r.dt:r.energy_kwh for r in ads('kpi').collect()}
assert set(energies)==set(ref)==set(days) and all(abs(energies[k]-ref[k])<0.001 for k in days)
assert abs(grid.agg(F.sum('energy_kwh')).first()[0]-ref[last])<0.001
evidence['energy_kwh']=energies
evidence['sample_street']=st.filter((F.col('xzq_name')=='普陀区')&(F.col('jd_name')=='桃浦镇')).first().street_id
Path('/tmp/hb_manifest.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2))
print('EXPORT_OK',stamp,evidence['sample_street'],energies,flush=True)
sp.stop()
