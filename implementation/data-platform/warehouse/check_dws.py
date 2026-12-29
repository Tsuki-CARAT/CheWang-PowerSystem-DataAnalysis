"""Validate the pilot before expanding to seven DWS partitions. No training or ADS writes."""
import csv, json, sys
from datetime import datetime, timezone
from load_dws import (HERE, ROOT, DAYS, META, NAMES, RAW, ALIASES, C, log, load, execute, preamble)

def read_rows(path,key):
    with path.open(encoding='utf-8-sig') as f:
        return {row[key]:row for row in csv.DictReader(f)}
REF=read_rows(ROOT/'preparation/model/panel_audit.csv','date')
DWD=read_rows(HERE/'dwd_audit.csv','dt')
SPLITS={d:s for s,dates in C['split'].items() for d in dates}
STARTS={dates[0] for dates in C['split'].values()}

def signature(schema,names):
    cols=[f.split()[0] for f in schema.split(',')]+names
    groups=['hash('+','.join(cols[i:i+20])+')' for i in range(0,len(cols),20)]
    h='hash('+','.join(groups)+')'
    return f'sum(cast({h} AS bigint)),min({h}),max({h})'

def checks(days):
    scope='dt IN ('+','.join("'"+d+"'" for d in days)+')'
    fields={}
    sql=[preamble(),'DESCRIBE cpw_dws.dws_model_82;']
    def put(tag,keys,body):
        fields[tag]=keys.split()
        sql.append(f"SELECT 'DWS:{tag}',dt,{body} GROUP BY dt;")
    all_null=' AND '.join(n+' IS NULL' for n in NAMES)
    cars=lambda i: '+'.join(f'coalesce(v{j:02},0)' for j in range(i,31,5))
    car_counts=','.join(f'count(v{j:02})' for j in range(1,31,5))
    put('panel',"""panel_rows pile_rows matched three_sides missing_pile missing_power missing_vehicle missing_15min
      dirty dirty_aligned mismatch fault_rows fault_power fault_pile fault_vehicle fault_any
      flag_errors time_errors null_errors ratio_errors balance_errors vehicle_errors invalid_grid
      taxi ride_hailing private_car heavy_truck light_medium_truck bus aligned_slot69_w independent_dirty""",
    f"""count(*),sum(1-missing_pile),count(charge_load),sum(1-missing_15min),
 sum(missing_pile),sum(missing_power),sum(missing_vehicle),sum(missing_15min),
 sum(dirty),sum((1-missing_pile)*dirty),sum(mismatch),
 sum(fault_window),sum(fault_window*missing_power),sum(fault_window*missing_pile),
 sum(fault_window*missing_vehicle),sum(fault_window*missing_15min),
 sum(if(missing_15min=greatest(missing_pile,missing_power,missing_vehicle)
   AND fault_window=if(dt='20260907' AND slot between 69 AND 80,1,0),0,1)),
 sum(if(slot between 1 AND 96 AND time_idx=(cast(substr(dt,7,2) AS int)-1)*96+slot-1
   AND replace(data_date,'-','')=dt AND p96=printf('%02d:%02d',cast((slot-1) DIV 4 AS int),cast((slot-1)%4*15 AS int)),0,1)),
 sum(if((missing_pile=1 AND NOT ({all_null})) OR ((charge_load is null)<>(missing_pile+missing_power>0))
   OR ((veh is null)<>(missing_pile+missing_vehicle>0)) OR ((pile_total is null)<>(missing_pile=1)),1,0)),
 sum(if((load_ratio <=> charge_load/nullif(capacity_kw,0)) AND
   (normal_capacity_ratio <=> charge_load/nullif(normal_capacity_kw,0)),0,1)),
 sum(if(pile_total<>pile_occupied+pile_free,1,0)),
 sum(if(veh<>{cars(1)} OR chg_veh<>{cars(4)},1,0)),
 sum(if(pile_cnt>0 AND capacity_kw>0 AND grid_id IS NOT NULL,0,1)),{car_counts},
 cast(round(sum(if(slot=69,charge_load,0))*1000) AS bigint),sum(missing_pile*dirty),
 {signature(META,NAMES)} FROM cpw_dws.dws_panel WHERE {scope}""")
    put('keys','grids key_errors capacity_kw normal_capacity_kw',f"""count(*),
 sum(if(n=96 AND distinct_slots=96 AND cap=cap_max AND normal=normal_max,0,1)),sum(cap),sum(normal)
 FROM (SELECT dt,grid_id,count(*) AS n,count(distinct slot) AS distinct_slots,
 min(capacity_kw) AS cap,max(capacity_kw) AS cap_max,min(normal_capacity_kw) AS normal,
 max(normal_capacity_kw) AS normal_max FROM cpw_dws.dws_panel WHERE {scope} GROUP BY dt,grid_id) k""")
    put('source','source_rows power_keys vehicle_keys source_vehicle_errors source_null_errors power_dirty vehicle_dirty source_slot69_w source_wh',
        f"""count(*),count(power_dirty),count(vehicle_dirty),
 sum(if(source_veh<>{cars(1)} OR source_chg_veh<>{cars(4)},1,0)),
 sum(if((source_charge_load IS NULL)<>(power_dirty IS NULL) OR (source_veh IS NULL)<>(vehicle_dirty IS NULL)
 OR (vehicle_dirty IS NULL AND power_dirty IS NULL),1,0)),sum(power_dirty),sum(vehicle_dirty),
 cast(round(sum(if(slot=69,source_charge_load,0))*1000) AS bigint),
 cast(round(sum(source_charge_load)*250) AS bigint),{signature(RAW,NAMES[52:])}
 FROM cpw_dws.dws_source WHERE {scope}""")
    split='CASE dt '+' '.join(f"WHEN '{d}' THEN '{SPLITS[d]}'" for d in days)+' END'
    put('labels','target_rows valid_targets midnight target_errors',f"""count(*),count(target_kw),sum(if(slot=1,1,0)),
 sum(if(input_time_idx=time_idx-1 AND split_name={split} AND (target_kw IS NULL OR target_kw>=0),0,1))
 FROM cpw_dws.dws_target_h1 WHERE {scope}""")
    return '\n'.join(sql)+'\n',fields

