SET hive.execution.engine=tez;
SET hive.compute.query.using.stats=false;
SET hive.exec.reducers.bytes.per.reducer=100000000;
SET hive.exec.reducers.max=8;
SET hive.vectorized.execution.enabled=false;
SET hive.auto.convert.join=false;
INSERT OVERWRITE TABLE cpw_dwd.vehicle_keyed PARTITION (dt='20260907')
SELECT v.grid_id,'2026-09-07',substr(start_time_15min,12,5),slot,576+slot-1,
  start_time_15min,vehicle_type,num_vehicle,num_vehicle_d,num_vehicle_p,num_vehicle_c,avg_soc,copies-1,
  CASE WHEN num_vehicle < 0 OR num_vehicle IS NULL OR num_vehicle_d < 0 OR num_vehicle_d IS NULL OR num_vehicle_p < 0 OR num_vehicle_p IS NULL OR num_vehicle_c < 0 OR num_vehicle_c IS NULL OR avg_soc<0 OR avg_soc>100 OR num_vehicle_d+num_vehicle_p+num_vehicle_c>num_vehicle+0.001 OR substr(start_time_15min,1,10)<>'2026-09-07' OR slot NOT BETWEEN 1 AND 96 OR substr(start_time_15min,15,2) NOT IN ('00','15','30','45') THEN 1 ELSE 0 END, CASE WHEN g.grid_id IS NULL THEN 1 ELSE 0 END
FROM (
 SELECT start_time_15min,grid_id,vehicle_type, CAST(num_vehicle AS DOUBLE) AS num_vehicle, CAST(num_vehicle_d AS DOUBLE) AS num_vehicle_d, CAST(num_vehicle_p AS DOUBLE) AS num_vehicle_p, CAST(num_vehicle_c AS DOUBLE) AS num_vehicle_c, CAST(avg_soc AS DOUBLE) AS avg_soc,
  CAST(substr(start_time_15min,12,2) AS INT)*4+CAST(substr(start_time_15min,15,2) AS INT) DIV 15+1 AS slot,
  count(*) OVER (PARTITION BY start_time_15min,grid_id,vehicle_type) AS copies,
  row_number() OVER (PARTITION BY start_time_15min,grid_id,vehicle_type ORDER BY num_vehicle,num_vehicle_d,num_vehicle_p,num_vehicle_c,avg_soc) AS rn
 FROM cpw_ods.ods_vehicle_15min WHERE dt='20260907'
) v LEFT JOIN cpw_dim.dim_grid g ON v.grid_id=g.grid_id
WHERE v.rn=1;
INSERT OVERWRITE TABLE cpw_dwd.dwd_vehicle_15min PARTITION (dt='20260907')
SELECT grid_id,data_date,p96,slot,time_idx,start_time_15min,vehicle_type,
 num_vehicle,num_vehicle_d,num_vehicle_p,num_vehicle_c,avg_soc,duplicate_count,dirty FROM (SELECT * FROM cpw_dwd.vehicle_keyed WHERE dt='20260907') v WHERE invalid_grid=0;
INSERT OVERWRITE TABLE cpw_dwd.dwd_power_15min PARTITION (dt='20260907')
SELECT grid_id,data_date,p96,slot,time_idx,horizon,charge_load,pv_gen,station_load,copies-1,CASE WHEN charge_load<0 OR charge_load IS NULL OR data_date<>'2026-09-07' OR slot NOT BETWEEN 1 AND 96 OR time_idx<>576+slot-1 OR p96<>concat(lpad(cast((slot-1) DIV 4 AS STRING),2,'0'),':',lpad(cast(((slot-1)%4)*15 AS STRING),2,'0')) THEN 1 ELSE 0 END
FROM (SELECT grid_id,data_date AS data_date,p96,CAST(slot AS INT) AS slot,CAST(time_idx AS INT) AS time_idx,
 CAST(horizon AS INT) AS horizon,CAST(charge_load AS DOUBLE) AS charge_load, CAST(pv_gen AS DOUBLE) AS pv_gen, CAST(station_load AS DOUBLE) AS station_load,
 count(*) OVER (PARTITION BY grid_id,slot) AS copies,
 row_number() OVER (PARTITION BY grid_id,slot ORDER BY time_idx,p96,charge_load,pv_gen,station_load) AS rn
 FROM cpw_ods.ods_power_15min WHERE dt='20260907') x WHERE rn=1;
