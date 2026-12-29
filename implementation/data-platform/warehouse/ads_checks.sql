SELECT 'ADS:grid_15min',dt,count(*),count(distinct concat_ws('|',coalesce(cast(grid_id as string),'-'),coalesce(cast(slot as string),'-'))),
 sum(missing_power), sum(missing_pile), sum(missing_vehicle), sum(missing_15min), sum(dirty), cast(round(sum(charge_load*0.25)*1000) as bigint), sum(if(slot between 1 and 96 AND p96=printf('%02d:%02d',cast((slot-1) DIV 4 AS int),cast((slot-1)%4*15 AS int)) AND pile_cnt>0 AND lon between 120 and 123 AND lat between 30 and 32
 AND (charge_load is null)=(missing_power=1) AND (veh is null)=(missing_vehicle=1)
 AND (load_ratio <=> charge_load/nullif(capacity_kw,0)) AND fault_window=if(dt='20260907' AND slot between 69 and 80,1,0),0,1)) FROM cpw_ads.ads_grid_15min GROUP BY dt;
SELECT 'ADS:grid_heatmap',dt,count(*),count(distinct concat_ws('|',coalesce(cast(grid_id as string),'-'))),
 cast(round(sum(energy_kwh)*1000) as bigint), round(sum(veh_avg)*96), sum(capacity_kw), sum(pile_cnt), sum(missing_power), sum(missing_pile), sum(missing_vehicle), sum(missing_15min), sum(dirty), sum(if(pile_cnt=0,1,0)), sum(if(lon between 120 and 123 and lat between 30 and 32 and
 ((pile_cnt=0 and charge_load=0 and veh_pile_ratio is null and load_ratio is null)
 or (pile_cnt>0 and abs(energy_kwh-avg_load_kw*24)<0.00001 and abs(load_ratio-avg_load_kw/capacity_kw)<0.000001)),0,1)) FROM cpw_ads.ads_grid_heatmap GROUP BY dt;
SELECT 'ADS:street_daily',dt,count(*),count(distinct concat_ws('|',coalesce(cast(xzq_name as string),'-'),coalesce(cast(jd_name as string),'-'))),
 cast(round(sum(energy_kwh)*1000) as bigint), round(sum(veh_avg)*96), sum(capacity_kw), sum(pile_cnt), count(distinct city_rank) FROM cpw_ads.ads_street_daily GROUP BY dt;
SELECT 'ADS:district_supply',dt,count(*),count(distinct concat_ws('|',coalesce(cast(xzq_name as string),'-'))),
 cast(round(sum(energy_kwh)*1000) as bigint), round(sum(veh_avg)*96), sum(capacity_kw), sum(pile_cnt), count(distinct energy_rank) FROM cpw_ads.ads_district_supply GROUP BY dt;
SELECT 'ADS:street_series',dt,count(*),count(distinct concat_ws('|',coalesce(cast(xzq_name as string),'-'),coalesce(cast(jd_name as string),'-'),coalesce(cast(slot as string),'-'))),
 sum(missing_power), sum(missing_pile), sum(missing_vehicle), sum(missing_15min), sum(dirty), cast(round(sum(charge_load_kw*0.25)*1000) as bigint), sum(vehicle_count), sum(if(slot between 1 and 96 AND p96=printf('%02d:%02d',cast((slot-1) DIV 4 AS int),cast((slot-1)%4*15 AS int)),0,1)) FROM cpw_ads.ads_street_series GROUP BY dt;
SELECT 'ADS:region_series',dt,count(*),count(distinct concat_ws('|',coalesce(cast(scope as string),'-'),coalesce(cast(xzq_name as string),'-'),coalesce(cast(slot as string),'-'))),
 cast(round(sum(if(scope='city',charge_load_kw*0.25,0))*1000) as bigint), cast(round(sum(if(scope='district',charge_load_kw*0.25,0))*1000) as bigint), sum(if(scope='city',vehicle_count,0)), sum(if(scope='city',1,0)), sum(if(slot between 1 and 96 AND p96=printf('%02d:%02d',cast((slot-1) DIV 4 AS int),cast((slot-1)%4*15 AS int)),0,1)) FROM cpw_ads.ads_region_series GROUP BY dt;
SELECT 'ADS:grid_gap',dt,count(*),count(distinct concat_ws('|',coalesce(cast(grid_id as string),'-'))),
 sum(if(gap_rank<=50,1,0)), sum(if(gap_rank<=50 and pile_cnt=0,1,0)), sum(if(idle_rank<=50,1,0)), sum(if(pile_cnt>0 and load_ratio<0.01,1,0)), count(distinct if(pile_cnt=0,gap_score,null)), min(pile_p50), min(veh_p99), sum(if(gap_score between 0 and 100 and abs(gap_score-(0.45*demand_score+0.25*(100-supply_score)+0.30*pressure_score))<0.000001
 and (pile_cnt>0 or (supply_score=0 and pressure_score=0)) and (idle_rank is null or (avg_free>0 and load_ratio<0.01 and pile_cnt>0)),0,1)) FROM cpw_ads.ads_grid_gap GROUP BY dt;
SELECT 'ADS:pile_structure',dt,count(*),count(distinct concat_ws('|',coalesce(cast(pile_group as string),'-'))),
 sum(pile_cnt), sum(capacity_kw), sum(count_share), sum(capacity_share), sum(if(pile_group='ac',pile_cnt,0)), sum(if(pile_group='ac',capacity_kw,0)) FROM cpw_ads.ads_pile_structure GROUP BY dt;
SELECT 'ADS:quality',dt,count(*),count(distinct concat_ws('|',coalesce(cast(slot as string),'-'))),
 sum(missing_power), sum(missing_pile), sum(missing_vehicle), sum(missing_15min), sum(dirty), sum(fault_window), sum(fault_window*missing_power), sum(if(slot between 1 and 96 AND p96=printf('%02d:%02d',cast((slot-1) DIV 4 AS int),cast((slot-1)%4*15 AS int)) and abs(missing_rate_all-missing_power/28110)<0.00000001 and abs(missing_rate_piled-missing_power/5000)<0.00000001,0,1)) FROM cpw_ads.ads_quality GROUP BY dt;
SELECT 'ADS:kpi',dt,count(*),count(distinct concat_ws('|',coalesce(cast(dt as string),'-'))),
 sum(missing_power), sum(missing_pile), sum(missing_vehicle), sum(missing_15min), sum(dirty), cast(round(sum(energy_kwh)*1000) as bigint), sum(pile_cnt), sum(capacity_kw), sum(fault_missing), sum(if(grid_cnt=28110 AND piled_grid_cnt=5000 AND station_cnt=11401 AND normal_pile_cnt=54987 AND normal_capacity_kw=6972965
 and abs(avg_load_kw*24-energy_kwh)<0.001 and abs(load_ratio-avg_load_kw/capacity_kw)<0.000001
 and abs(peak_load_ratio-peak_kw/capacity_kw)<0.000001 and (if(dt='20260907',
 fault_slots=12 and abs(fault_rate_all-10519/337320)<0.000001 and abs(fault_rate_piled-10519/60000)<0.000001,
 fault_slots=0 and fault_rate_all is null and fault_rate_piled is null)),0,1)) FROM cpw_ads.ads_kpi GROUP BY dt;
