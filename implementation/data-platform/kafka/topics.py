"""Provision explicit one-node Kafka topics. Never delete/truncate a topic."""
from confluent_kafka.admin import AdminClient, NewTopic, ConfigResource, ResourceType
from pathlib import Path
import json,os
BOOT=os.getenv('CPW_KAFKA','127.0.0.1:19092')
STREAMS=['cpw-vehicle','cpw-power','cpw-pile']
TOPICS=STREAMS+['cpw-window-agg','cpw-alert']
if __name__=='__main__':
    a=AdminClient({'bootstrap.servers':BOOT})
    initial=a.list_topics(timeout=20).topics
    add=[NewTopic(t,3,1,config={'message.timestamp.type':'LogAppendTime'}) for t in TOPICS if t not in initial]
    if add:
        for f in a.create_topics(add,request_timeout=20).values(): f.result()
    cfg=a.describe_configs([ConfigResource(ResourceType.TOPIC,t) for t in TOPICS])
    meta=a.list_topics(timeout=20)
    report={}
    for res,f in cfg.items():
        p=meta.topics[res.name].partitions
        m=f.result(timeout=15)
        if len(p)!=3 or any(len(v.isrs)!=1 or v.leader!=1 for v in p.values()):raise RuntimeError(str(p))
        report[res.name]={'partitions':sorted(p),'replication_factor':1,**{k:m[k].value for k in ('message.timestamp.type','retention.ms','retention.bytes')}}
        print(res.name,report[res.name])
    Path(__file__).with_name('topics.json').write_text(json.dumps(report,indent=2),encoding='utf8')