INSERT OVERWRITE TABLE cpw_dwd.dwd_pile_15min PARTITION (dt='20260907')
SELECT grid_id,data_date,p96,slot,time_idx,horizon,v2g_30_t,v2g_30_o,v2g_30_f,v2g_30_p,v2g_60_t,v2g_60_o,v2g_60_f,v2g_60_p,v2g_120_t,v2g_120_o,v2g_120_f,v2g_120_p,v2g_inf_t,v2g_inf_o,v2g_inf_f,v2g_inf_p,ac_t,ac_o,ac_f,ac_p,dc_30_t,dc_30_o,dc_30_f,dc_30_p,dc_60_t,dc_60_o,dc_60_f,dc_60_p,dc_120_t,dc_120_o,dc_120_f,dc_120_p,dc_250_t,dc_250_o,dc_250_f,dc_250_p,dc_480_t,dc_480_o,dc_480_f,dc_480_p,dc_1k_t,dc_1k_o,dc_1k_f,dc_1k_p,dc_inf_t,dc_inf_o,dc_inf_f,dc_inf_p,swap_orders,copies-1,CASE WHEN v2g_30_p<0 OR v2g_30_p IS NULL OR v2g_30_t<>v2g_30_o+v2g_30_f OR v2g_60_p<0 OR v2g_60_p IS NULL OR v2g_60_t<>v2g_60_o+v2g_60_f OR v2g_120_p<0 OR v2g_120_p IS NULL OR v2g_120_t<>v2g_120_o+v2g_120_f OR v2g_inf_p<0 OR v2g_inf_p IS NULL OR v2g_inf_t<>v2g_inf_o+v2g_inf_f OR ac_p<0 OR ac_p IS NULL OR ac_t<>ac_o+ac_f OR dc_30_p<0 OR dc_30_p IS NULL OR dc_30_t<>dc_30_o+dc_30_f OR dc_60_p<0 OR dc_60_p IS NULL OR dc_60_t<>dc_60_o+dc_60_f OR dc_120_p<0 OR dc_120_p IS NULL OR dc_120_t<>dc_120_o+dc_120_f OR dc_250_p<0 OR dc_250_p IS NULL OR dc_250_t<>dc_250_o+dc_250_f OR dc_480_p<0 OR dc_480_p IS NULL OR dc_480_t<>dc_480_o+dc_480_f OR dc_1k_p<0 OR dc_1k_p IS NULL OR dc_1k_t<>dc_1k_o+dc_1k_f OR dc_inf_p<0 OR dc_inf_p IS NULL OR dc_inf_t<>dc_inf_o+dc_inf_f OR data_date<>'2026-09-07' OR slot NOT BETWEEN 1 AND 96 OR time_idx<>576+slot-1 OR p96<>concat(lpad(cast((slot-1) DIV 4 AS STRING),2,'0'),':',lpad(cast(((slot-1)%4)*15 AS STRING),2,'0')) THEN 1 ELSE 0 END
FROM (SELECT grid_id,d AS data_date,p96,CAST(slot AS INT) AS slot,CAST(time_idx AS INT) AS time_idx,
 CAST(horizon AS INT) AS horizon,CAST(v2g_30_t AS DOUBLE) AS v2g_30_t, CAST(v2g_30_o AS DOUBLE) AS v2g_30_o, CAST(v2g_30_f AS DOUBLE) AS v2g_30_f, CAST(v2g_30_p AS DOUBLE) AS v2g_30_p, CAST(v2g_60_t AS DOUBLE) AS v2g_60_t, CAST(v2g_60_o AS DOUBLE) AS v2g_60_o, CAST(v2g_60_f AS DOUBLE) AS v2g_60_f, CAST(v2g_60_p AS DOUBLE) AS v2g_60_p, CAST(v2g_120_t AS DOUBLE) AS v2g_120_t, CAST(v2g_120_o AS DOUBLE) AS v2g_120_o, CAST(v2g_120_f AS DOUBLE) AS v2g_120_f, CAST(v2g_120_p AS DOUBLE) AS v2g_120_p, CAST(v2g_inf_t AS DOUBLE) AS v2g_inf_t, CAST(v2g_inf_o AS DOUBLE) AS v2g_inf_o, CAST(v2g_inf_f AS DOUBLE) AS v2g_inf_f, CAST(v2g_inf_p AS DOUBLE) AS v2g_inf_p, CAST(ac_t AS DOUBLE) AS ac_t, CAST(ac_o AS DOUBLE) AS ac_o, CAST(ac_f AS DOUBLE) AS ac_f, CAST(ac_p AS DOUBLE) AS ac_p, CAST(dc_30_t AS DOUBLE) AS dc_30_t, CAST(dc_30_o AS DOUBLE) AS dc_30_o, CAST(dc_30_f AS DOUBLE) AS dc_30_f, CAST(dc_30_p AS DOUBLE) AS dc_30_p, CAST(dc_60_t AS DOUBLE) AS dc_60_t, CAST(dc_60_o AS DOUBLE) AS dc_60_o, CAST(dc_60_f AS DOUBLE) AS dc_60_f, CAST(dc_60_p AS DOUBLE) AS dc_60_p, CAST(dc_120_t AS DOUBLE) AS dc_120_t, CAST(dc_120_o AS DOUBLE) AS dc_120_o, CAST(dc_120_f AS DOUBLE) AS dc_120_f, CAST(dc_120_p AS DOUBLE) AS dc_120_p, CAST(dc_250_t AS DOUBLE) AS dc_250_t, CAST(dc_250_o AS DOUBLE) AS dc_250_o, CAST(dc_250_f AS DOUBLE) AS dc_250_f, CAST(dc_250_p AS DOUBLE) AS dc_250_p, CAST(dc_480_t AS DOUBLE) AS dc_480_t, CAST(dc_480_o AS DOUBLE) AS dc_480_o, CAST(dc_480_f AS DOUBLE) AS dc_480_f, CAST(dc_480_p AS DOUBLE) AS dc_480_p, CAST(dc_1k_t AS DOUBLE) AS dc_1k_t, CAST(dc_1k_o AS DOUBLE) AS dc_1k_o, CAST(dc_1k_f AS DOUBLE) AS dc_1k_f, CAST(dc_1k_p AS DOUBLE) AS dc_1k_p, CAST(dc_inf_t AS DOUBLE) AS dc_inf_t, CAST(dc_inf_o AS DOUBLE) AS dc_inf_o, CAST(dc_inf_f AS DOUBLE) AS dc_inf_f, CAST(dc_inf_p AS DOUBLE) AS dc_inf_p, CAST(swap_orders AS DOUBLE) AS swap_orders,
 count(*) OVER (PARTITION BY grid_id,slot) AS copies,
 row_number() OVER (PARTITION BY grid_id,slot ORDER BY time_idx,p96,v2g_30_t,v2g_30_o,v2g_30_f,v2g_30_p,v2g_60_t,v2g_60_o,v2g_60_f,v2g_60_p,v2g_120_t,v2g_120_o,v2g_120_f,v2g_120_p,v2g_inf_t,v2g_inf_o,v2g_inf_f,v2g_inf_p,ac_t,ac_o,ac_f,ac_p,dc_30_t,dc_30_o,dc_30_f,dc_30_p,dc_60_t,dc_60_o,dc_60_f,dc_60_p,dc_120_t,dc_120_o,dc_120_f,dc_120_p,dc_250_t,dc_250_o,dc_250_f,dc_250_p,dc_480_t,dc_480_o,dc_480_f,dc_480_p,dc_1k_t,dc_1k_o,dc_1k_f,dc_1k_p,dc_inf_t,dc_inf_o,dc_inf_f,dc_inf_p,swap_orders) AS rn
 FROM cpw_ods.ods_pile_15min WHERE dt='20260907') x WHERE rn=1;