def validate(days,label):
    sql,fields=checks(days)
    (HERE/f'dws_checks_{label}.sql').write_text(sql,encoding='utf8')
    log('checking',label=label)
    output=execute(sql)
    desc=[]
    metrics={d:{} for d in days}
    signatures={d:{} for d in days}
    for line in output.splitlines():
        cells=line.split('\t')
        if line.startswith('DWS:'):
            tag,d,*values=cells
            name=tag[4:]
            keys=fields[name]
            metrics[d].update(dict(zip(keys,map(int,values[:len(keys)]),strict=True)))
            signatures[d][name]=values[len(keys):]
        elif len(cells)>=2 and cells[1] in ('string','int','double','bigint'):
            desc.append(cells[0].strip())
    errors={}
    if desc!=['dt','grid_id','data_date','slot','p96','time_idx']+ALIASES:
        errors['schema']=desc
    for d,m in metrics.items():
        if set(signatures[d])!=set(fields):
            raise RuntimeError(output[-1800:])
        ref=REF[d]
        expect={k:int(ref[k]) for k in ('pile_rows','matched','three_sides','missing_pile',
            'missing_vehicle','missing_power','missing_15min','mismatch')}
        expect.update(panel_rows=480000,grids=5000,dirty_aligned=int(DWD[d]['dirty_aligned']),
            fault_rows=60000 if d==DAYS[-1] else 0,
            fault_power=int(ref['fault_power']) if d==DAYS[-1] else 0,
            fault_pile=int(ref['fault_pile']) if d==DAYS[-1] else 0,
            power_keys=480000-int(ref['missing_power']),vehicle_keys=480000-int(ref['missing_vehicle']),
            midnight=0 if d in STARTS else 5000,target_rows=475000 if d in STARTS else 480000,
            capacity_kw=7176144,normal_capacity_kw=6972965,invalid_grid=0)
        expect.update({k:0 for k in m if k.endswith('_errors')})
        for key in ['taxi','ride_hailing','private_car','heavy_truck','light_medium_truck','bus','valid_targets']:
            if m[key]<=0: errors[d+key]=m[key]
        for key,val in expect.items():
            if m[key]!=val:errors[d+'_'+key]=[m[key],val]
        print(d,m,flush=True)
    report=dict(verified=not errors,metrics=metrics,signatures=signatures,columns=desc,discrepancies=errors,
                evaluated_at=datetime.now(timezone.utc).isoformat())
    (HERE/f'dws_{label}.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    if errors: raise ValueError(errors)
    log('verified',label=label)
    return report

def finish(pilot):
    week=validate(DAYS,'week')
    day=DAYS[-1]
    if any(pilot[k][day]!=week[k][day] for k in ['metrics','signatures']):
        raise ValueError('Pilot repeat differs, inspect metrics and hashes')
    with (HERE/'dws_audit.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=['dt',*week['metrics'][day]])
        writer.writeheader()
        for d in DAYS:writer.writerow(dict(dt=d,**week['metrics'][d]))
    log('repeat_passed',dt=day)

if __name__=='__main__':
    if sys.argv[1:]==['--week-check']:
        pilot=json.loads((HERE/'dws_pilot.json').read_text(encoding='utf8'))
        if not pilot['verified']:raise ValueError('Pilot failed')
        finish(pilot)
    elif not sys.argv[1:]:
        pilot=validate([DAYS[-1]],'pilot')
        for d in DAYS:load(d)
        finish(pilot)
    else:raise SystemExit('Use no arguments after loading pilot, or --week-check after all loads')
