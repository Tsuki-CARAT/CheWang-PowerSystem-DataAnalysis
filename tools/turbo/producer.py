"""Each Kafka value contains one source at exactly one event time. No window outputs cached."""
import os
import hashlib
import json
import ssl
import struct
import time
from pathlib import Path

import pymysql
from confluent_kafka import Producer
from build import RUN, ROOT
from cluster import PASSWORD, TOPICS

BASE=1788771600000
SIZE=900000


def connect():
    cfg=Path(os.getenv("CPW_INTEGRATION_CONFIG",str(ROOT)))
    ca=cfg/"implementation/history-api/.runtime/mysql-ca.pem"
    if not ca.is_file():
        ca=ROOT.parent/"agent30/implementation/history-api/.runtime/mysql-ca.pem"
    tls=ssl.create_default_context(cafile=str(ca))
    tls.check_hostname=False
    return pymysql.connect(host="127.0.0.1",port=13306,user="cpw_speed90_user",
        password=PASSWORD.read_text(encoding="ascii").strip(),database="cpw_speed90",
        ssl=tls,autocommit=True,connect_timeout=5,read_timeout=8,write_timeout=5)


def frames(cur):
    meta=json.loads((RUN/"ticks.json").read_text(encoding="utf8"))
    cur.execute("SELECT grid_id FROM cpw_app.ads_grid_heatmap WHERE dt='20260907' AND pile_cnt>0")
    if sorted(r[0] for r in cur.fetchall())!=meta["ids"]:
        raise RuntimeError("ODS/ADS grid key mismatch")
    result={}
    for slot,headers in meta["slots"].items():
        payloads=[]
        for i,h in enumerate(headers):
            b=(RUN/f"tick-{slot}-{i}.bin").read_bytes()
            if hashlib.sha256(b).hexdigest()!=h["sha256"]:
                raise ValueError("input changed")
            payloads.append(b)
        result[int(slot)]=(payloads,90*sum(h["records"] for h in headers))
    return result


def committed(cur, logical, expected, previous):
    """Only advance on the exact Flink transaction, even after an ambiguous Kafka ACK."""
    cur.execute("""SELECT s.sequence_no,i.received_records,i.phase,
                   DATE_FORMAT(i.completed_at,'%%Y-%%m-%%dT%%H:%%i:%%s.%%f')
                   FROM demo_state s JOIN demo_ingest i ON s.id=i.id
                   WHERE s.id=1 AND s.logical_window=%s AND i.logical_window=%s""",(logical,logical))
    row=cur.fetchone()
    if row and (row[:3]!=(previous+1,expected,"complete") or not row[3]):
        raise RuntimeError("incomplete commit")
    return row


def wait_commit(cur,logical,expected,seq,uncertain):
    # Start the budget after flush. A host suspension while sending must not
    # consume the entire receipt deadline before Flink can finish the window.
    timeout=8 if uncertain else 45
    checked=time.monotonic()
    deadline=checked+timeout
    resumed=False
    while True:
        row=committed(cur,logical,expected,seq)
        if row:
            return row
        now=time.monotonic()
        if not resumed and now-checked>timeout:
            deadline=now+timeout
            resumed=True
        if now>=deadline:
            raise TimeoutError("Flink commit timed out; stopped before next tick")
        checked=now
        time.sleep(.1 if uncertain else .035)


def run(limit=0,pace=6.0):
    with connect() as db,db.cursor() as cur:
        if not cur.execute("SELECT GET_LOCK('cpw_speed90_writer',0)") or cur.fetchone()[0]!=1:
            raise RuntimeError("已有加速生产者")
        data=frames(cur)
        cur.execute("SELECT logical_window FROM demo_ingest WHERE id=1")
        last=cur.fetchone()[0] or BASE-SIZE
        cur.execute("SELECT sequence_no FROM demo_state WHERE id=1")
        seq=cur.fetchone()[0]
        start=BASE+max(0,(last-BASE)//(5*SIZE)+1)*5*SIZE
        producer=Producer({"bootstrap.servers":"127.0.0.1:19092","acks":"all","enable.idempotence":True,
                           "linger.ms":2,"delivery.timeout.ms":20000,"queue.buffering.max.kbytes":65536})
        errors=[]
        def ack(err,msg):
            if err:errors.append(str(err))
        for num in range(limit or 10**9):
            slot=69+num%5
            blocks,expected=data[slot]
            logical=start+num*SIZE
            began=time.monotonic()
            cur.execute("""UPDATE demo_ingest SET logical_window=%s,source_slot=%s,expected_records=%s,
                          received_records=0,started_at=CURRENT_TIMESTAMP(3),last_consumed_at=NULL,
                          completed_at=NULL,phase='sending',sample_interval=10,target_seconds=0 WHERE id=1""",
                        (logical,slot,expected))
            for tick in range(90):
                ts=struct.pack(">q",logical+tick*10000)
                for tid,block in enumerate(blocks):
                    producer.produce(TOPICS[tid],value=ts+block,partition=0,on_delivery=ack)
                producer.poll(0)
                # Spread all 90 distinct event timestamps across a short wall-clock replay.
                time.sleep(max(0,began+pace*(tick+1)/90-time.monotonic()))
            for topic in TOPICS[:3]:
                producer.produce(topic,value=struct.pack(">q",logical+SIZE+31000),partition=0,on_delivery=ack)
            pending=producer.flush(25)
            uncertain=bool(pending or errors)
            if uncertain:
                # After a long pause the ACK may expire although Flink has committed.
                # Never resend the batch. A missing or partial commit still stops the job.
                print("Kafka delivery uncertain, checking exact Flink commit",flush=True)
            row=wait_commit(cur,logical,expected,seq,uncertain)
            seq+=1
            errors.clear()
            result=dict(slot=slot,seq=seq,logical=logical,ticks=90,data_batches=270,watermarks=3,
                        expected=expected,received=row[1],commit=row[3],ack_uncertain=uncertain,elapsed=round(time.monotonic()-began,3))
            print(json.dumps(result),flush=True)
            with (RUN/"commits.jsonl").open("a",encoding="utf8") as f:
                f.write(json.dumps(result)+"\n")
            if (RUN/"stop.request").is_file():
                return


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--limit",type=int,default=0)
    run(parser.parse_args().limit)
