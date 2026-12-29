INSERT OVERWRITE TABLE cpw_ads.ads_region_series PARTITION (dt)
SELECT if(xzq_name IS NULL,'city','district'),xzq_name,cast(NULL AS string),slot,max(p96),
 sum(charge_load_kw),sum(vehicle_count),sum(chg_veh),sum(capacity_kw),sum(charge_load_kw)/nullif(sum(capacity_kw),0),
 sum(missing_power),sum(missing_pile),sum(missing_vehicle),sum(missing_15min),sum(dirty),max(fault_window),dt
FROM (SELECT * FROM cpw_ads.ads_street_series WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) s GROUP BY dt,slot,xzq_name GROUPING SETS ((dt,slot,xzq_name),(dt,slot));
