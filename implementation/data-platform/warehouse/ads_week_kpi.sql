INSERT OVERWRITE TABLE cpw_ads.ads_kpi PARTITION (dt)
SELECT d.ng,d.np,d.ns,d.pc,d.npc,d.cap,d.ncap,r.kw*0.25,r.kw/96,r.kw/96/d.cap,r.peak_kw,r.peak_kw/d.cap,
 r.peak_slot,(d.cap-d.ncap)/d.cap,r.f,r.fm,r.fm/nullif(r.f*d.ng,0),r.fm/nullif(r.f*d.np,0),
 r.mp,r.ml,r.mv,r.ma,r.dirty,d.dt
FROM (SELECT dt,sum(grid_cnt) AS ng,sum(piled_grid_cnt) AS np,sum(station_cnt) AS ns,sum(pile_cnt) AS pc,
 sum(normal_pile_cnt) AS npc,sum(capacity_kw) AS cap,sum(normal_capacity_kw) AS ncap FROM (SELECT * FROM cpw_ads.ads_district_supply WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) d GROUP BY dt) d
JOIN (SELECT dt,sum(charge_load_kw) AS kw,max(charge_load_kw) AS peak_kw,min(if(rn=1,slot,NULL)) AS peak_slot,
 sum(fault_window) AS f,sum(fault_window*missing_power) AS fm,sum(missing_power) AS mp,sum(missing_pile) AS ml,
 sum(missing_vehicle) AS mv,sum(missing_15min) AS ma,sum(dirty) AS dirty
 FROM (SELECT *,row_number() over(partition by dt order by charge_load_kw desc,slot) AS rn FROM (SELECT * FROM cpw_ads.ads_region_series WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) r
 WHERE scope='city') x GROUP BY dt) r ON d.dt=r.dt;
