SET hive.execution.engine=tez;
SET hive.compute.query.using.stats=false;
SET hive.exec.reducers.bytes.per.reducer=100000000;
SET hive.exec.reducers.max=8;
SET hive.vectorized.execution.enabled=false;
SET hive.auto.convert.join=false;

SELECT 'DWS:dim',count(*),sum(if(pile_cnt>0,1,0)) FROM cpw_dim.dim_grid_capacity;
SELECT 'DWS:power',slot,count(*),cast(round(sum(charge_load)*1000) as bigint)
FROM cpw_dwd.dwd_power_15min WHERE dt='20260907' GROUP BY slot;
SELECT 'DWS:source',slot,count(source_charge_load),cast(round(sum(source_charge_load)*1000) as bigint)
FROM cpw_dws.dws_source WHERE dt='20260907' GROUP BY slot;
SELECT 'DWS:panel',slot,count(charge_load),cast(round(sum(charge_load)*1000) as bigint),
 sum(missing_power),sum(missing_pile),sum(missing_vehicle),sum(missing_15min),sum(fault_window)
FROM cpw_dws.dws_panel WHERE dt='20260907' GROUP BY slot;