INSERT OVERWRITE TABLE cpw_dwd.dwd_pile_long PARTITION (dt='20260907')
SELECT a.grid_id,a.data_date,a.p96,a.slot,a.time_idx,a.pile_type,a.total,a.occupied,a.free_cnt,a.kw,r.rated_kw,
 CASE WHEN a.kw<0 THEN 1 ELSE 0 END, CASE WHEN a.kw>a.occupied*r.rated_kw+0.5 THEN 1 ELSE 0 END, CASE WHEN a.total<>a.occupied+a.free_cnt THEN 1 ELSE 0 END, CASE WHEN a.kw<0 OR a.kw>a.occupied*r.rated_kw+0.5 OR a.total<>a.occupied+a.free_cnt OR a.kw IS NULL OR a.total IS NULL OR a.occupied IS NULL OR a.free_cnt IS NULL OR r.rated_kw IS NULL THEN 1 ELSE 0 END
FROM (SELECT grid_id,data_date,p96,slot,time_idx,b.* FROM (SELECT * FROM cpw_dwd.dwd_pile_15min WHERE dt='20260907') w
 LATERAL VIEW stack(12,'v2g_30',v2g_30_t,v2g_30_o,v2g_30_f,v2g_30_p,
 'v2g_60',v2g_60_t,v2g_60_o,v2g_60_f,v2g_60_p,
 'v2g_120',v2g_120_t,v2g_120_o,v2g_120_f,v2g_120_p,
 'v2g_inf',v2g_inf_t,v2g_inf_o,v2g_inf_f,v2g_inf_p,
 'ac',ac_t,ac_o,ac_f,ac_p,
 'dc_30',dc_30_t,dc_30_o,dc_30_f,dc_30_p,
 'dc_60',dc_60_t,dc_60_o,dc_60_f,dc_60_p,
 'dc_120',dc_120_t,dc_120_o,dc_120_f,dc_120_p,
 'dc_250',dc_250_t,dc_250_o,dc_250_f,dc_250_p,
 'dc_480',dc_480_t,dc_480_o,dc_480_f,dc_480_p,
 'dc_1k',dc_1k_t,dc_1k_o,dc_1k_f,dc_1k_p,
 'dc_inf',dc_inf_t,dc_inf_o,dc_inf_f,dc_inf_p) b AS pile_type,total,occupied,free_cnt,kw) a
