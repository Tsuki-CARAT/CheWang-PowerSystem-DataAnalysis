INSERT OVERWRITE TABLE cpw_ads.ads_quality PARTITION (dt)
SELECT r.slot,r.p96,r.missing_power,r.missing_pile,r.missing_vehicle,r.missing_15min,r.dirty,
 r.fault_window,r.missing_power/d.ng,r.missing_power/d.np,r.dt FROM (SELECT * FROM cpw_ads.ads_region_series WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) r
 JOIN (SELECT dt,sum(grid_cnt) AS ng,sum(piled_grid_cnt) AS np FROM (SELECT * FROM cpw_ads.ads_district_supply WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) d GROUP BY dt) d
 ON r.dt=d.dt WHERE r.scope='city';
