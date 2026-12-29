from pathlib import Path
from pyspark.sql import SparkSession
spark=SparkSession.builder.appName('cpw-connection').getOrCreate()
spark.sparkContext.setLogLevel("ERROR")
j=spark._jvm
print('VERSION',spark.version,flush=True)
d=j.com.mysql.cj.jdbc.Driver()
p=j.java.util.Properties()
p.setProperty('user','cpw_app_user')
p.setProperty('password',Path('/run/secrets/cpw_app_password').read_text().strip())
con=d.connect('jdbc:mysql://mysql:3306/cpw_app?sslMode=REQUIRED',p)
stmt=con.createStatement()
rs=stmt.executeQuery('SELECT DATABASE(),VERSION()')
rs.next()
print('MYSQL',rs.getString(1),rs.getString(2),flush=True)
con.close()
spark.read.orc('hdfs://namenode:8020/cpw/ads/ads_kpi').select('dt','energy_kwh').orderBy('dt').show()
h=j.org.apache.hive.jdbc.HiveDriver()
hp=j.java.util.Properties()
hp.setProperty('user','spark')
conn=h.connect('jdbc:hive2://hiveserver2:10000/cpw_ads',hp)
s=conn.createStatement()
for q in ['SHOW PARTITIONS ads_kpi','DESCRIBE FORMATTED ads_kpi']:
    rs=s.executeQuery(q)
    while rs.next():
        if q.startswith('SHOW') or 'Location' in (rs.getString(1) or ''): print('HIVE',rs.getString(1),rs.getString(2) if q.startswith('DESCRIBE') else '')
conn.close()
spark.stop()
