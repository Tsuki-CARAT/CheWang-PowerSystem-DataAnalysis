SELECT * FROM rt_status;
SELECT * FROM rt_window;
SELECT window_start,rule_id,active,COUNT(*),MIN(metric_value),MAX(metric_value) FROM rt_alert GROUP BY window_start,rule_id,active;
SELECT window_start,count(*),sum(power_ticks),sum(vehicle_ticks),sum(missing_power),sum(missing_vehicle),sum(missing_pile),sum(online_piles) FROM rt_grid_15min GROUP BY window_start;