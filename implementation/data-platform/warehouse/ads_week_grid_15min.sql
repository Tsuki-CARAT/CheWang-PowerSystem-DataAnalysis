INSERT OVERWRITE TABLE cpw_ads.ads_grid_15min PARTITION (dt)
SELECT p.grid_id,p.xzq_name,p.jd_name,cast(g.centroid_x AS double),cast(g.centroid_y AS double),
 p.station_cnt,p.pile_cnt,p.normal_pile_cnt,p.capacity_kw,p.normal_capacity_kw,p.slot,p.p96,
 s.source_charge_load,s.source_pv_gen,s.source_station_load,s.source_veh,s.source_chg_veh,s.source_avg_soc,
 p.pile_total,p.pile_occupied,p.pile_free,p.pile_power_kw,s.source_charge_load/nullif(p.capacity_kw,0),
 s.source_chg_veh/nullif(s.source_veh,0),p.charge_load,p.veh,p.missing_power,p.missing_pile,p.missing_vehicle,
 p.missing_15min,p.dirty,p.fault_window,p.dt
FROM (SELECT * FROM cpw_dws.dws_panel WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) p
LEFT JOIN (SELECT * FROM cpw_dws.dws_source WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) s ON p.dt=s.dt AND p.grid_id=s.grid_id AND p.slot=s.slot
JOIN cpw_dim.dim_grid g ON p.grid_id=g.grid_id;
