SET hive.execution.engine;
SET hive.fetch.task.conversion=none;
CREATE DATABASE IF NOT EXISTS cpw_lab;
CREATE EXTERNAL TABLE IF NOT EXISTS cpw_lab.hdfs_check (region STRING, kw INT) STORED AS TEXTFILE LOCATION '/user/hive/external/cpw_lab/hdfs_check';
INSERT OVERWRITE TABLE cpw_lab.hdfs_check VALUES ('A',12),('A',18),('B',9);
SELECT region,COUNT(*) AS samples,SUM(kw) AS total_kw FROM cpw_lab.hdfs_check GROUP BY region;
