CREATE DATABASE IF NOT EXISTS cpw_dim LOCATION 'hdfs://namenode:8020/cpw/dim';

CREATE EXTERNAL TABLE IF NOT EXISTS cpw_dim.dim_grid (
  `jd_name` STRING,
  `xzq_name` STRING,
  `centroid_x` STRING,
  `centroid_y` STRING,
  `x_row` STRING,
  `y_row` STRING,
  `grid_id` STRING,
  `ln2` STRING,
  `la2` STRING,
  `ln3` STRING,
  `la3` STRING,
  `ln4` STRING,
  `la4` STRING,
  `ln5` STRING,
  `la5` STRING,
  `ln1` STRING,
  `la1` STRING,
  `big_grid_id` STRING
)
ROW FORMAT DELIMITED FIELDS TERMINATED BY ','
STORED AS TEXTFILE LOCATION 'hdfs://namenode:8020/cpw/dim/dim_grid'
TBLPROPERTIES ('skip.header.line.count'='1', 'external.table.purge'='false');

CREATE EXTERNAL TABLE IF NOT EXISTS cpw_dim.dim_pile_info (
  `pile_id` STRING,
  `station_id` STRING,
  `grid_id` STRING,
  `pile_type` STRING,
  `rated_power_kw` STRING,
  `operator` STRING,
  `build_year` STRING,
  `status` STRING
)
ROW FORMAT DELIMITED FIELDS TERMINATED BY ','
STORED AS TEXTFILE LOCATION 'hdfs://namenode:8020/cpw/dim/dim_pile_info'
TBLPROPERTIES ('skip.header.line.count'='1', 'external.table.purge'='false');

CREATE EXTERNAL TABLE IF NOT EXISTS cpw_dim.dim_station_info (
  `station_id` STRING,
  `station_name` STRING,
  `grid_id` STRING,
  `xzq_name` STRING,
  `operator` STRING,
  `pile_cnt` STRING,
  `total_power_kw` STRING,
  `build_year` STRING,
  `v2g_capable` STRING
)
ROW FORMAT DELIMITED FIELDS TERMINATED BY ','
STORED AS TEXTFILE LOCATION 'hdfs://namenode:8020/cpw/dim/dim_station_info'
TBLPROPERTIES ('skip.header.line.count'='1', 'external.table.purge'='false');

CREATE EXTERNAL TABLE IF NOT EXISTS cpw_dim.dim_grid_pile_profile (
  `grid_id` STRING,
  `pile_type` STRING,
  `pile_cnt` STRING,
  `swap_station` STRING
)
ROW FORMAT DELIMITED FIELDS TERMINATED BY ','
STORED AS TEXTFILE LOCATION 'hdfs://namenode:8020/cpw/dim/dim_grid_pile_profile'
TBLPROPERTIES ('skip.header.line.count'='1', 'external.table.purge'='false');

CREATE EXTERNAL TABLE IF NOT EXISTS cpw_dim.dim_grid_capacity (grid_id STRING, xzq_name STRING, jd_name STRING, station_cnt BIGINT, pile_cnt BIGINT, normal_pile_cnt BIGINT, capacity_kw BIGINT, normal_capacity_kw BIGINT)
STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/dim/dim_grid_capacity'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');

CREATE EXTERNAL TABLE IF NOT EXISTS cpw_dim.dim_street (xzq_name STRING, jd_name STRING, grid_cnt BIGINT, piled_grid_cnt BIGINT, station_cnt BIGINT, pile_cnt BIGINT, normal_pile_cnt BIGINT, capacity_kw BIGINT, normal_capacity_kw BIGINT)
STORED AS ORC LOCATION 'hdfs://namenode:8020/cpw/dim/dim_street'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');

INSERT OVERWRITE TABLE cpw_dim.dim_grid_capacity
SELECT g.grid_id, g.xzq_name, g.jd_name, COALESCE(s.station_cnt,0),
       COALESCE(p.pile_cnt,0), COALESCE(p.normal_pile_cnt,0),
       COALESCE(p.capacity_kw,0), COALESCE(p.normal_capacity_kw,0)
FROM cpw_dim.dim_grid g
LEFT JOIN (SELECT grid_id, COUNT(*) AS station_cnt
           FROM cpw_dim.dim_station_info GROUP BY grid_id) s ON g.grid_id=s.grid_id
LEFT JOIN (SELECT grid_id, COUNT(*) AS pile_cnt,
             SUM(CASE WHEN status='正常' THEN 1 ELSE 0 END) AS normal_pile_cnt,
             SUM(CAST(rated_power_kw AS BIGINT)) AS capacity_kw,
             SUM(CASE WHEN status='正常' THEN CAST(rated_power_kw AS BIGINT) ELSE 0 END) AS normal_capacity_kw
           FROM cpw_dim.dim_pile_info GROUP BY grid_id) p ON g.grid_id=p.grid_id;

INSERT OVERWRITE TABLE cpw_dim.dim_street
SELECT xzq_name, jd_name, COUNT(*), SUM(CASE WHEN pile_cnt>0 THEN 1 ELSE 0 END),
       SUM(station_cnt), SUM(pile_cnt), SUM(normal_pile_cnt), SUM(capacity_kw), SUM(normal_capacity_kw)
FROM cpw_dim.dim_grid_capacity GROUP BY xzq_name,jd_name;
