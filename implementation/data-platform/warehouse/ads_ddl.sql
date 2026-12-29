CREATE DATABASE IF NOT EXISTS cpw_ads LOCATION 'hdfs://namenode:8020/cpw/ads';
CREATE EXTERNAL TABLE IF NOT EXISTS cpw_ads.ads_grid_15min (
 `grid_id` STRING,
 `xzq_name` STRING,
 `jd_name` STRING,
 `lon` DOUBLE,
 `lat` DOUBLE,
 `station_cnt` BIGINT,
 `pile_cnt` BIGINT,
 `normal_pile_cnt` BIGINT,
 `capacity_kw` BIGINT,
 `normal_capacity_kw` BIGINT,
 `slot` INT,
 `p96` STRING,
 `charge_load` DOUBLE,
 `pv_gen` DOUBLE,
 `station_load` DOUBLE,
 `veh` DOUBLE,
 `chg_veh` DOUBLE,
 `avg_soc` DOUBLE,
 `pile_total` DOUBLE,
 `pile_occupied` DOUBLE,
 `pile_free` DOUBLE,
 `pile_power_kw` DOUBLE,
 `load_ratio` DOUBLE,
 `charge_ratio` DOUBLE,
 `aligned_kw` DOUBLE,
 `aligned_veh` DOUBLE,
 `missing_power` INT,
 `missing_pile` INT,
 `missing_vehicle` INT,
 `missing_15min` INT,
 `dirty` INT,
 `fault_window` INT
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/ads/ads_grid_15min'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE IF NOT EXISTS cpw_ads.ads_grid_heatmap (
 `grid_id` STRING,
 `xzq_name` STRING,
 `jd_name` STRING,
 `lon` DOUBLE,
 `lat` DOUBLE,
 `station_cnt` BIGINT,
 `pile_cnt` BIGINT,
 `normal_pile_cnt` BIGINT,
 `capacity_kw` BIGINT,
 `normal_capacity_kw` BIGINT,
 `charge_load` DOUBLE,
 `energy_kwh` DOUBLE,
 `avg_load_kw` DOUBLE,
 `load_ratio` DOUBLE,
 `veh_avg` DOUBLE,
 `chg_avg` DOUBLE,
 `veh_pile_ratio` DOUBLE,
 `avg_free` DOUBLE,
 `vehicle_slots` BIGINT,
 `missing_power` BIGINT,
 `missing_pile` BIGINT,
 `missing_vehicle` BIGINT,
 `missing_15min` BIGINT,
 `dirty` BIGINT
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/ads/ads_grid_heatmap'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE IF NOT EXISTS cpw_ads.ads_street_daily (
 `xzq_name` STRING,
 `jd_name` STRING,
 `grid_cnt` BIGINT,
 `piled_grid_cnt` BIGINT,
 `station_cnt` BIGINT,
 `pile_cnt` BIGINT,
 `normal_pile_cnt` BIGINT,
 `capacity_kw` BIGINT,
 `normal_capacity_kw` BIGINT,
 `charge_load` DOUBLE,
 `energy_kwh` DOUBLE,
 `avg_load_kw` DOUBLE,
 `load_ratio` DOUBLE,
 `veh_avg` DOUBLE,
 `chg_avg` DOUBLE,
 `veh_pile_ratio` DOUBLE,
 `city_rank` INT,
 `district_rank` INT
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/ads/ads_street_daily'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE IF NOT EXISTS cpw_ads.ads_district_supply (
 `xzq_name` STRING,
 `grid_cnt` BIGINT,
 `piled_grid_cnt` BIGINT,
 `station_cnt` BIGINT,
 `pile_cnt` BIGINT,
 `normal_pile_cnt` BIGINT,
 `capacity_kw` BIGINT,
 `normal_capacity_kw` BIGINT,
 `charge_load` DOUBLE,
 `energy_kwh` DOUBLE,
 `avg_load_kw` DOUBLE,
 `load_ratio` DOUBLE,
 `veh_avg` DOUBLE,
 `chg_avg` DOUBLE,
 `veh_pile_ratio` DOUBLE,
 `energy_rank` INT
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/ads/ads_district_supply'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE IF NOT EXISTS cpw_ads.ads_street_series (
 `xzq_name` STRING,
 `jd_name` STRING,
 `slot` INT,
 `p96` STRING,
 `charge_load_kw` DOUBLE,
 `vehicle_count` DOUBLE,
 `chg_veh` DOUBLE,
 `capacity_kw` BIGINT,
 `load_ratio` DOUBLE,
 `missing_power` BIGINT,
 `missing_pile` BIGINT,
 `missing_vehicle` BIGINT,
 `missing_15min` BIGINT,
 `dirty` BIGINT,
 `fault_window` INT
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/ads/ads_street_series'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE IF NOT EXISTS cpw_ads.ads_region_series (
 `scope` STRING,
 `xzq_name` STRING,
 `jd_name` STRING,
 `slot` INT,
 `p96` STRING,
 `charge_load_kw` DOUBLE,
 `vehicle_count` DOUBLE,
 `chg_veh` DOUBLE,
 `capacity_kw` BIGINT,
 `load_ratio` DOUBLE,
 `missing_power` BIGINT,
 `missing_pile` BIGINT,
 `missing_vehicle` BIGINT,
 `missing_15min` BIGINT,
 `dirty` BIGINT,
 `fault_window` INT
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/ads/ads_region_series'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE IF NOT EXISTS cpw_ads.ads_grid_gap (
 `grid_id` STRING,
 `xzq_name` STRING,
 `jd_name` STRING,
 `pile_cnt` BIGINT,
 `veh_avg` DOUBLE,
 `chg_avg` DOUBLE,
 `load_ratio` DOUBLE,
 `avg_free` DOUBLE,
 `veh_p99` DOUBLE,
 `pile_p50` DOUBLE,
 `demand_score` DOUBLE,
 `supply_score` DOUBLE,
 `pressure_score` DOUBLE,
 `gap_score` DOUBLE,
 `gap_rank` INT,
 `idle_rank` INT
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/ads/ads_grid_gap'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE IF NOT EXISTS cpw_ads.ads_pile_structure (
 `pile_group` STRING,
 `pile_cnt` BIGINT,
 `capacity_kw` BIGINT,
 `count_share` DOUBLE,
 `capacity_share` DOUBLE
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/ads/ads_pile_structure'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE IF NOT EXISTS cpw_ads.ads_quality (
 `slot` INT,
 `p96` STRING,
 `missing_power` BIGINT,
 `missing_pile` BIGINT,
 `missing_vehicle` BIGINT,
 `missing_15min` BIGINT,
 `dirty` BIGINT,
 `fault_window` INT,
 `missing_rate_all` DOUBLE,
 `missing_rate_piled` DOUBLE
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/ads/ads_quality'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE IF NOT EXISTS cpw_ads.ads_kpi (
 `grid_cnt` BIGINT,
 `piled_grid_cnt` BIGINT,
 `station_cnt` BIGINT,
 `pile_cnt` BIGINT,
 `normal_pile_cnt` BIGINT,
 `capacity_kw` BIGINT,
 `normal_capacity_kw` BIGINT,
 `energy_kwh` DOUBLE,
 `avg_load_kw` DOUBLE,
 `load_ratio` DOUBLE,
 `peak_kw` DOUBLE,
 `peak_load_ratio` DOUBLE,
 `peak_slot` INT,
 `capacity_diff_ratio` DOUBLE,
 `fault_slots` BIGINT,
 `fault_missing` BIGINT,
 `fault_rate_all` DOUBLE,
 `fault_rate_piled` DOUBLE,
 `missing_power` BIGINT,
 `missing_pile` BIGINT,
 `missing_vehicle` BIGINT,
 `missing_15min` BIGINT,
 `dirty` BIGINT
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/ads/ads_kpi'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE IF NOT EXISTS cpw_ads.ads_forecast (
 `grid_id` STRING,
 `data_date` DATE,
 `slot` INT,
 `horizon` INT,
 `p96` STRING,
 `time_idx` INT,
 `charge_load_kw` DOUBLE,
 `actual_kw` DOUBLE,
 `lower_kw` DOUBLE,
 `upper_kw` DOUBLE,
 `pred_charging_vehicle` DOUBLE,
 `missing_rate` DOUBLE,
 `scored` INT,
 `dirty` INT,
 `model_version` STRING,
 `trained_at` STRING,
 `placeholder` INT,
 `source` STRING,
 `updated_at` STRING
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/ads/ads_forecast'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE IF NOT EXISTS cpw_ads.ads_forecast_series (
 `data_date` DATE,
 `slot` INT,
 `horizon` INT,
 `pred_sum` DOUBLE,
 `actual_sum` DOUBLE,
 `lower_kw` DOUBLE,
 `upper_kw` DOUBLE,
 `n_scored` INT,
 `n_predicted` INT,
 `model_version` STRING,
 `updated_at` STRING
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/ads/ads_forecast_series'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE IF NOT EXISTS cpw_ads.ads_forecast_metrics (
 `data_date` DATE,
 `horizon` INT,
 `model_version` STRING,
 `wape` DOUBLE,
 `mae` DOUBLE,
 `rmse` DOUBLE,
 `baseline_wape` DOUBLE,
 `n_scored` INT,
 `report` STRING,
 `updated_at` STRING
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/ads/ads_forecast_metrics'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
