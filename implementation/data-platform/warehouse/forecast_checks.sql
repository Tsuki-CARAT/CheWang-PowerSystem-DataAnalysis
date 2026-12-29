-- Query actual ORC rows, bypass metastore statistics.
SET hive.compute.query.using.stats=false;
SELECT 'DETAIL',slot,count(*),count(distinct grid_id),count(actual_kw),sum(scored),
 sum(if(placeholder=0 AND model_version='cpw-swin-v5' AND horizon=1 AND time_idx=575+slot
 AND data_date=cast('2026-09-07' AS date) AND source='cpw_dws.dws_model_82/20260901-20260907'
 AND p96=printf('%02d:%02d',cast((slot-1) DIV 4 AS int),cast((slot-1)%4*15 AS int))
 AND charge_load_kw>=0 AND pred_charging_vehicle>=0 AND missing_rate BETWEEN 0 AND 1
 AND lower_kw>=0 AND lower_kw<=charge_load_kw AND upper_kw>=charge_load_kw
 AND ((scored=1 AND dirty=0 AND actual_kw IS NOT NULL) OR (scored=0 AND actual_kw IS NULL)),0,1)),
 sum(if(scored=1,charge_load_kw,0.0)),sum(actual_kw),
 sum(abs(charge_load_kw-actual_kw)),sum(pow(charge_load_kw-actual_kw,2)),
 sum(if(actual_kw BETWEEN lower_kw AND upper_kw,1,0)),sum(placeholder),
 min(model_version),max(model_version),min(horizon),max(horizon)
FROM cpw_ads.ads_forecast WHERE dt='20260907' GROUP BY slot;
SELECT 'SERIES',slot,n_predicted,n_scored,pred_sum,actual_sum,lower_kw,upper_kw
FROM cpw_ads.ads_forecast_series WHERE dt='20260907' AND horizon=1
 AND data_date=cast('2026-09-07' AS date) AND model_version='cpw-swin-v5';
SELECT 'METRICS',n_scored,wape,mae,rmse,baseline_wape,model_version,
 get_json_object(report,'$.training.weight_sha'),get_json_object(report,'$.placeholder')
FROM cpw_ads.ads_forecast_metrics WHERE dt='20260907' AND horizon=1
 AND data_date=cast('2026-09-07' AS date);
SELECT 'TOTAL',count(*),count(actual_kw),sum(abs(charge_load_kw-actual_kw))/sum(abs(actual_kw)),
 avg(abs(charge_load_kw-actual_kw)),sqrt(avg(pow(charge_load_kw-actual_kw,2))),sum(placeholder)
FROM cpw_ads.ads_forecast WHERE dt='20260907';
SELECT 'SERIES_ROWS',count(*) FROM cpw_ads.ads_forecast_series WHERE dt='20260907';
SELECT 'METRIC_ROWS',count(*) FROM cpw_ads.ads_forecast_metrics WHERE dt='20260907';
