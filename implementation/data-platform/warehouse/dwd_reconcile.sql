SELECT 'DELTA',dt,count(*),COUNT(delta_kw),SUM(IF(delta_kw>0.5,1,0)),
       percentile(CAST(ROUND(delta_kw*1000) AS BIGINT),0.5)/1000.0,
       max(delta_kw),sum(if(missing_vehicle=1 AND missing_power=1,1,0))
FROM cpw_dwd.tri_aligned GROUP BY dt ORDER BY dt;
SELECT 'ORPHAN',a.dt,count(*)
FROM cpw_dwd.tri_aligned a LEFT JOIN cpw_dim.dim_grid_capacity g ON a.grid_id=g.grid_id
WHERE g.grid_id IS NULL OR g.pile_cnt=0 GROUP BY a.dt;
