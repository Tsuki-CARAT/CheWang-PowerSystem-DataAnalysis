"""Emit explicit controls on all input partitions; leave real data untouched."""
import sys,json,time,datetime
from confluent_kafka import Producer,Consumer,TopicPartition
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'kafka'))
from topics import BOOT,STREAMS
def push(slot,delta=31000):
    start=int(datetime.datetime(2026,9,7,tzinfo=datetime.timezone(datetime.timedelta(hours=8))).timestamp()*1000)
    ts=start+slot*900000+delta
    p=Producer({'bootstrap.servers':BOOT,'enable.idempotence':True,'acks':'all'})
    errs=[]
    for t in STREAMS:
        for i in range(3):
            p.produce(t,key='__watermark__',partition=i,value=json.dumps(dict(event_ts=ts,control='watermark',source_mode='ods_replay')),on_delivery=lambda e,m:errs.append(str(e)) if e else None)
    if p.flush(30) or errs:raise RuntimeError(errs)
    print('controls delivered at',ts,'slot',slot,'delta',delta,flush=True)
if __name__=='__main__':push(*map(int,sys.argv[1:]))