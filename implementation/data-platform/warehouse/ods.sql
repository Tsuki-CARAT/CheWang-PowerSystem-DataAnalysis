CREATE DATABASE IF NOT EXISTS cpw_ods LOCATION 'hdfs://namenode:8020/cpw/ods';

CREATE EXTERNAL TABLE IF NOT EXISTS cpw_ods.ods_vehicle_15min (
  `start_time_15min` STRING,
  `grid_id` STRING,
  `vehicle_type` STRING,
  `num_vehicle` STRING,
  `num_vehicle_d` STRING,
  `num_vehicle_p` STRING,
  `num_vehicle_c` STRING,
  `avg_soc` STRING
) PARTITIONED BY (dt STRING)
ROW FORMAT DELIMITED FIELDS TERMINATED BY ','
STORED AS TEXTFILE
LOCATION 'hdfs://namenode:8020/cpw/ods/vehicle'
TBLPROPERTIES ('skip.header.line.count'='1','external.table.purge'='false');

ALTER TABLE cpw_ods.ods_vehicle_15min ADD IF NOT EXISTS
  PARTITION (dt='20260901') LOCATION 'hdfs://namenode:8020/cpw/ods/vehicle/dt=20260901'
  PARTITION (dt='20260902') LOCATION 'hdfs://namenode:8020/cpw/ods/vehicle/dt=20260902'
  PARTITION (dt='20260903') LOCATION 'hdfs://namenode:8020/cpw/ods/vehicle/dt=20260903'
  PARTITION (dt='20260904') LOCATION 'hdfs://namenode:8020/cpw/ods/vehicle/dt=20260904'
  PARTITION (dt='20260905') LOCATION 'hdfs://namenode:8020/cpw/ods/vehicle/dt=20260905'
  PARTITION (dt='20260906') LOCATION 'hdfs://namenode:8020/cpw/ods/vehicle/dt=20260906'
  PARTITION (dt='20260907') LOCATION 'hdfs://namenode:8020/cpw/ods/vehicle/dt=20260907';

CREATE EXTERNAL TABLE IF NOT EXISTS cpw_ods.ods_pile_15min (
  `grid_id` STRING,
  `d` STRING,
  `p96` STRING,
  `slot` STRING,
  `time_idx` STRING,
  `horizon` STRING,
  `v2g_30_t` STRING,
  `v2g_30_o` STRING,
  `v2g_30_f` STRING,
  `v2g_30_p` STRING,
  `v2g_60_t` STRING,
  `v2g_60_o` STRING,
  `v2g_60_f` STRING,
  `v2g_60_p` STRING,
  `v2g_120_t` STRING,
  `v2g_120_o` STRING,
  `v2g_120_f` STRING,
  `v2g_120_p` STRING,
  `v2g_inf_t` STRING,
  `v2g_inf_o` STRING,
  `v2g_inf_f` STRING,
  `v2g_inf_p` STRING,
  `ac_t` STRING,
  `ac_o` STRING,
  `ac_f` STRING,
  `ac_p` STRING,
  `dc_30_t` STRING,
  `dc_30_o` STRING,
  `dc_30_f` STRING,
  `dc_30_p` STRING,
  `dc_60_t` STRING,
  `dc_60_o` STRING,
  `dc_60_f` STRING,
  `dc_60_p` STRING,
  `dc_120_t` STRING,
  `dc_120_o` STRING,
  `dc_120_f` STRING,
  `dc_120_p` STRING,
  `dc_250_t` STRING,
  `dc_250_o` STRING,
  `dc_250_f` STRING,
  `dc_250_p` STRING,
  `dc_480_t` STRING,
  `dc_480_o` STRING,
  `dc_480_f` STRING,
  `dc_480_p` STRING,
  `dc_1k_t` STRING,
  `dc_1k_o` STRING,
  `dc_1k_f` STRING,
  `dc_1k_p` STRING,
  `dc_inf_t` STRING,
  `dc_inf_o` STRING,
  `dc_inf_f` STRING,
  `dc_inf_p` STRING,
  `swap_orders` STRING
) PARTITIONED BY (dt STRING)
ROW FORMAT DELIMITED FIELDS TERMINATED BY ','
STORED AS TEXTFILE
LOCATION 'hdfs://namenode:8020/cpw/ods/pile'
TBLPROPERTIES ('skip.header.line.count'='1','external.table.purge'='false');

ALTER TABLE cpw_ods.ods_pile_15min ADD IF NOT EXISTS
  PARTITION (dt='20260901') LOCATION 'hdfs://namenode:8020/cpw/ods/pile/dt=20260901'
  PARTITION (dt='20260902') LOCATION 'hdfs://namenode:8020/cpw/ods/pile/dt=20260902'
  PARTITION (dt='20260903') LOCATION 'hdfs://namenode:8020/cpw/ods/pile/dt=20260903'
  PARTITION (dt='20260904') LOCATION 'hdfs://namenode:8020/cpw/ods/pile/dt=20260904'
  PARTITION (dt='20260905') LOCATION 'hdfs://namenode:8020/cpw/ods/pile/dt=20260905'
  PARTITION (dt='20260906') LOCATION 'hdfs://namenode:8020/cpw/ods/pile/dt=20260906'
  PARTITION (dt='20260907') LOCATION 'hdfs://namenode:8020/cpw/ods/pile/dt=20260907';

CREATE EXTERNAL TABLE IF NOT EXISTS cpw_ods.ods_power_15min (
  `grid_id` STRING,
  `data_date` STRING,
  `p96` STRING,
  `slot` STRING,
  `time_idx` STRING,
  `horizon` STRING,
  `charge_load` STRING,
  `pv_gen` STRING,
  `station_load` STRING
) PARTITIONED BY (dt STRING)
ROW FORMAT DELIMITED FIELDS TERMINATED BY ','
STORED AS TEXTFILE
LOCATION 'hdfs://namenode:8020/cpw/ods/power'
TBLPROPERTIES ('skip.header.line.count'='1','external.table.purge'='false');

ALTER TABLE cpw_ods.ods_power_15min ADD IF NOT EXISTS
  PARTITION (dt='20260901') LOCATION 'hdfs://namenode:8020/cpw/ods/power/dt=20260901'
  PARTITION (dt='20260902') LOCATION 'hdfs://namenode:8020/cpw/ods/power/dt=20260902'
  PARTITION (dt='20260903') LOCATION 'hdfs://namenode:8020/cpw/ods/power/dt=20260903'
  PARTITION (dt='20260904') LOCATION 'hdfs://namenode:8020/cpw/ods/power/dt=20260904'
  PARTITION (dt='20260905') LOCATION 'hdfs://namenode:8020/cpw/ods/power/dt=20260905'
  PARTITION (dt='20260906') LOCATION 'hdfs://namenode:8020/cpw/ods/power/dt=20260906'
  PARTITION (dt='20260907') LOCATION 'hdfs://namenode:8020/cpw/ods/power/dt=20260907';

SELECT 'CPW_vehicle',dt,COUNT(*),COUNT(`grid_id`) FROM cpw_ods.ods_vehicle_15min GROUP BY dt;
SELECT 'CPW_pile',dt,COUNT(*),COUNT(`grid_id`) FROM cpw_ods.ods_pile_15min GROUP BY dt;
SELECT 'CPW_power',dt,COUNT(*),COUNT(`grid_id`) FROM cpw_ods.ods_power_15min GROUP BY dt;
