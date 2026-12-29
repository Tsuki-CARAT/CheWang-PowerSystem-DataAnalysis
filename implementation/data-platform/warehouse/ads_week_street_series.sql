INSERT OVERWRITE TABLE cpw_ads.ads_street_series PARTITION (dt)
SELECT a.xzq_name,a.jd_name,a.slot,a.p96,if(a.cap=0,0,b.kw),v.veh,v.chg,a.cap,b.kw/nullif(a.cap,0),
 coalesce(b.mp,0),coalesce(b.ml,0),coalesce(b.mv,0),coalesce(b.ma,0),coalesce(b.dirty,0),
 if(a.dt='20260907' and a.slot between 69 and 80,1,0),a.dt
FROM (SELECT m.xzq_name,m.jd_name,m.capacity_kw AS cap,z.dt,f.slot,
 printf('%02d:%02d',cast((f.slot-1) DIV 4 AS int),cast((f.slot-1)%4*15 AS int)) AS p96
 FROM cpw_dim.dim_street m LATERAL VIEW explode(array('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) z AS dt
 LATERAL VIEW explode(array(1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31,32,33,34,35,36,37,38,39,40,41,42,43,44,45,46,47,48,49,50,51,52,53,54,55,56,57,58,59,60,61,62,63,64,65,66,67,68,69,70,71,72,73,74,75,76,77,78,79,80,81,82,83,84,85,86,87,88,89,90,91,92,93,94,95,96)) f AS slot) a
LEFT JOIN (SELECT dt,xzq_name,jd_name,slot,sum(charge_load) AS kw,sum(missing_power) AS mp,
 sum(missing_pile) AS ml,sum(missing_vehicle) AS mv,sum(missing_15min) AS ma,sum(dirty) AS dirty
 FROM (SELECT * FROM cpw_ads.ads_grid_15min WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) h GROUP BY dt,xzq_name,jd_name,slot) b ON a.dt=b.dt AND a.xzq_name=b.xzq_name AND a.jd_name=b.jd_name AND a.slot=b.slot
LEFT JOIN (SELECT v.dt,c.xzq_name,c.jd_name,v.slot,sum(v.num_vehicle) AS veh,sum(v.num_vehicle_c) AS chg
 FROM (SELECT * FROM cpw_dwd.dwd_vehicle_15min WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) v JOIN cpw_dim.dim_grid_capacity c ON v.grid_id=c.grid_id GROUP BY v.dt,c.xzq_name,c.jd_name,v.slot) v
 ON a.dt=v.dt AND a.xzq_name=v.xzq_name AND a.jd_name=v.jd_name AND a.slot=v.slot;
