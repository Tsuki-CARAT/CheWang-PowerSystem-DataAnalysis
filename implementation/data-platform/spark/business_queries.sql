-- Read-only examples for cpw_app. Server adapters should bind dates, grid IDs and limits.
SELECT dt, energy_kwh, peak_slot, peak_kw, peak_load_ratio
FROM cpw_app.ads_kpi WHERE dt='20260907';

SELECT xzq_name,energy_rank,energy_kwh,load_ratio
FROM cpw_app.ads_district_supply WHERE dt='20260907' ORDER BY energy_rank LIMIT 16;

SELECT grid_id,xzq_name,jd_name,gap_score,gap_rank FROM cpw_app.ads_grid_gap
WHERE dt='20260907' AND gap_rank<=50 ORDER BY gap_rank LIMIT 50;

SELECT slot, pred_sum, actual_sum, lower_kw, upper_kw, n_scored, n_predicted
FROM cpw_app.ads_forecast_series
WHERE data_date='2026-09-07' AND horizon=1 ORDER BY slot LIMIT 96;

SELECT grid_id, slot, p96, charge_load_kw, actual_kw, lower_kw, upper_kw, scored, dirty,
       pred_charging_vehicle, missing_rate, placeholder, model_version
FROM cpw_app.ads_forecast WHERE grid_id='123_133' AND data_date='2026-09-07'
AND horizon=1 ORDER BY slot LIMIT 96;

SELECT data_date, model_version, n_scored, 100*wape AS wape_pct, mae, rmse,
       100*baseline_wape AS baseline_pct,
       100*(1-wape/NULLIF(baseline_wape,0)) AS relative_gain_pct
FROM cpw_app.ads_forecast_metrics WHERE data_date='2026-09-07' AND horizon=1;

-- Confirm population, null preservation, non-placeholder coverage and H1 scores.
SELECT COUNT(*) AS n, COUNT(actual_kw) AS n_valid, SUM(placeholder) AS placeholders,
       SUM(ABS(charge_load_kw-actual_kw))/NULLIF(SUM(ABS(actual_kw)),0) AS wape,
       AVG(ABS(charge_load_kw-actual_kw)) AS mae, SQRT(AVG(POW(charge_load_kw-actual_kw,2))) AS rmse
FROM cpw_app.ads_forecast WHERE dt='20260907' AND horizon=1;
