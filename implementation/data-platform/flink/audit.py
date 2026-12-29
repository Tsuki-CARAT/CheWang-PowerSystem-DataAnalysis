"""Read real result topics and SQL, verify P1 recomputation in a rolled-back transaction."""
from outage import query,status,D,BOOT,subprocess,json,time,sys
from confluent_kafka import Consumer,TopicPartition,Producer
import urllib.request,uuid,datetime
def api(path):
    return json.load(urllib.request.urlopen("http://127.0.0.1:18081/"+path,timeout=12))
def table(q):
    return [line.split('\t') for line in query(q).splitlines()]
def check(ok,detail):
    if not ok:raise ValueError(detail)
def read_topic(topic):
    c=Consumer({'bootstrap.servers':BOOT,'group.id':'cpw-flink-audit-'+uuid.uuid4().hex,
                'enable.auto.commit':False,'auto.offset.reset':'error'})
    try:
        offsets=[c.get_watermark_offsets(TopicPartition(topic,i),timeout=15) for i in range(3)]
        c.assign([TopicPartition(topic,i,lo) for i,(lo,hi) in enumerate(offsets)])
        total=sum(hi-lo for lo,hi in offsets)
        latest={}
        i=0
        while i<total:
            batch=c.consume(2000,timeout=4)
            check(batch,'consumer timed out')
            for msg in batch:
                if msg.error():raise RuntimeError(msg.error())
                k=msg.key().decode()
                v=json.loads(msg.value())
                expected=v['alert_id'] if topic=='cpw-alert' else v['grid_id']+'|'+v['window_start']
                check(k==expected and v['source_mode']=='ods_replay',k)
                latest[k]=v
                i+=1
        return total,latest
    finally:c.close()
def main():
    report={}
    pairs='charge_load:kw veh:veh chg_veh:chg avg_soc:soc online_piles:piles pile_power:pile_kw pile_occupied:occ pile_free:free station_load:station pv_gen:pv missing_power:mp missing_vehicle:mv missing_pile:ml'
    checks=[]
    for pair in pairs.split():
        a,b=pair.split(':')
        checks.append(f"sum(if(({a} is null)<>(offline_{b} is null) or abs({a}-offline_{b})>0.000001,1,0))")
    q="""select slot,count(*),sum(if(power_ticks<>90*(1-missing_power) or vehicle_ticks<>90*(1-missing_vehicle),1,0)),"""+','.join(checks)+""" from rt_grid_compare group by slot order by slot"""
    rows=table(q)
    print('comparisons',rows,flush=True)
    check(len(rows)>=2 and all(int(r[1])==5000 and not any(map(int,r[2:])) for r in rows),rows)
    report.update(compared=pairs,comparison_rows=rows,window_summary=table("SELECT * FROM rt_window_compare ORDER BY window_start"))
    report['rules']=table('SELECT * FROM rt_rule_config ORDER BY rule_id')
    report['active_alerts']=table("SELECT window_start,rule_id,count(*) FROM rt_active_alert GROUP BY window_start,rule_id ORDER BY window_start,rule_id")
    check(query("SELECT count(*) FROM rt_grid_15min r LEFT JOIN rt_active_alert a ON r.window_start=a.window_start AND a.grid_id=r.grid_id AND a.rule_id='R-OVERLOAD' WHERE IF(r.charge_load*20>r.capacity_kw,1,0)<>(a.alert_id IS NOT NULL)")=='0','overload')
    check(query("SELECT count(*) FROM rt_p1_eval r LEFT JOIN rt_active_alert a USING(alert_id) WHERE IF(r.metric_value>r.threshold,1,0)<>(a.alert_id IS NOT NULL)")=='0','p1')
    try:query("START TRANSACTION;CALL cpw_set_p1('R-OVERLOAD',0.1);ROLLBACK;")
    except RuntimeError as e:check('Only valid p1' in str(e),str(e))
    else:raise ValueError('P0 rule change accepted')
    report['fixed_p0_rejected']=True
    cond=" WHERE window_start IN ('2026-09-07 17:00:00','2026-09-07 17:15:00') AND rule_id="
    test=table("START TRANSACTION; CALL cpw_set_p1('R-CITY-PEAK',180000); SELECT COUNT(*) FROM rt_active_alert"+cond+"'R-CITY-PEAK'; CALL cpw_set_p1('R-CITY-PEAK',174246); SELECT COUNT(*) FROM rt_active_alert"+cond+"'R-CITY-PEAK'; CALL cpw_set_p1('R-MISSING',0.18); SELECT COUNT(*) FROM rt_active_alert"+cond+"'R-MISSING'; CALL cpw_set_p1('R-MISSING',0.175); SELECT COUNT(*) FROM rt_active_alert"+cond+"'R-MISSING'; ROLLBACK;")
    check(test==[['1'],['1'],['0'],['1']],test)
    check(report['rules']==table('SELECT * FROM rt_rule_config ORDER BY rule_id'),'rollback')
    report['recompute_rolled_back']=test
    n,g=read_topic('cpw-window-agg')
    m,a=read_topic('cpw-alert')
    print('outputs',n,len(g),m,len(a),flush=True)
    alerts={k for k,*_ in table('SELECT alert_id FROM rt_active_alert')}
    inactive=table("SELECT alert_id,window_start,window_end,grid_id,rule_id,metric_value,threshold,source_mode,priority FROM rt_alert WHERE active=0")
    for row in inactive:
        k=row[0]
        if k in a and a[k].get('active',1) and row[4]=='R-OVERLOAD' and abs(float(row[5])-0.05)<1e-10:
            value=dict(zip('alert_id window_start window_end grid_id rule_id metric_value threshold source_mode priority'.split(),row))
            value.update(active=0,metric_value=0.05,threshold=0.05,reason='threshold_equality_correction')
            producer=Producer({'bootstrap.servers':BOOT,'enable.idempotence':True,'partitioner':'murmur2_random'})
            errors=[]
            producer.produce('cpw-alert',key=k,value=json.dumps(value),on_delivery=lambda e,msg:errors.append(str(e)) if e else None)
            check(producer.flush(30)==0 and not errors,errors)
            report['corrected_alert']=k
            m,a=read_topic('cpw-alert')
    check({k for k,v in a.items() if v.get('active',1)}==alerts,'alert discrepancy')
    check(len(g)==len(rows)*5000,len(g))
    for gid,ts,kw,v,c in table("SELECT grid_id,window_start,charge_load,veh,chg_veh FROM rt_grid_15min"):
        item=g[gid+'|'+ts]
        for key,raw in [('charge_load',kw),('veh',v),('chg_veh',c)]:
            check(item[key] is None if raw=='NULL' else abs(item[key]-float(raw))<1e-6,(gid,key))
    report.update(raw_window_messages=n,unique_windows=len(g),raw_alert_messages=m,active_keys=len(alerts),status=status())
    job=next(x for x in api('jobs/overview')['jobs'] if x['state']=='RUNNING' and x['name']=='CPW-P3-15min')
    cp=api('jobs/'+job['jid']+'/checkpoints')
    report.update(job=job['jid'],checkpoints=cp['counts'],last_checkpoint=cp['latest']['completed']['external_path'])
    check(cp['counts']['completed']>=2 and cp['counts']['failed']==0,cp['counts'])
    (D/'acceptance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print('ACCEPTED',json.dumps(report,ensure_ascii=False))
if __name__=='__main__':main()
