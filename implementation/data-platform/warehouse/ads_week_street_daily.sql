INSERT OVERWRITE TABLE cpw_ads.ads_street_daily PARTITION (dt)
SELECT xzq_name,jd_name,count(*),sum(if(pile_cnt>0,1,0)),sum(station_cnt),sum(pile_cnt),sum(normal_pile_cnt),sum(capacity_kw),
 sum(normal_capacity_kw),sum(charge_load),sum(energy_kwh),sum(avg_load_kw),sum(avg_load_kw)/nullif(sum(capacity_kw),0),
 sum(veh_avg),sum(chg_avg),sum(veh_avg)/nullif(sum(pile_cnt),0),
 row_number() over(partition by dt order by sum(energy_kwh) desc,xzq_name,jd_name),
 row_number() over(partition by dt,xzq_name order by sum(energy_kwh) desc,jd_name),dt
FROM (SELECT * FROM cpw_ads.ads_grid_heatmap WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) g GROUP BY dt,xzq_name,jd_name;
