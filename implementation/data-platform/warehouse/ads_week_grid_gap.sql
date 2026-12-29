INSERT OVERWRITE TABLE cpw_ads.ads_grid_gap PARTITION (dt)
SELECT grid_id,xzq_name,jd_name,pile_cnt,veh_avg,chg_avg,load_ratio,avg_free,v99,p50,demand,supply,pressure,score,
 if(score IS NOT NULL,row_number() over(partition by dt order by score desc nulls last,grid_id),NULL),
 if(idle=1,row_number() over(partition by dt,idle order by avg_free desc,load_ratio,grid_id),NULL),dt
FROM (SELECT x.*,0.45*demand+0.25*(100-supply)+0.30*pressure AS score,
 if(pile_cnt>0 AND load_ratio<0.01 AND avg_free>0,1,0) AS idle
 FROM (SELECT g.*,t.v99,t.p50,
 least(100.0,g.veh_avg/nullif(t.v99,0)*100) AS demand,
 least(100.0,g.pile_cnt/nullif(t.p50,0)*100) AS supply,
 if(g.pile_cnt=0,0,least(100.0,greatest(0.0,g.load_ratio*100))) AS pressure
 FROM (SELECT * FROM cpw_ads.ads_grid_heatmap WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) g JOIN (SELECT dt,percentile_approx(veh_avg,0.99,30000) AS v99,
 percentile(if(pile_cnt>0,pile_cnt,NULL),0.5) AS p50 FROM (SELECT * FROM cpw_ads.ads_grid_heatmap WHERE dt IN ('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) g GROUP BY dt) t
 ON g.dt=t.dt) x) y;