LEFT JOIN (SELECT pile_type,MAX(CAST(rated_power_kw AS DOUBLE)) AS rated_kw FROM cpw_dim.dim_pile_info GROUP BY pile_type) r ON a.pile_type=r.pile_type;
INSERT OVERWRITE TABLE cpw_dwd.tri_aligned PARTITION (dt='20260907')
SELECT a.grid_id,a.data_date,a.p96,a.slot,a.time_idx,
 p.charge_load,p.pv_gen,p.station_load,v.veh,v.chg_veh,v.avg_soc,a.pile_power_kw,
 ABS(p.charge_load-a.pile_power_kw),
 CASE WHEN p.grid_id IS NULL THEN 1 ELSE 0 END, CASE WHEN v.grid_id IS NULL THEN 1 ELSE 0 END, CASE WHEN p.grid_id IS NULL OR v.grid_id IS NULL THEN 1 ELSE 0 END,
 CASE WHEN ABS(p.charge_load-a.pile_power_kw)>0.5 THEN 1 ELSE 0 END,
 a.negative_pile,a.over_rating,a.imbalance,
 CASE WHEN a.dirty=1 OR p.dirty=1 OR v.dirty=1 OR ABS(p.charge_load-a.pile_power_kw)>0.5 THEN 1 ELSE 0 END
FROM (SELECT grid_id,data_date,p96,slot,time_idx,
 CASE WHEN count(pile_power)=12 THEN sum(pile_power) END AS pile_power_kw,
 max(negative_power) AS negative_pile,max(over_rating) AS over_rating,max(imbalance) AS imbalance,max(dirty) AS dirty
 FROM (SELECT * FROM cpw_dwd.dwd_pile_long WHERE dt='20260907') l GROUP BY grid_id,data_date,p96,slot,time_idx) a
LEFT JOIN (SELECT * FROM cpw_dwd.dwd_power_15min WHERE dt='20260907') p ON a.grid_id=p.grid_id AND a.slot=p.slot
LEFT JOIN (SELECT grid_id,slot,sum(num_vehicle) AS veh,sum(num_vehicle_c) AS chg_veh,
 sum(num_vehicle*avg_soc)/nullif(sum(CASE WHEN avg_soc IS NOT NULL THEN num_vehicle END),0) AS avg_soc,
 max(dirty) AS dirty FROM (SELECT * FROM cpw_dwd.dwd_vehicle_15min WHERE dt='20260907') u GROUP BY grid_id,slot) v
 ON a.grid_id=v.grid_id AND a.slot=v.slot;
