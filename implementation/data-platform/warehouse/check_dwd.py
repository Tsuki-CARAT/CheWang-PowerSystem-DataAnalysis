"""Pilot gate, daily validation, repeatability and quality manifests for cpw_dwd."""
from load_dwd import *
from collections import defaultdict

REF = {r['date']:r for r in csv.DictReader((ROOT/'preparation/model/panel_audit.csv').open(encoding='utf-8-sig'))}
def checks(days):
    assert set(days)<=set(DAYS)
    scope="dt IN ("+','.join("'"+d+"'" for d in days)+")"
    statements=[]
    cols={}
    def put(t,fields,body):
        cols[t]=fields.split()
        statements.append(f"SELECT 'CPW:{t}',dt,{body}")
    for t,fields,aggs in [
        (TMP,'keyed vehicle_duplicate bad_after_dedup', 'count(*),sum(duplicate_count),sum(invalid_grid)'),
        (VEH,'vehicle_clean invalid_vehicle vehicle_bad_time','count(*),sum(dirty),sum(if(slot between 1 and 96 and time_idx=(cast(substr(dt,7,2) AS int)-1)*96+slot-1,0,1))'),
        (POW,'power_rows power_duplicates negative_power power_dirty', 'count(*),sum(duplicate_count),sum(if(charge_load<0,1,0)),sum(dirty)'),
        (WIDE,'pile_rows pile_duplicates wide_dirty', 'count(*),sum(duplicate_count),sum(dirty)'),
        (LONG,'long_rows negative_fields imbalance over_fields missing_rate_kw', 'count(*),sum(negative_power),sum(imbalance),sum(over_rating),sum(if(rated_kw is null,1,0))'),
        (TRI,'aligned matched three_sides mismatch negative_pile over_rating missing_power missing_vehicle missing_null_error dirty_aligned',
         'count(*),sum(1-missing_power),sum(1-missing_15min),sum(mismatch),sum(negative_pile),sum(over_rating),sum(missing_power),sum(missing_vehicle),sum(if((missing_power=1 and (charge_load is not null or delta_kw is not null)) or (missing_vehicle=1 and veh is not null),1,0)),sum(dirty)'),
        (QA,'audit_rows bad_id_keys audit_dup audit_neg_load audit_neg_pile audit_diff',
         "count(*),sum(if(reason='bad_id',1,0)),sum(if(reason='duplicate',affected_rows,0)),sum(if(reason='negative_load',1,0)),sum(if(reason='negative_power',1,0)),sum(if(reason='mismatch',1,0))")]:
        # Two commutative aggregate signatures for repeatability across different ORC layouts.
        names=[x.strip().split()[0] for x in SCHEMA[t].split(',')]
        fingerprint='hash('+','.join(names)+')'
        put(t,fields,f"{aggs},sum(cast({fingerprint} as bigint)),min({fingerprint}),max({fingerprint}) FROM {full(t)} WHERE {scope} GROUP BY dt")
    for t,keys in [(VEH,'grid_id,slot,vehicle_type'),(POW,'grid_id,slot'),(WIDE,'grid_id,slot'),(TRI,'grid_id,slot'),(LONG,'grid_id,slot')]:
        count='count(*) AS n'
        errors='n<>1'
        if t==LONG:
            count+=',count(distinct pile_type) AS types_n'
            errors='n<>12 or types_n<>12'
        put(t+'_keys',t+'_key_errors',f"sum(if({errors},1,0)) FROM (SELECT dt,{keys},{count} FROM {full(t)} WHERE {scope} GROUP BY dt,{keys}) z GROUP BY dt")
    return ';\n'.join(statements)+';\n',cols


def validate(days,label):
    queries,cols=checks(days)
    (HERE/f'dwd_checks_{label}.sql').write_text(queries,encoding='utf8')
    output=execute(preamble()+queries)
    rows={d:{} for d in days}
    sig={d:{} for d in days}
    for line in output.splitlines():
        if line.startswith('CPW:'):
            tag,day,*vals=line.split('\t')
            name=tag[4:]
            names=cols[name]
            rows[day].update(dict(zip(names,map(int,vals[:len(names)]))))
            sig[day][name]=vals[len(names):]
    problems={}
    for day,rec in rows.items():
        if len(sig[day])!=len(cols):
            raise ValueError((day,sig[day].keys(),output[-700:]))
        ref=REF[day]
        expect={k:int(ref[k]) for k in rec if k in ref and k not in ('missing_vehicle','missing_power')}
        expect.update(keyed=int(ref['vehicle_rows'])-int(ref['vehicle_duplicate']),
            vehicle_clean=int(ref['vehicle_rows'])-int(ref['vehicle_duplicate'])-int(ref['bad_after_dedup']),
            vehicle_bad_time=0,missing_rate_kw=0,aligned=int(ref['pile_rows']),
            missing_power=int(ref['pile_rows'])-int(ref['matched']),missing_null_error=0,
            bad_id_keys=int(ref['bad_after_dedup']),audit_dup=int(ref['vehicle_duplicate']),
            audit_neg_load=int(ref['negative_power']),audit_neg_pile=int(ref['negative_fields']),
            audit_diff=int(ref['mismatch']))
        expect.update({k:0 for k in rec if k.endswith('_key_errors')})
        for k,n in expect.items():
            if rec[k]!=n:
                problems[day+'_'+k]=[rec[k],n]
        rec['vehicle_rows']=rec['keyed']+rec['vehicle_duplicate']
        print(day,rec,flush=True)
    report=dict(verified=not problems,metrics=rows,signatures=sig,discrepancies=problems,
                evaluated_at=datetime.now(timezone.utc).isoformat())
    (HERE/f'dwd_{label}.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    if problems:raise ValueError(problems)
    return report

def log(phase,status):
    with (HERE/'dwd_runs.jsonl').open('a',encoding='utf8') as f:
        print(json.dumps(dict(phase=phase,status=status,at=datetime.now(timezone.utc).isoformat(),
            sha256=hashlib.sha256((HERE/'load_dwd.py').read_bytes()).hexdigest())),file=f)
    print(phase,status,flush=True)

def run():
    pilot=DAYS[-1]
    phase='pilot'
    try:
        log(phase,'checking')
        first=validate([pilot],'pilot')
        log(phase,'passed')
        for day in DAYS:
            phase=day
            log(day,'running')
            load(day)
            log(day,'written')
        phase='week'
        week=validate(DAYS,'week')
        if first['metrics'][pilot]!=week['metrics'][pilot] or first['signatures'][pilot]!=week['signatures'][pilot]:
            raise ValueError('Repeat mismatch')
        with (HERE/'dwd_audit.csv').open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=['dt',*week['metrics'][pilot]])
            writer.writeheader()
            for day in DAYS: writer.writerow(dict(dt=day,**week['metrics'][day]))
        log('week','passed including repeat')
    except Exception as exc:
        log(phase,'failed '+str(exc)[:250])
        raise

if __name__=='__main__':run()
