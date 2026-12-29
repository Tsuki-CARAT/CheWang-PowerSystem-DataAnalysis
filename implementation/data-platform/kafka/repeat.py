"""Recompute the stream without writing it again. Compare with partition-ordered Kafka receipts."""
import hashlib,json,sys,runpy,uuid
from unittest.mock import patch
from pathlib import Path
import confluent_kafka as ck
from verify import BOOT,ARGS,GEN,HERE,STREAMS,BASE,check
def compare():
    report=json.loads((HERE/'verification.json').read_text(encoding='utf8'))
    partitions={}
    c=ck.Consumer({'bootstrap.servers':BOOT,'group.id':'cpw-order-'+uuid.uuid4().hex,'enable.auto.commit':False,'auto.offset.reset':'error'})
    try:
        for topic in STREAMS:
            for index,offset in enumerate(report['offsets']['start'][topic]):
                c.assign([ck.TopicPartition(topic,index,offset)])
                done=False
                for i in range(100):
                    messages=c.consume(1000,timeout=2)
                    check(messages,'timeout')
                    for msg in messages:
                        if msg.error():raise RuntimeError(msg.error())
                        if json.loads(msg.value())['event_ts']!=BASE:
                            done=True
                            break
                        key=(topic,msg.key())
                        check(partitions.setdefault(key,index)==index,key)
                    if done:break
                check(done,'first tick never finished')
    finally:c.close()
    digests={k:hashlib.sha256() for k in report['digests']}
    class CompareOnly:
        def __init__(self,config):pass
        def produce(self,topic,key,value,on_delivery):
            digests[topic+'_'+str(partitions[topic,key])].update(key+b'\0'+value+b'\n')
            on_delivery(None,None)
        def poll(self,timeout):pass
        def flush(self,timeout):return 0
    with patch.object(ck,'Producer',CompareOnly),patch.object(sys,'argv',[str(GEN),*ARGS]):
        runpy.run_path(str(GEN),run_name='__main__')
    actual={k:h.hexdigest() for k,h in digests.items()}
    check(actual==report['digests'],'message order or payload changed')
    (HERE/'repeat.json').write_text(json.dumps(dict(replayed_to_kafka=False,matches=True,ordered_partition_hashes=actual),indent=2))
    print('REPEAT_OK',len(actual),'partition digests',len(partitions),'topic/key pairs')
if __name__=='__main__':compare()
