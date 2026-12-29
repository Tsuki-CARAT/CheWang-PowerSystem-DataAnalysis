DELIMITER //
CREATE PROCEDURE IF NOT EXISTS cpw_set_p1(IN p_rule VARCHAR(32),IN p_threshold DECIMAL(16,8))
SQL SECURITY INVOKER
BEGIN
 IF p_rule IS NULL OR p_rule NOT IN ('R-CITY-PEAK','R-MISSING') OR p_threshold IS NULL OR p_threshold<0 OR (p_rule='R-MISSING' AND p_threshold>1) THEN
   SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='Only valid p1 thresholds may be changed';
 END IF;
 UPDATE rt_rule_config SET threshold=p_threshold WHERE rule_id=p_rule;
 UPDATE rt_alert SET active=0 WHERE rule_id=p_rule;
 INSERT INTO rt_alert(alert_id,rule_id,priority,grid_id,window_start,window_end,metric_value,threshold,source_mode)
 SELECT e.alert_id,e.rule_id,'p1',NULL,e.window_start,e.window_end,e.metric_value,e.threshold,e.source_mode
 FROM rt_p1_eval e WHERE e.rule_id=p_rule AND e.metric_value>e.threshold
 ON DUPLICATE KEY UPDATE active=1,metric_value=e.metric_value,threshold=e.threshold,last_update=CURRENT_TIMESTAMP(3);
END//
DELIMITER ;
CREATE OR REPLACE VIEW rt_active_alert AS SELECT * FROM rt_alert WHERE active=1;
CREATE OR REPLACE VIEW rt_grid_compare AS
 SELECT r.*,a.charge_load AS offline_kw,a.veh AS offline_veh,a.chg_veh AS offline_chg,
 a.avg_soc AS offline_soc,a.pile_total AS offline_piles,a.pile_power_kw AS offline_pile_kw,
 a.pile_occupied AS offline_occ,a.pile_free AS offline_free,a.station_load AS offline_station,
 a.pv_gen AS offline_pv,a.slot,a.missing_power AS offline_mp,a.missing_vehicle AS offline_mv,a.missing_pile AS offline_ml
 FROM rt_grid_15min r LEFT JOIN ads_grid_15min a ON a.dt=DATE_FORMAT(r.window_start,'%Y%m%d')
 AND a.slot=HOUR(r.window_start)*4+FLOOR(MINUTE(r.window_start)/15)+1 AND a.grid_id=r.grid_id;