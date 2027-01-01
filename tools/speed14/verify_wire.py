"""Independently inspect three input partitions. Manual assignment, no group commits."""
import hashlib
import json
import re
import struct
import sys
import time
from lab import LAB, engine
from confluent_kafka import Consumer, TopicPartition


def inspect(name):
    if not re.fullmatch("[a-z0-9_-]+", name):
        raise ValueError("run name")
    topics=engine().cluster.TOPICS[:3]
    if topics != ["cpw-s5lab-v2-"+s for s in ("power","vehicle","pile")]:
        raise ValueError("unexpected input topics")
    with (LAB/"commits.jsonl").open(encoding="utf8") as f:
        commits=[json.loads(s) for s in f if s.rstrip().endswith("}")]
    # Five latest complete windows plus three control packets per window.
    subset=commits[-5:]
    if len({c["slot"] for c in subset})!=5:
        raise ValueError("missing slot")
    wanted={c["logical"]:c for c in subset}
    packets={key:[[] for _ in topics] for key in wanted}
    report=[]
    consumer=Consumer({"bootstrap.servers":"127.0.0.1:19092","group.id":"cpw-s5lab-v2-inspect",
                       "enable.auto.commit":False,"enable.auto.offset.store":False,
                       "enable.partition.eof":False})
    try:
        assignments=[]
        for topic in topics:
            lo,hi=consumer.get_watermark_offsets(TopicPartition(topic,0),timeout=5)
            assignments.append(TopicPartition(topic,0,max(lo,hi-91*9)))
        consumer.assign(assignments)
        deadline=time.monotonic()+18
        last=set()
        while time.monotonic()<deadline and len(last)<3:
            msg=consumer.poll(0.5)
            if msg is None:
                continue
            if msg.error():
                raise RuntimeError(str(msg.error()))
            raw=msg.value()
            source=topics.index(msg.topic())
            ts=struct.unpack(">q",raw[:8])[0]
            base=ts//900000*900000 if len(raw)!=8 else ts-931000
            if base not in packets:
                continue
            packets[base][source].append((msg.offset(),ts,raw))
            if base==max(wanted) and len(raw)==8:
                last.add(source)
    finally:
        consumer.close()
    for base,c in wanted.items():
        for index,events in enumerate(packets[base]):
            slot=c["slot"]
            frame=(LAB/f"tick-{slot}-{index}.bin").read_bytes()
            digest=hashlib.sha256(frame).digest()
            header=bytes([index])+digest
            if len(events)!=91:
                raise ValueError((base,index,len(events)))
            for tick,(offset,ts,value) in enumerate(events):
                expected=base+tick*10000 if tick<90 else base+931000
                body=(header+(frame if tick==0 else b"")) if tick<90 else b""
                if offset!=events[0][0]+tick or ts!=expected or value[8:]!=body:
                    raise ValueError((base,index,tick,"data mismatch"))
            report.append(dict(seq=c["seq"],slot=slot,topic=topics[index],
                               first_offset=events[0][0],last_offset=events[-1][0],
                               data=90,controls=1,digest=digest.hex(),bytes=sum(len(x[2])for x in events)))
    with (LAB/name/"wire.json").open("x",encoding="utf8") as f:
        json.dump(report,f,indent=2)
    print("Verified",len(report)*91,"messages",subset[0]["seq"],subset[-1]["seq"])


if __name__=="__main__":
    inspect(sys.argv[1])
