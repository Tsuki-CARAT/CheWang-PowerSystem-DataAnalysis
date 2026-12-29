"""Kafka end-to-end acceptance, 2026-09-07 slot 69. No Flink job required."""
import csv,hashlib,json,math,random,subprocess,sys,time,uuid
from datetime import datetime,timezone,timedelta
from pathlib import Path
from confluent_kafka import Consumer,TopicPartition,TIMESTAMP_LOG_APPEND_TIME
from topics import BOOT,STREAMS,TOPICS
HERE=Path(__file__).resolve().parent
GEN=HERE.parents[2]/'realtime/gen_10s_stream.py'
sys.path.insert(0,str(GEN.parent))
from gen_10s_stream import PILE_TYPES
BASE=int(datetime(2026,9,7,17,tzinfo=timezone(timedelta(hours=8))).timestamp()*1000)
ARGS=['--only','all','--slots','69','--dt','20260907','--interval','10','--pile-include-zero','--rate','0','--bootstrap',BOOT]
V,W,P=STREAMS
def check(ok,why):
    if not ok:raise ValueError(why)
def marks(c):
    return {t:[c.get_watermark_offsets(TopicPartition(t,i),timeout=10)[1] for i in range(3)] for t in TOPICS}
def replay(c):
    lo=marks(c)
    subprocess.run([sys.executable,'-X','utf8','-u',str(GEN),*ARGS],check=True,timeout=1100)
    hi=marks(c)
    spans=dict(start=lo,end=hi)
    (HERE/'offsets.json').write_text(json.dumps(spans,indent=2))
    return spans
def compare(g,vals,refs):
    for u,v in zip(vals,refs,strict=True):
        check((u is None and v is None) or (u is not None and v is not None and math.isclose(u,v,abs_tol=1e-7,rel_tol=1e-10)),(g,u,v))
def test(c,spans,ref):
    lo,hi=spans['start'],spans['end']
    counts={t:sum(hi[t])-sum(lo[t]) for t in TOPICS}
    print('offset counts',counts,flush=True)
    expected={V:4968*90,W:4108*90,P:4069*12*90,TOPICS[3]:0,TOPICS[4]:0}
    check(counts==expected,counts)
    cursors={(t,i):lo[t][i] for t in STREAMS for i in range(3)}
    hashes={ti:hashlib.sha256() for ti in cursors}
    c.assign([TopicPartition(t,i,k) for (t,i),k in cursors.items()])
    groups={t:{} for t in STREAMS}
    samples={}
    n=0
    deadline=time.monotonic()+900
    while n<sum(counts.values()):
        msgs=c.consume(num_messages=6000,timeout=1)
        check(time.monotonic()<deadline,'consumer timeout')
        for m in msgs:
            if m.error():raise RuntimeError(m.error())
            t=m.topic()
            ti=(t,m.partition())
            if m.offset()>=hi[t][m.partition()]:continue
            check(m.offset()==cursors[ti],(ti,m.offset(),cursors[ti]))
            cursors[ti]+=1
            raw=m.value()
            key=m.key()
            hashes[ti].update(key+b'\0'+raw+b'\n')
            d=json.loads(raw)
            g=key.decode()
            check(d['grid_id']==g and g in ref and d['source_mode']=='ods_replay',g)
            check(m.timestamp()[0]==TIMESTAMP_LOG_APPEND_TIME,'broker timestamp mode')
            ts=d.pop('event_ts')
            check(type(ts)==int and 0<=ts-BASE<900000 and (ts-BASE)%10000==0,ts)
            tick=(ts-BASE)//10000
            if t not in samples:samples[t]=dict(key=g,partition=ti[1],value={'event_ts':ts,**d})
            if t==P:
                typ=d['pile_type']
                check(typ in PILE_TYPES and d['pile_total']==d['pile_occupied']+d['pile_free'],(g,typ))
                k=(g,typ)
                values=(d['pile_total'],d['pile_occupied'],d['pile_free'],d['pile_power'],d['swap_orders'])
            elif t==W:
                k=g
                values=(d['charge_load'],d['station_load'],d['pv_gen'])
            else:
                k=g
                check(d['vehicle_type']=='全部车型',g)
                values=(d['num_vehicle'],d['num_vehicle_c'],d['avg_soc'])
            a=groups[t].get(k)
            if a is None:
                a=[0,ti[1],values]
                groups[t][k]=a
            check(a==[tick,ti[1],values],(g,ts,a))
            a[0]+=1
            n+=1
            if n%1000000==0:print('checked',n,flush=True)
    for t in STREAMS:
        check(all(r[0]==90 for r in groups[t].values()),t)
    good=[]
    rows=[]
    for g,r in ref.items():
        ml,mp,mv,dirty=r[:4]
        v=groups[V].get(g)
        w=groups[W].get(g)
        pile=[groups[P].get((g,typ)) for typ in PILE_TYPES]
        check(bool(v)==(not mv) and bool(w)==(not mp) and all(bool(p)==(not ml) for p in pile),g)
        veh=(None,)*3
        power=(None,)*3
        if v:
            a,b,soc=v[2]
            veh=(a*90,b*90,soc if a else None)
        if w:power=w[2]
        compare(g,power+veh,r[12:])
        if not ml:
            fields=[math.fsum(p[2][j] for p in pile) for j in range(4)]
            compare(g,fields,r[4:8])
            compare(g,(power[0],*veh),r[8:12])
        if not (ml or mp or mv):
            good.append(g)
            rows.append([g,69,power[0],r[8],veh[0],r[9],veh[1],r[10],veh[2],r[11],dirty])
    random.Random(20260907).shuffle(rows)
    with (HERE/'grid_checks.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f)
        writer.writerow('grid_id slot kafka_kw hive_kw kafka_veh hive_veh kafka_chg hive_chg kafka_soc hive_soc dirty'.split())
        writer.writerows(rows[:30])
    report=dict(checked=n,counts=counts,offsets=spans,checked_grids=len(ref),all_sides=len(good),
                event_ts_start=BASE,event_ts_last=BASE+890000,source_mode='ods_replay',
                missing_power=sum(r[1] for r in ref.values()),missing_pile=sum(r[0] for r in ref.values()),
                missing_vehicle=sum(r[2] for r in ref.values()),power_kw=math.fsum(a[2][0] for a in groups[W].values()),
                aligned_kw=math.fsum(r[8] for r in ref.values() if r[8] is not None),examples=samples,
                digests={t+'_'+str(i):h.hexdigest() for (t,i),h in hashes.items()})
    print('MATCH',n,len(good),report['power_kw'],report['aligned_kw'],flush=True)
    (HERE/'verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
if __name__=='__main__':
    c=Consumer({'bootstrap.servers':BOOT,'group.id':'cpw-verification-'+uuid.uuid4().hex,
               'enable.auto.commit':False,'auto.offset.reset':'error','queued.max.messages.kbytes':65536,
               'fetch.message.max.bytes':4194304,'max.poll.interval.ms':900000})
    try:
        ref=json.loads((HERE/'reference.local.json').read_text())
        spans=json.loads((HERE/'offsets.json').read_text()) if '--check-only' in sys.argv else replay(c)
        test(c,spans,ref)
    finally:c.close()
