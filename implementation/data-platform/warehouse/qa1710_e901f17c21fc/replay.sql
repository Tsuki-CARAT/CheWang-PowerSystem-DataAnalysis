SET hive.execution.engine=tez;
SET hive.compute.query.using.stats=false;
SET hive.exec.reducers.bytes.per.reducer=100000000;
SET hive.exec.reducers.max=8;
SET hive.vectorized.execution.enabled=false;
SET hive.auto.convert.join=false;
SET hive.exec.dynamic.partition=true;
SET hive.exec.dynamic.partition.mode=nonstrict;
SET hive.exec.max.dynamic.partitions.pernode=100;
SET hive.exec.max.dynamic.partitions=200;
CREATE DATABASE qa1710_e901f17c21fc LOCATION 'hdfs://namenode:8020/tmp/qa1710_e901f17c21fc';
CREATE EXTERNAL TABLE qa1710_e901f17c21fc.dim_grid_capacity (grid_id STRING, xzq_name STRING, jd_name STRING, station_cnt BIGINT, pile_cnt BIGINT, normal_pile_cnt BIGINT, capacity_kw BIGINT, normal_capacity_kw BIGINT)
STORED AS ORC LOCATION 'hdfs://namenode:8020/tmp/qa1710_e901f17c21fc/dim_grid_capacity'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE qa1710_e901f17c21fc.dim_street (xzq_name STRING, jd_name STRING, grid_cnt BIGINT, piled_grid_cnt BIGINT, station_cnt BIGINT, pile_cnt BIGINT, normal_pile_cnt BIGINT, capacity_kw BIGINT, normal_capacity_kw BIGINT)
STORED AS ORC LOCATION 'hdfs://namenode:8020/tmp/qa1710_e901f17c21fc/dim_street'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE qa1710_e901f17c21fc.ads_grid_15min (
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
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/tmp/qa1710_e901f17c21fc/ads_grid_15min'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE qa1710_e901f17c21fc.ads_grid_heatmap (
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
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/tmp/qa1710_e901f17c21fc/ads_grid_heatmap'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE qa1710_e901f17c21fc.ads_street_daily (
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
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/tmp/qa1710_e901f17c21fc/ads_street_daily'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE qa1710_e901f17c21fc.ads_district_supply (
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
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/tmp/qa1710_e901f17c21fc/ads_district_supply'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE qa1710_e901f17c21fc.ads_street_series (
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
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/tmp/qa1710_e901f17c21fc/ads_street_series'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE qa1710_e901f17c21fc.ads_region_series (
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
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/tmp/qa1710_e901f17c21fc/ads_region_series'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE qa1710_e901f17c21fc.ads_quality (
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
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/tmp/qa1710_e901f17c21fc/ads_quality'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE qa1710_e901f17c21fc.ads_kpi (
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
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/tmp/qa1710_e901f17c21fc/ads_kpi'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE qa1710_e901f17c21fc.ads_grid_gap (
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
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/tmp/qa1710_e901f17c21fc/ads_grid_gap'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
CREATE EXTERNAL TABLE qa1710_e901f17c21fc.ads_pile_structure (
 `pile_group` STRING,
 `pile_cnt` BIGINT,
 `capacity_kw` BIGINT,
 `count_share` DOUBLE,
 `capacity_share` DOUBLE
) PARTITIONED BY (dt STRING) STORED AS ORC LOCATION 'hdfs://namenode:8020/tmp/qa1710_e901f17c21fc/ads_pile_structure'
TBLPROPERTIES ('orc.compress'='ZSTD','external.table.purge'='false');
SELECT 'begin_dim_grid_capacity';
INSERT OVERWRITE TABLE qa1710_e901f17c21fc.dim_grid_capacity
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
SELECT 'end_dim_grid_capacity';
SELECT 'begin_dim_street';
INSERT OVERWRITE TABLE qa1710_e901f17c21fc.dim_street
SELECT xzq_name, jd_name, COUNT(*), SUM(CASE WHEN pile_cnt>0 THEN 1 ELSE 0 END),
       SUM(station_cnt), SUM(pile_cnt), SUM(normal_pile_cnt), SUM(capacity_kw), SUM(normal_capacity_kw)
FROM qa1710_e901f17c21fc.dim_grid_capacity GROUP BY xzq_name,jd_name;
SELECT 'end_dim_street';
SELECT 'begin_ads_grid_15min';
INSERT OVERWRITE TABLE qa1710_e901f17c21fc.ads_grid_15min PARTITION (dt)
SELECT p.grid_id,p.xzq_name,p.jd_name,cast(g.centroid_x AS double),cast(g.centroid_y AS double),
 p.station_cnt,p.pile_cnt,p.normal_pile_cnt,p.capacity_kw,p.normal_capacity_kw,p.slot,p.p96,
 s.source_charge_load,s.source_pv_gen,s.source_station_load,s.source_veh,s.source_chg_veh,s.source_avg_soc,
 p.pile_total,p.pile_occupied,p.pile_free,p.pile_power_kw,s.source_charge_load/nullif(p.capacity_kw,0),
 s.source_chg_veh/nullif(s.source_veh,0),p.charge_load,p.veh,p.missing_power,p.missing_pile,p.missing_vehicle,
 p.missing_15min,p.dirty,p.fault_window,p.dt
FROM (SELECT * FROM cpw_dws.dws_panel WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) p
LEFT JOIN (SELECT * FROM cpw_dws.dws_source WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) s ON p.dt=s.dt AND p.grid_id=s.grid_id AND p.slot=s.slot
JOIN cpw_dim.dim_grid g ON p.grid_id=g.grid_id;
SELECT 'end_ads_grid_15min';
SELECT 'begin_ads_grid_heatmap';
INSERT OVERWRITE TABLE qa1710_e901f17c21fc.ads_grid_heatmap PARTITION (dt)
SELECT g.grid_id,g.xzq_name,g.jd_name,cast(m.centroid_x AS double),cast(m.centroid_y AS double),
 g.station_cnt,g.pile_cnt,g.normal_pile_cnt,g.capacity_kw,g.normal_capacity_kw,
 if(g.pile_cnt=0,0,h.kw),if(g.pile_cnt=0,0,h.kw*0.25),if(g.pile_cnt=0,0,h.kw/96),
 h.kw/96/nullif(g.capacity_kw,0),v.veh/96,v.chg/96,v.veh/96/nullif(g.pile_cnt,0),
 h.avg_free,coalesce(v.n,0),h.mp,h.ml,h.mv,h.ma,h.dirty,g.dt
FROM (SELECT c.*,x.dt FROM qa1710_e901f17c21fc.dim_grid_capacity c
 LATERAL VIEW explode(array('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) x AS dt) g
JOIN cpw_dim.dim_grid m ON g.grid_id=m.grid_id
LEFT JOIN (SELECT dt,grid_id,sum(charge_load) AS kw,avg(pile_free) AS avg_free,
 sum(missing_power) AS mp,sum(missing_pile) AS ml,sum(missing_vehicle) AS mv,
 sum(missing_15min) AS ma,sum(dirty) AS dirty FROM (SELECT * FROM qa1710_e901f17c21fc.ads_grid_15min WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) h GROUP BY dt,grid_id) h
 ON g.grid_id=h.grid_id AND g.dt=h.dt
LEFT JOIN (SELECT dt,grid_id,sum(num_vehicle) AS veh,sum(num_vehicle_c) AS chg,count(distinct slot) AS n
 FROM (SELECT * FROM cpw_dwd.dwd_vehicle_15min WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) v GROUP BY dt,grid_id) v ON g.grid_id=v.grid_id AND g.dt=v.dt;
SELECT 'end_ads_grid_heatmap';
SELECT 'begin_ads_street_daily';
INSERT OVERWRITE TABLE qa1710_e901f17c21fc.ads_street_daily PARTITION (dt)
SELECT xzq_name,jd_name,count(*),sum(if(pile_cnt>0,1,0)),sum(station_cnt),sum(pile_cnt),sum(normal_pile_cnt),sum(capacity_kw),
 sum(normal_capacity_kw),sum(charge_load),sum(energy_kwh),sum(avg_load_kw),sum(avg_load_kw)/nullif(sum(capacity_kw),0),
 sum(veh_avg),sum(chg_avg),sum(veh_avg)/nullif(sum(pile_cnt),0),
 row_number() over(partition by dt order by sum(energy_kwh) desc,xzq_name,jd_name),
 row_number() over(partition by dt,xzq_name order by sum(energy_kwh) desc,jd_name),dt
FROM (SELECT * FROM qa1710_e901f17c21fc.ads_grid_heatmap WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) g GROUP BY dt,xzq_name,jd_name;
SELECT 'end_ads_street_daily';
SELECT 'begin_ads_district_supply';
INSERT OVERWRITE TABLE qa1710_e901f17c21fc.ads_district_supply PARTITION (dt)
SELECT xzq_name,count(*),sum(if(pile_cnt>0,1,0)),sum(station_cnt),sum(pile_cnt),sum(normal_pile_cnt),sum(capacity_kw),
 sum(normal_capacity_kw),sum(charge_load),sum(energy_kwh),sum(avg_load_kw),sum(avg_load_kw)/nullif(sum(capacity_kw),0),
 sum(veh_avg),sum(chg_avg),sum(veh_avg)/nullif(sum(pile_cnt),0),
 row_number() over(partition by dt order by sum(energy_kwh) desc,xzq_name),dt
FROM (SELECT * FROM qa1710_e901f17c21fc.ads_grid_heatmap WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) g GROUP BY dt,xzq_name;
SELECT 'end_ads_district_supply';
SELECT 'begin_ads_street_series';
INSERT OVERWRITE TABLE qa1710_e901f17c21fc.ads_street_series PARTITION (dt)
SELECT a.xzq_name,a.jd_name,a.slot,a.p96,if(a.cap=0,0,b.kw),v.veh,v.chg,a.cap,b.kw/nullif(a.cap,0),
 coalesce(b.mp,0),coalesce(b.ml,0),coalesce(b.mv,0),coalesce(b.ma,0),coalesce(b.dirty,0),
 if(a.dt='20260907' and a.slot between 69 and 80,1,0),a.dt
FROM (SELECT m.xzq_name,m.jd_name,m.capacity_kw AS cap,z.dt,f.slot,
 printf('%02d:%02d',cast((f.slot-1) DIV 4 AS int),cast((f.slot-1)%4*15 AS int)) AS p96
 FROM qa1710_e901f17c21fc.dim_street m LATERAL VIEW explode(array('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) z AS dt
 LATERAL VIEW explode(array(1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31,32,33,34,35,36,37,38,39,40,41,42,43,44,45,46,47,48,49,50,51,52,53,54,55,56,57,58,59,60,61,62,63,64,65,66,67,68,69,70,71,72,73,74,75,76,77,78,79,80,81,82,83,84,85,86,87,88,89,90,91,92,93,94,95,96)) f AS slot) a
LEFT JOIN (SELECT dt,xzq_name,jd_name,slot,sum(charge_load) AS kw,sum(missing_power) AS mp,
 sum(missing_pile) AS ml,sum(missing_vehicle) AS mv,sum(missing_15min) AS ma,sum(dirty) AS dirty
 FROM (SELECT * FROM qa1710_e901f17c21fc.ads_grid_15min WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) h GROUP BY dt,xzq_name,jd_name,slot) b ON a.dt=b.dt AND a.xzq_name=b.xzq_name AND a.jd_name=b.jd_name AND a.slot=b.slot
LEFT JOIN (SELECT v.dt,c.xzq_name,c.jd_name,v.slot,sum(v.num_vehicle) AS veh,sum(v.num_vehicle_c) AS chg
 FROM (SELECT * FROM cpw_dwd.dwd_vehicle_15min WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) v JOIN qa1710_e901f17c21fc.dim_grid_capacity c ON v.grid_id=c.grid_id GROUP BY v.dt,c.xzq_name,c.jd_name,v.slot) v
 ON a.dt=v.dt AND a.xzq_name=v.xzq_name AND a.jd_name=v.jd_name AND a.slot=v.slot;
SELECT 'end_ads_street_series';
SELECT 'begin_ads_region_series';
INSERT OVERWRITE TABLE qa1710_e901f17c21fc.ads_region_series PARTITION (dt)
SELECT if(xzq_name IS NULL,'city','district'),xzq_name,cast(NULL AS string),slot,max(p96),
 sum(charge_load_kw),sum(vehicle_count),sum(chg_veh),sum(capacity_kw),sum(charge_load_kw)/nullif(sum(capacity_kw),0),
 sum(missing_power),sum(missing_pile),sum(missing_vehicle),sum(missing_15min),sum(dirty),max(fault_window),dt
FROM (SELECT * FROM qa1710_e901f17c21fc.ads_street_series WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) s GROUP BY dt,slot,xzq_name GROUPING SETS ((dt,slot,xzq_name),(dt,slot));
SELECT 'end_ads_region_series';
SELECT 'begin_ads_quality';
INSERT OVERWRITE TABLE qa1710_e901f17c21fc.ads_quality PARTITION (dt)
SELECT r.slot,r.p96,r.missing_power,r.missing_pile,r.missing_vehicle,r.missing_15min,r.dirty,
 r.fault_window,r.missing_power/d.ng,r.missing_power/d.np,r.dt FROM (SELECT * FROM qa1710_e901f17c21fc.ads_region_series WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) r
 JOIN (SELECT dt,sum(grid_cnt) AS ng,sum(piled_grid_cnt) AS np FROM (SELECT * FROM qa1710_e901f17c21fc.ads_district_supply WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) d GROUP BY dt) d
 ON r.dt=d.dt WHERE r.scope='city';
SELECT 'end_ads_quality';
SELECT 'begin_ads_kpi';
INSERT OVERWRITE TABLE qa1710_e901f17c21fc.ads_kpi PARTITION (dt)
SELECT d.ng,d.np,d.ns,d.pc,d.npc,d.cap,d.ncap,r.kw*0.25,r.kw/96,r.kw/96/d.cap,r.peak_kw,r.peak_kw/d.cap,
 r.peak_slot,(d.cap-d.ncap)/d.cap,r.f,r.fm,r.fm/nullif(r.f*d.ng,0),r.fm/nullif(r.f*d.np,0),
 r.mp,r.ml,r.mv,r.ma,r.dirty,d.dt
FROM (SELECT dt,sum(grid_cnt) AS ng,sum(piled_grid_cnt) AS np,sum(station_cnt) AS ns,sum(pile_cnt) AS pc,
 sum(normal_pile_cnt) AS npc,sum(capacity_kw) AS cap,sum(normal_capacity_kw) AS ncap FROM (SELECT * FROM qa1710_e901f17c21fc.ads_district_supply WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) d GROUP BY dt) d
JOIN (SELECT dt,sum(charge_load_kw) AS kw,max(charge_load_kw) AS peak_kw,min(if(rn=1,slot,NULL)) AS peak_slot,
 sum(fault_window) AS f,sum(fault_window*missing_power) AS fm,sum(missing_power) AS mp,sum(missing_pile) AS ml,
 sum(missing_vehicle) AS mv,sum(missing_15min) AS ma,sum(dirty) AS dirty
 FROM (SELECT *,row_number() over(partition by dt order by charge_load_kw desc,slot) AS rn FROM (SELECT * FROM qa1710_e901f17c21fc.ads_region_series WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) r
 WHERE scope='city') x GROUP BY dt) r ON d.dt=r.dt;
SELECT 'end_ads_kpi';
SELECT 'begin_ads_grid_gap';
INSERT OVERWRITE TABLE qa1710_e901f17c21fc.ads_grid_gap PARTITION (dt)
SELECT grid_id,xzq_name,jd_name,pile_cnt,veh_avg,chg_avg,load_ratio,avg_free,v99,p50,demand,supply,pressure,score,
 if(score IS NOT NULL,row_number() over(partition by dt order by score desc nulls last,grid_id),NULL),
 if(idle=1,row_number() over(partition by dt,idle order by avg_free desc,load_ratio,grid_id),NULL),dt
FROM (SELECT x.*,0.45*demand+0.25*(100-supply)+0.30*pressure AS score,
 if(pile_cnt>0 AND load_ratio<0.01 AND avg_free>0,1,0) AS idle
 FROM (SELECT g.*,t.v99,t.p50,
 least(100.0,g.veh_avg/nullif(t.v99,0)*100) AS demand,
 least(100.0,g.pile_cnt/nullif(t.p50,0)*100) AS supply,
 if(g.pile_cnt=0,0,least(100.0,greatest(0.0,g.load_ratio*100))) AS pressure
 FROM (SELECT * FROM qa1710_e901f17c21fc.ads_grid_heatmap WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) g JOIN (SELECT dt,percentile_approx(veh_avg,0.99,30000) AS v99,
 percentile(if(pile_cnt>0,pile_cnt,NULL),0.5) AS p50 FROM (SELECT * FROM qa1710_e901f17c21fc.ads_grid_heatmap WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) g GROUP BY dt) t
 ON g.dt=t.dt) x) y;
SELECT 'end_ads_grid_gap';
SELECT 'begin_ads_pile_structure';
INSERT OVERWRITE TABLE qa1710_e901f17c21fc.ads_pile_structure PARTITION (dt)
SELECT a.grp,a.pc,a.cap,a.pc/sum(a.pc) over(partition by x.dt),a.cap/sum(a.cap) over(partition by x.dt),x.dt
FROM (SELECT grp,count(*) AS pc,sum(kw) AS cap FROM (
 SELECT CASE WHEN pile_type IN ('v2g_inf','dc_inf') THEN 'inf' WHEN pile_type='ac' THEN 'ac'
 WHEN substr(pile_type,1,3)='v2g' THEN 'v2g' ELSE 'dc' END AS grp,
 cast(rated_power_kw AS bigint) AS kw FROM cpw_dim.dim_pile_info) p GROUP BY grp) a
 LATERAL VIEW explode(array('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) x AS dt;
SELECT 'end_ads_pile_structure';
