CREATE OR REPLACE VIEW cpw_ads.ads_gap_top50 AS
SELECT * FROM cpw_ads.ads_grid_gap WHERE gap_rank<=50;
CREATE OR REPLACE VIEW cpw_ads.ads_idle_top50 AS
SELECT * FROM cpw_ads.ads_grid_gap WHERE idle_rank<=50;
CREATE OR REPLACE VIEW cpw_ads.ads_new_site_top50 AS
SELECT * FROM (SELECT g.*,row_number() over(partition by dt order by gap_score desc,grid_id) AS site_rank
 FROM cpw_ads.ads_grid_gap g WHERE pile_cnt=0 AND gap_score IS NOT NULL) z WHERE site_rank<=50;