INSERT OVERWRITE TABLE cpw_dwd.dwd_quality_audit PARTITION (dt='20260907')
SELECT grid_id,slot,'vehicle' AS source_side,vehicle_type AS item,'duplicate' AS reason,CAST(duplicate_count AS BIGINT) AS affected_rows,CAST(duplicate_count AS STRING) AS raw_value FROM (SELECT * FROM cpw_dwd.vehicle_keyed WHERE dt='20260907') a WHERE duplicate_count>0
UNION ALL
SELECT grid_id,slot,'power' AS source_side,'charge_load' AS item,'duplicate' AS reason,CAST(duplicate_count AS BIGINT) AS affected_rows,CAST(duplicate_count AS STRING) AS raw_value FROM (SELECT * FROM cpw_dwd.dwd_power_15min WHERE dt='20260907') a WHERE duplicate_count>0
UNION ALL
SELECT grid_id,slot,'pile' AS source_side,'slot' AS item,'duplicate' AS reason,CAST(duplicate_count AS BIGINT) AS affected_rows,CAST(duplicate_count AS STRING) AS raw_value FROM (SELECT * FROM cpw_dwd.dwd_pile_15min WHERE dt='20260907') a WHERE duplicate_count>0;
INSERT INTO TABLE cpw_dwd.dwd_quality_audit PARTITION (dt='20260907')
SELECT grid_id,slot,'vehicle' AS source_side,vehicle_type AS item,'bad_id' AS reason,CAST(1 AS BIGINT) AS affected_rows,CAST(grid_id AS STRING) AS raw_value FROM (SELECT * FROM cpw_dwd.vehicle_keyed WHERE dt='20260907') a WHERE invalid_grid=1
UNION ALL
SELECT grid_id,slot,'vehicle' AS source_side,vehicle_type AS item,'invalid_vehicle' AS reason,CAST(1 AS BIGINT) AS affected_rows,CAST(num_vehicle AS STRING) AS raw_value FROM (SELECT * FROM cpw_dwd.vehicle_keyed WHERE dt='20260907') a WHERE dirty=1
UNION ALL
SELECT grid_id,slot,'power' AS source_side,'charge_load' AS item,'negative_load' AS reason,CAST(1 AS BIGINT) AS affected_rows,CAST(charge_load AS STRING) AS raw_value FROM (SELECT * FROM cpw_dwd.dwd_power_15min WHERE dt='20260907') a WHERE charge_load<0;
INSERT INTO TABLE cpw_dwd.dwd_quality_audit PARTITION (dt='20260907')
SELECT grid_id,slot,'pile' AS source_side,pile_type AS item,'negative_power' AS reason,CAST(1 AS BIGINT) AS affected_rows,CAST(pile_power AS STRING) AS raw_value FROM (SELECT * FROM cpw_dwd.dwd_pile_long WHERE dt='20260907') a WHERE negative_power=1
UNION ALL
SELECT grid_id,slot,'pile' AS source_side,pile_type AS item,'suspect_amplification' AS reason,CAST(1 AS BIGINT) AS affected_rows,CAST(pile_power AS STRING) AS raw_value FROM (SELECT * FROM cpw_dwd.dwd_pile_long WHERE dt='20260907') a WHERE over_rating=1
UNION ALL
SELECT grid_id,slot,'pile' AS source_side,pile_type AS item,'imbalance' AS reason,CAST(1 AS BIGINT) AS affected_rows,CAST(pile_total AS STRING) AS raw_value FROM (SELECT * FROM cpw_dwd.dwd_pile_long WHERE dt='20260907') a WHERE imbalance=1;
INSERT INTO TABLE cpw_dwd.dwd_quality_audit PARTITION (dt='20260907')
SELECT grid_id,slot,'aligned' AS source_side,'grid_slot' AS item,'missing_power' AS reason,CAST(1 AS BIGINT) AS affected_rows,CAST(delta_kw AS STRING) AS raw_value FROM (SELECT * FROM cpw_dwd.tri_aligned WHERE dt='20260907') a WHERE missing_power=1
UNION ALL
SELECT grid_id,slot,'aligned' AS source_side,'grid_slot' AS item,'missing_vehicle' AS reason,CAST(1 AS BIGINT) AS affected_rows,CAST(delta_kw AS STRING) AS raw_value FROM (SELECT * FROM cpw_dwd.tri_aligned WHERE dt='20260907') a WHERE missing_vehicle=1
UNION ALL
SELECT grid_id,slot,'aligned' AS source_side,'grid_slot' AS item,'mismatch' AS reason,CAST(1 AS BIGINT) AS affected_rows,CAST(delta_kw AS STRING) AS raw_value FROM (SELECT * FROM cpw_dwd.tri_aligned WHERE dt='20260907') a WHERE mismatch=1;
