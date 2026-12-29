INSERT OVERWRITE TABLE cpw_ads.ads_grid_heatmap PARTITION (dt)
SELECT g.grid_id,g.xzq_name,g.jd_name,cast(m.centroid_x AS double),cast(m.centroid_y AS double),
 g.station_cnt,g.pile_cnt,g.normal_pile_cnt,g.capacity_kw,g.normal_capacity_kw,
 if(g.pile_cnt=0,0,h.kw),if(g.pile_cnt=0,0,h.kw*0.25),if(g.pile_cnt=0,0,h.kw/96),
 h.kw/96/nullif(g.capacity_kw,0),v.veh/96,v.chg/96,v.veh/96/nullif(g.pile_cnt,0),
 h.avg_free,coalesce(v.n,0),h.mp,h.ml,h.mv,h.ma,h.dirty,g.dt
FROM (SELECT c.*,x.dt FROM cpw_dim.dim_grid_capacity c
 LATERAL VIEW explode(array('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) x AS dt) g
JOIN cpw_dim.dim_grid m ON g.grid_id=m.grid_id
LEFT JOIN (SELECT dt,grid_id,sum(charge_load) AS kw,avg(pile_free) AS avg_free,
 sum(missing_power) AS mp,sum(missing_pile) AS ml,sum(missing_vehicle) AS mv,
 sum(missing_15min) AS ma,sum(dirty) AS dirty FROM (SELECT * FROM cpw_ads.ads_grid_15min WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) h GROUP BY dt,grid_id) h
 ON g.grid_id=h.grid_id AND g.dt=h.dt
LEFT JOIN (SELECT dt,grid_id,sum(num_vehicle) AS veh,sum(num_vehicle_c) AS chg,count(distinct slot) AS n
 FROM (SELECT * FROM cpw_dwd.dwd_vehicle_15min WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) v GROUP BY dt,grid_id) v ON g.grid_id=v.grid_id AND g.dt=v.dt;
