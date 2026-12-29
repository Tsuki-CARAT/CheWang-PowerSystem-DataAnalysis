SELECT 'POP',dt,min(if(pile_cnt=0,gap_score,NULL)),max(if(pile_cnt=0,gap_score,NULL)),
 min(if(gap_rank<=50,gap_score,NULL)),sum(if(gap_rank<=50 and pile_cnt=0,1,0)),
 max(if(pile_cnt=0,veh_avg,NULL)),max(if(pile_cnt=0,chg_avg,NULL)),min(veh_p99),min(pile_p50),
 count(distinct if(pile_cnt=0,gap_score,null)),
 sum(if(abs(demand_score-least(100.0,veh_avg/veh_p99*100))>0.000001 OR
 abs(supply_score-least(100.0,pile_cnt/pile_p50*100))>0.000001 OR
 abs(pressure_score-if(pile_cnt=0,0,least(100.0,greatest(0.0,load_ratio*100))))>0.000001,1,0))
 FROM cpw_ads.ads_grid_gap GROUP BY dt;
SELECT 'gap',dt,count(*),count(distinct grid_id),sum(if(pile_cnt=0,1,0)) FROM cpw_ads.ads_gap_top50 GROUP BY dt;
SELECT 'idle',dt,count(*),count(distinct grid_id),sum(if(pile_cnt=0,1,0)) FROM cpw_ads.ads_idle_top50 GROUP BY dt;
SELECT 'new_site',dt,count(*),count(distinct grid_id),sum(if(pile_cnt=0,1,0)) FROM cpw_ads.ads_new_site_top50 GROUP BY dt;
