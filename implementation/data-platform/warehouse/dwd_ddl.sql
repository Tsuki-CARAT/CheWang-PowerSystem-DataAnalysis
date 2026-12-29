CREATE DATABASE IF NOT EXISTS cpw_dwd LOCATION 'hdfs://namenode:8020/cpw/dwd';
CREATE EXTERNAL TABLE IF NOT EXISTS cpw_dwd.vehicle_keyed (
  grid_id STRING, data_date STRING, p96 STRING, slot INT, time_idx INT, start_time_15min STRING, vehicle_type STRING, num_vehicle DOUBLE, num_vehicle_d DOUBLE, num_vehicle_p DOUBLE, num_vehicle_c DOUBLE, avg_soc DOUBLE, duplicate_count BIGINT, dirty INT, invalid_grid INT
) PARTITIONED BY (dt STRING)
STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/dwd/vehicle_keyed'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE IF NOT EXISTS cpw_dwd.dwd_vehicle_15min (
  grid_id STRING, data_date STRING, p96 STRING, slot INT, time_idx INT, start_time_15min STRING, vehicle_type STRING, num_vehicle DOUBLE, num_vehicle_d DOUBLE, num_vehicle_p DOUBLE, num_vehicle_c DOUBLE, avg_soc DOUBLE, duplicate_count BIGINT, dirty INT
) PARTITIONED BY (dt STRING)
STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/dwd/dwd_vehicle_15min'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE IF NOT EXISTS cpw_dwd.dwd_power_15min (
  grid_id STRING, data_date STRING, p96 STRING, slot INT, time_idx INT, horizon INT, charge_load DOUBLE, pv_gen DOUBLE, station_load DOUBLE, duplicate_count BIGINT, dirty INT
) PARTITIONED BY (dt STRING)
STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/dwd/dwd_power_15min'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE IF NOT EXISTS cpw_dwd.dwd_pile_15min (
  grid_id STRING, data_date STRING, p96 STRING, slot INT, time_idx INT, horizon INT, v2g_30_t DOUBLE, v2g_30_o DOUBLE, v2g_30_f DOUBLE, v2g_30_p DOUBLE, v2g_60_t DOUBLE, v2g_60_o DOUBLE, v2g_60_f DOUBLE, v2g_60_p DOUBLE, v2g_120_t DOUBLE, v2g_120_o DOUBLE, v2g_120_f DOUBLE, v2g_120_p DOUBLE, v2g_inf_t DOUBLE, v2g_inf_o DOUBLE, v2g_inf_f DOUBLE, v2g_inf_p DOUBLE, ac_t DOUBLE, ac_o DOUBLE, ac_f DOUBLE, ac_p DOUBLE, dc_30_t DOUBLE, dc_30_o DOUBLE, dc_30_f DOUBLE, dc_30_p DOUBLE, dc_60_t DOUBLE, dc_60_o DOUBLE, dc_60_f DOUBLE, dc_60_p DOUBLE, dc_120_t DOUBLE, dc_120_o DOUBLE, dc_120_f DOUBLE, dc_120_p DOUBLE, dc_250_t DOUBLE, dc_250_o DOUBLE, dc_250_f DOUBLE, dc_250_p DOUBLE, dc_480_t DOUBLE, dc_480_o DOUBLE, dc_480_f DOUBLE, dc_480_p DOUBLE, dc_1k_t DOUBLE, dc_1k_o DOUBLE, dc_1k_f DOUBLE, dc_1k_p DOUBLE, dc_inf_t DOUBLE, dc_inf_o DOUBLE, dc_inf_f DOUBLE, dc_inf_p DOUBLE, swap_orders DOUBLE, duplicate_count BIGINT, dirty INT
) PARTITIONED BY (dt STRING)
STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/dwd/dwd_pile_15min'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE IF NOT EXISTS cpw_dwd.dwd_pile_long (
  grid_id STRING, data_date STRING, p96 STRING, slot INT, time_idx INT, pile_type STRING, pile_total DOUBLE, pile_occupied DOUBLE, pile_free DOUBLE, pile_power DOUBLE, rated_kw DOUBLE, negative_power INT, over_rating INT, imbalance INT, dirty INT
) PARTITIONED BY (dt STRING)
STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/dwd/dwd_pile_long'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE IF NOT EXISTS cpw_dwd.tri_aligned (
  grid_id STRING, data_date STRING, p96 STRING, slot INT, time_idx INT, charge_load DOUBLE, pv_gen DOUBLE, station_load DOUBLE, veh DOUBLE, chg_veh DOUBLE, avg_soc DOUBLE, pile_power_kw DOUBLE, delta_kw DOUBLE, missing_power INT, missing_vehicle INT, missing_15min INT, mismatch INT, negative_pile INT, over_rating INT, imbalance INT, dirty INT
) PARTITIONED BY (dt STRING)
STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/dwd/tri_aligned'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE IF NOT EXISTS cpw_dwd.dwd_quality_audit (
  grid_id STRING, slot INT, source_side STRING, item STRING, reason STRING, affected_rows BIGINT, raw_value STRING
) PARTITIONED BY (dt STRING)
STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/dwd/dwd_quality_audit'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
