SELECT 'KPI',dt,energy_kwh,avg_load_kw,load_ratio,peak_slot,peak_kw,peak_load_ratio,fault_rate_all,fault_rate_piled
FROM cpw_ads.ads_kpi;
SELECT 'CITY',dt,slot,charge_load_kw FROM cpw_ads.ads_region_series WHERE scope='city';
SELECT 'PILE',pile_group,pile_cnt,capacity_kw,count_share,capacity_share FROM cpw_ads.ads_pile_structure WHERE dt='20260907';
SELECT 'RANK',xzq_name,energy_kwh FROM cpw_ads.ads_district_supply WHERE dt='20260907' AND energy_rank=1;
SELECT 'STREET',xzq_name,jd_name,energy_kwh FROM cpw_ads.ads_street_daily WHERE dt='20260907' AND city_rank=1;
SELECT 'GAP',grid_id,xzq_name,jd_name,pile_cnt,gap_score FROM cpw_ads.ads_grid_gap WHERE dt='20260907' AND gap_rank=1;
SELECT 'MODEL','ads_forecast',count(*) FROM cpw_ads.ads_forecast;
SELECT 'MODEL','ads_forecast_series',count(*) FROM cpw_ads.ads_forecast_series;
SELECT 'MODEL','ads_forecast_metrics',count(*) FROM cpw_ads.ads_forecast_metrics;