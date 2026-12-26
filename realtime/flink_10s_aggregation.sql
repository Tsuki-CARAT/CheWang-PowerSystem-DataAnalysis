-- ============================================================================
-- 10 秒实时流 → 15 分钟滚动窗口聚合（Flink SQL 1.20 参考写法，按实际集群修改连接参数）
--   cpw-power   : 每 10 秒一条功率采样（恒定值 = 该 15 分钟平均功率）
--                 → 窗口 AVG(charge_load) = 15 分钟平均功率（kW），与离线 charge_load 一致
--   cpw-vehicle : 每 10 秒一条车流（15 分钟车流量均分到 180 个节拍）
--                 → 窗口 SUM(num_vehicle) / SUM(num_vehicle_c) = 15 分钟车流合计，与离线一致
-- ============================================================================
SET 'table.local-time-zone' = 'Asia/Shanghai';
SET 'table.exec.source.idle-timeout' = '5 s';

CREATE TABLE cpw_vehicle_10s (
  event_ts       BIGINT,
  grid_id        STRING,
  vehicle_type   STRING,
  num_vehicle    DOUBLE,
  num_vehicle_c  DOUBLE,
  avg_soc        DOUBLE,
  rowtime AS TO_TIMESTAMP_LTZ(event_ts, 3),
  WATERMARK FOR rowtime AS rowtime - INTERVAL '30' SECOND
) WITH (
  'connector' = 'kafka', 'topic' = 'cpw-vehicle',
  'properties.bootstrap.servers' = 'localhost:9092',
  'properties.group.id' = 'cpw-10s-vehicle',
  'scan.startup.mode' = 'earliest-offset',
  'format' = 'json', 'json.ignore-parse-errors' = 'true'
);

CREATE TABLE cpw_power_10s (
  event_ts       BIGINT,
  grid_id        STRING,
  charge_load    DOUBLE,
  station_load   DOUBLE,
  pv_gen         DOUBLE,
  rowtime AS TO_TIMESTAMP_LTZ(event_ts, 3),
  WATERMARK FOR rowtime AS rowtime - INTERVAL '30' SECOND
) WITH (
  'connector' = 'kafka', 'topic' = 'cpw-power',
  'properties.bootstrap.servers' = 'localhost:9092',
  'properties.group.id' = 'cpw-10s-power',
  'scan.startup.mode' = 'earliest-offset',
  'format' = 'json', 'json.ignore-parse-errors' = 'true'
);

-- 窗口聚合结果（示例用 print；接入 MySQL 时将 connector 改为 jdbc 并指向 rt_grid_15min）
CREATE TABLE rt_grid_window_print (
  window_start  TIMESTAMP_LTZ(3),
  window_end    TIMESTAMP_LTZ(3),
  grid_id       STRING,
  charge_load   DOUBLE,
  veh           DOUBLE,
  chg_veh       DOUBLE
) WITH ('connector' = 'print');

INSERT INTO rt_grid_window_print
SELECT p.window_start, p.window_end, p.grid_id, p.charge_load, v.veh, v.chg_veh
FROM (
  SELECT window_start, window_end, grid_id, AVG(charge_load) AS charge_load
  FROM TABLE(TUMBLE(TABLE cpw_power_10s, DESCRIPTOR(rowtime), INTERVAL '15' MINUTE))
  GROUP BY window_start, window_end, grid_id
) p
JOIN (
  SELECT window_start, window_end, grid_id,
         SUM(num_vehicle) AS veh, SUM(num_vehicle_c) AS chg_veh
  FROM TABLE(TUMBLE(TABLE cpw_vehicle_10s, DESCRIPTOR(rowtime), INTERVAL '15' MINUTE))
  GROUP BY window_start, window_end, grid_id
) v ON p.grid_id = v.grid_id AND p.window_start = v.window_start;
