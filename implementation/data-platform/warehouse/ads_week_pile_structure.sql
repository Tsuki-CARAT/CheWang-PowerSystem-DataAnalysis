INSERT OVERWRITE TABLE cpw_ads.ads_pile_structure PARTITION (dt)
SELECT a.grp,a.pc,a.cap,a.pc/sum(a.pc) over(partition by x.dt),a.cap/sum(a.cap) over(partition by x.dt),x.dt
FROM (SELECT grp,count(*) AS pc,sum(kw) AS cap FROM (
 SELECT CASE WHEN pile_type IN ('v2g_inf','dc_inf') THEN 'inf' WHEN pile_type='ac' THEN 'ac'
 WHEN substr(pile_type,1,3)='v2g' THEN 'v2g' ELSE 'dc' END AS grp,
 cast(rated_power_kw AS bigint) AS kw FROM cpw_dim.dim_pile_info) p GROUP BY grp) a
 LATERAL VIEW explode(array('20260901','20260902','20260903','20260904','20260905','20260906','20260907')) x AS dt;
