CREATE TABLE IF NOT EXISTS rt_grid_15min (
 grid_id VARCHAR(32) NOT NULL,window_start DATETIME NOT NULL,window_end DATETIME NOT NULL,
 charge_load DOUBLE,station_load DOUBLE,pv_gen DOUBLE,veh DOUBLE,chg_veh DOUBLE,avg_soc DOUBLE,
 charge_ratio DOUBLE,pile_cnt INT,capacity_kw DOUBLE,load_ratio DOUBLE,online_piles DOUBLE,
 pile_occupied DOUBLE,pile_free DOUBLE,pile_power DOUBLE,power_ticks INT,vehicle_ticks INT,
 missing_power TINYINT,missing_vehicle TINYINT,missing_pile TINYINT,dirty TINYINT,
 source_mode VARCHAR(24) NOT NULL,last_update DATETIME(3) NOT NULL,
 PRIMARY KEY(grid_id,window_start),KEY by_window(window_start,grid_id)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS rt_rule_config (
 rule_id VARCHAR(32) PRIMARY KEY,priority CHAR(2) NOT NULL,threshold DECIMAL(16,8) NOT NULL,
 updated_at DATETIME(3) DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
 CONSTRAINT cpw_rule_limits CHECK (
 (rule_id='R-OVERLOAD' AND threshold=0.05 AND priority='p0') OR
 (rule_id='R-MISSING' AND threshold BETWEEN 0 AND 1 AND priority='p1') OR
 (rule_id='R-CITY-PEAK' AND threshold>=0 AND priority='p1'))
);
INSERT IGNORE INTO rt_rule_config(rule_id,priority,threshold) VALUES ('R-OVERLOAD','p0',0.05),('R-CITY-PEAK','p1',230000),('R-MISSING','p1',0.05);
CREATE TABLE IF NOT EXISTS rt_alert (
 alert_id VARCHAR(120) PRIMARY KEY,rule_id VARCHAR(32) NOT NULL,priority CHAR(2) NOT NULL,
 grid_id VARCHAR(32),window_start DATETIME NOT NULL,window_end DATETIME NOT NULL,
 metric_value DOUBLE NOT NULL,threshold DOUBLE NOT NULL,source_mode VARCHAR(24) NOT NULL,
 active TINYINT NOT NULL DEFAULT 1,ack_by VARCHAR(96),ack_at DATETIME(3),
 last_update DATETIME(3) DEFAULT CURRENT_TIMESTAMP(3), KEY by_window(window_start,active,rule_id)
);
CREATE TABLE IF NOT EXISTS rt_window (
 window_start DATETIME PRIMARY KEY,window_end DATETIME NOT NULL,charge_load DOUBLE,
 veh DOUBLE,chg_veh DOUBLE,online_piles DOUBLE,missing_grids INT,missing_ratio DOUBLE,
 source_mode VARCHAR(24) NOT NULL,last_update DATETIME(3) NOT NULL
);
CREATE TABLE IF NOT EXISTS rt_progress(
 id INT PRIMARY KEY,last_update DATETIME(3),event_ts BIGINT,source_mode VARCHAR(24),late_events BIGINT DEFAULT 0
);
INSERT IGNORE INTO rt_progress(id) VALUES(1);
CREATE OR REPLACE VIEW rt_status AS SELECT p.last_update,p.event_ts,p.source_mode,p.late_events,
 CASE WHEN p.last_update IS NULL THEN 'waiting' WHEN TIMESTAMPDIFF(MICROSECOND,p.last_update,CURRENT_TIMESTAMP(3))<=8000000 THEN 'running' ELSE 'stale' END AS freshness
 FROM rt_progress p WHERE p.id=1;
CREATE OR REPLACE VIEW rt_window_compare AS
 SELECT w.*,a.kw AS offline_kw,a.veh AS offline_veh,a.chg AS offline_chg,
 w.charge_load-a.kw AS delta_kw,w.veh-a.veh AS delta_veh,w.chg_veh-a.chg AS delta_chg,
 (SELECT count(*) FROM rt_alert r WHERE r.window_start=w.window_start AND r.active=1) AS alert_count
 FROM rt_window w LEFT JOIN
 (SELECT dt,slot,sum(charge_load) AS kw,sum(veh) AS veh,sum(chg_veh) AS chg FROM ads_grid_15min GROUP BY dt,slot) a
 ON a.dt=DATE_FORMAT(w.window_start,'%Y%m%d') AND a.slot=1+HOUR(w.window_start)*4+FLOOR(MINUTE(w.window_start)/15);
CREATE OR REPLACE VIEW rt_p1_eval AS
 SELECT CONCAT(r.rule_id,'|',DATE_FORMAT(w.window_start,'%Y%m%d%H%i'),'|CITY') AS alert_id,r.rule_id,
 w.window_start,w.window_end,IF(r.rule_id='R-MISSING',w.missing_ratio,w.charge_load) AS metric_value,
 r.threshold,w.source_mode FROM rt_window w JOIN rt_rule_config r ON r.priority='p1';