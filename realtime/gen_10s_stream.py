#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""10 秒实时流生成器：读取 01-数据 的 15 分钟明细，实时按节拍展开并写入 Kafka。

三条流（默认 vehicle、power；pile 需显式指定 --only，或 --only all）：
  cpw-vehicle 车侧：6 种车型合并为“全部车型”，num_vehicle / num_vehicle_c = 15 分钟合计 ÷ 节拍数，avg_soc 按车辆数加权
  cpw-power   网侧：charge_load / station_load / pv_gen 在该时段各节拍保持不变（等于 15 分钟值）
  cpw-pile    桩侧：12 种桩型展开为长表消息（pile_type / pile_total / pile_occupied / pile_free / pile_power / swap_orders）

用法：
  python gen_10s_stream.py --dry-run --slots 69 --only vehicle,power,pile        # 离线自检（不连 Kafka）
  python gen_10s_stream.py --slots 69 --only vehicle,power --rate 20000           # 写 Kafka：slot 69 车/网两流
  python gen_10s_stream.py --slots 69 --only vehicle,power,pile --rate 20000      # 含桩侧
  python gen_10s_stream.py --dt all --slots all --only power --rate 50000         # 7 天全网侧
  python gen_10s_stream.py --interval 5 --slots 69,70 --only all                  # 改 5 秒节拍
  python gen_10s_stream.py --slots 69 --only vehicle,power --realtime             # 按真实节拍（每 10 秒一批）
依赖：写 Kafka 需 confluent-kafka 或 kafka-python；--dry-run 不需要。
"""
import argparse, csv, json, os, sys, time, math
from pathlib import Path
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))
PILE_TYPES = ["v2g_30", "v2g_60", "v2g_120", "v2g_inf", "ac", "dc_30", "dc_60", "dc_120",
              "dc_250", "dc_480", "dc_1k", "dc_inf"]
HERE = os.path.dirname(os.path.abspath(__file__))


def parse_slots(s):
    s = s.strip()
    if s.lower() == "all":
        return list(range(1, 97))
    out = []
    for p in s.split(","):
        if "-" in p:
            a, b = p.split("-"); out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(p))
    if not out or min(out)<1 or max(out)>96: raise ValueError("slot 必须在 1 到 96 之间")
    return sorted(set(out))


def fmt(x, nd=12):
    if x is None or x=="": return "null"
    v = round(float(x), nd)
    return str(int(v)) if v == int(v) else str(v)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.path.normpath(os.path.join(HERE, "..", "01-数据")))
    ap.add_argument("--dt", default="20260907", help="yyyymmdd，或 all，或逗号分隔多个日期")
    ap.add_argument("--slots", default="69", help="69 / 69,70 / 69-72 / all")
    ap.add_argument("--interval", type=int, default=10, help="节拍秒数（默认 10；须整除 900，如 5/10/15/30/60）")
    ap.add_argument("--only", default="vehicle,power", help="vehicle,power,pile 任意组合，或 all")
    ap.add_argument("--all-grids", action="store_true", help="不过滤有桩网格（默认仅 5,000 个有桩网格）")
    ap.add_argument("--rate", type=float, default=10000.0, help="发送速率（条/秒，0 不限速）")
    ap.add_argument("--realtime", action="store_true", help="按真实节拍发送（每 interval 秒一批），忽略 --rate")
    ap.add_argument("--bootstrap", default=os.getenv("CPW_KAFKA","127.0.0.1:19092"))
    ap.add_argument("--topic-vehicle", default="cpw-vehicle")
    ap.add_argument("--topic-power", default="cpw-power")
    ap.add_argument("--topic-pile", default="cpw-pile")
    ap.add_argument("--pile-include-zero", action="store_true", help="桩侧全零桩型也发送（默认跳过）")
    ap.add_argument("--dry-run", action="store_true", help="不写 Kafka，只打印样例与计数")
    ap.add_argument("--max-ticks", type=int, default=1, help="dry-run 时每个时段最多展开的节拍数")
    a = ap.parse_args()

    if a.max_ticks<1 or not math.isfinite(a.rate) or a.rate<0: ap.error("速率或节拍数量无效")
    if a.interval<=0 or 900 % a.interval:
        raise SystemExit("--interval 必须整除 900（可选 5/10/15/30/60/90/180/300/450/900）")
    ticks = 900 // a.interval
    only = set(x.strip() for x in a.only.split(","))
    if "all" in only:
        only = {"vehicle", "power", "pile"}
    bad = only - {"vehicle", "power", "pile"}
    if bad:
        raise SystemExit("--only 不支持：%s" % ",".join(sorted(bad)))
    if not only:
        raise SystemExit("--only 为空")
    dts = [f"2026090{d}" for d in range(1, 8)] if a.dt.lower() == "all" else [x.strip() for x in a.dt.split(",")]
    if len(dts)!=len(set(dts)) or any(d not in [f"2026090{i}" for i in range(1,8)] for d in dts):
        ap.error("日期应为 20260901 至 20260907 且不可重复")
    dts.sort()
    slots = parse_slots(a.slots)
    slot_set = set(slots)

    pile_grids = None
    if not a.all_grids:
        prof = os.path.join(a.data, "dim", "grid_pile_profile.csv")
        pile_grids = set()
        with open(prof, encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                pile_grids.add(r["grid_id"])
    with open(Path(a.data)/'dim/sh_grid_500m.csv',encoding='utf-8-sig') as f:
        valid={r['grid_id'] for r in csv.DictReader(f)}
    allowed=valid if a.all_grids else valid & pile_grids
    print("data=%s dt=%s slots=%s interval=%ds ticks/slot=%d only=%s grids=%s" % (
        a.data, a.dt, (str(len(slots)) + " slots" if len(slots) > 3 else a.slots), a.interval, ticks,
        ",".join(sorted(only)), ("all" if a.all_grids else "%d pile grids" % len(pile_grids))), flush=True)

    prod = None
    kind = None
    if not a.dry_run:
        try:
            from confluent_kafka import Producer
            kind = "confluent"
        except Exception:
            try:
                from kafka import KafkaProducer
                kind = "kafka-python"
            except Exception:
                raise SystemExit("写 Kafka 需安装 confluent-kafka 或 kafka-python；离线自检请加 --dry-run")
        errors=[]
        delivered=0
        def ack(error,record):
            nonlocal delivered
            if error: errors.append(str(error))
            else: delivered+=1
        def check():
            if errors: raise RuntimeError(errors[0])
        if kind == "confluent":
            prod=Producer({"bootstrap.servers":a.bootstrap,"linger.ms":12,"compression.type":"lz4",
                           "enable.idempotence":True,"acks":"all","delivery.timeout.ms":90000,
                           "partitioner":"murmur2_random","queue.buffering.max.kbytes":65536})
            def send(topic,key,val):
                check()
                while True:
                    try:
                        prod.produce(topic,key=key.encode(),value=val,on_delivery=ack)
                        break
                    except BufferError:
                        prod.poll(0.1)
                        check()
                prod.poll(0)
            def flush():
                pending=prod.flush(100)
                check()
                if pending or delivered!=sent: raise RuntimeError((pending,delivered,sent))
        else:
            prod=KafkaProducer(bootstrap_servers=a.bootstrap,acks="all",compression_type="gzip",linger_ms=20,
                               max_in_flight_requests_per_connection=1)
            def send(topic,key,val):
                check()
                prod.send(topic,key=key.encode(),value=val).add_callback(lambda r:ack(None,r)).add_errback(lambda e:ack(e,None))
            def flush():
                prod.flush(timeout=100)
                check()
                if delivered!=sent: raise RuntimeError((delivered,sent))

    sample = {"vehicle": [], "power": [], "pile": []}
    total = {"vehicle": 0, "power": 0, "pile": 0}
    sent = 0
    tick_g = 0
    t0 = time.time()

    for dt in dts:
        day = datetime.strptime(dt, "%Y%m%d").replace(tzinfo=TZ)
        # ---------- load one day ----------
        power = {}   # grid -> suffix (without event_ts)
        vehicle = {} # grid -> suffix
        pile = {}    # grid -> list of suffixes
        if "power" in only:
            p = os.path.join(a.data, "ods", "power", "dt=" + dt, "power_15min.csv")
            with open(p, encoding="utf-8-sig") as f:
                for r in csv.DictReader(f):
                    if int(r["slot"]) not in slot_set: continue
                    g = r["grid_id"]
                    if g not in allowed: continue
                    power.setdefault(int(r["slot"]), []).append((g, '"grid_id":"%s","charge_load":%s,"station_load":%s,"pv_gen":%s}' % (
                        g, fmt(r["charge_load"]), fmt(r["station_load"]), fmt(r["pv_gen"]))))
        if "vehicle" in only:
            p = os.path.join(a.data, "ods", "vehicle", "dt=" + dt, "vehicle_15min.csv")
            if not os.path.isfile(p):
                p=os.path.join(os.path.dirname(p),"dt="+dt,"vehicle_15min.csv")
            values=("num_vehicle","num_vehicle_d","num_vehicle_p","num_vehicle_c","avg_soc")
            selected={}
            times={f"{dt[:4]}-{dt[4:6]}-{dt[6:]} {(i-1)//4:02d}:{(i-1)%4*15:02d}":i for i in slots}
            duplicates=0
            with open(p,encoding="utf-8-sig",newline="") as f:
                reader=csv.reader(f)
                head=next(reader)
                ti,gi,vi=map(head.index,("start_time_15min","grid_id","vehicle_type"))
                fields=list(map(head.index,values))
                for row in reader:
                    slot=times.get(row[ti])
                    if slot is None or row[gi] not in allowed:continue
                    key=(slot,row[gi],row[vi])
                    vals=tuple(float(row[i]) if row[i] else None for i in fields)
                    if key in selected:
                        duplicates+=1
                        order=lambda seq:tuple(-math.inf if v is None else v for v in seq)
                        if order(selected[key])<=order(vals):continue
                    selected[key]=vals
            agg={}
            for (slot,g,typ),(nv,_,_,nc,soc) in selected.items():
                x=agg.setdefault((slot,g),[0.,0.,0.,0.])
                x[0]+=nv
                x[1]+=nc
                if soc is not None:
                    x[2]+=nv*soc
                    x[3]+=nv
            print("vehicle duplicate keys skipped in selected scope:",duplicates,flush=True)
            del selected
            for (slot,g),(nv,nc,socw,den) in agg.items():
                soc=fmt(socw/den) if den else "null"
                vehicle.setdefault(slot, []).append((g, '"grid_id":"%s","vehicle_type":"全部车型","num_vehicle":%s,"num_vehicle_c":%s,"avg_soc":%s}' % (
                    g, fmt(nv / ticks), fmt(nc / ticks), soc)))
            del agg
        if "pile" in only:
            p = os.path.join(a.data, "ods", "pile", "dt=" + dt, "charge_15min.csv")
            with open(p, encoding="utf-8-sig") as f:
                for r in csv.DictReader(f):
                    slot = int(r["slot"])
                    if slot not in slot_set: continue
                    g = r["grid_id"]
                    if g not in allowed: continue
                    sw = fmt(r.get("swap_orders", 0), 3)
                    arr = []
                    for pt in PILE_TYPES:
                        t = int(float(r.get(pt + "_t") or 0)); o = float(r.get(pt + "_o") or 0)
                        fr = float(r.get(pt + "_f") or 0); pw = float(r.get(pt + "_p") or 0)
                        if not a.pile_include_zero and t == 0 and o == 0 and fr == 0 and pw == 0:
                            continue
                        arr.append((g, '"grid_id":"%s","pile_type":"%s","pile_total":%d,"pile_occupied":%s,"pile_free":%s,"pile_power":%s,"swap_orders":%s}' % (
                            g, pt, t, fmt(o), fmt(fr), fmt(pw), sw)))
                    if arr: pile.setdefault(slot, []).extend(arr)

        batch_start=time.monotonic()
        tick_g=0
        start_sent=sent
        for slot in slots:
            start = day + timedelta(minutes=15 * (slot - 1))
            pl = power.get(slot, []) if "power" in only else []
            vl = vehicle.get(slot, []) if "vehicle" in only else []
            il = pile.get(slot, []) if "pile" in only else []
            n_t = ticks if not a.dry_run else min(ticks, a.max_ticks)
            for sname, lst in (("vehicle", vl), ("power", pl), ("pile", il)):
                total[sname] += len(lst) * ticks
            print("slot %d %s: grids vehicle=%d power=%d ; msgs/tick vehicle=%d power=%d pile=%d ; msgs/slot vehicle=%d power=%d pile=%d" % (
                slot, start.strftime("%F %T"), len(vl), len(pl), len(vl), len(pl), len(il),
                len(vl) * ticks, len(pl) * ticks, len(il) * ticks), flush=True)
            for k in range(n_t):
                ts = int((start + timedelta(seconds=k * a.interval)).timestamp() * 1000)
                pre = '{"event_ts":%d,"source_mode":"ods_replay",' % ts
                for sname, lst, topic in (("vehicle", vl, a.topic_vehicle), ("power", pl, a.topic_power), ("pile", il, a.topic_pile)):
                    for g, suf in lst:
                        line = pre + suf
                        if a.dry_run:
                            if len(sample[sname]) < 3: sample[sname].append(line)
                        else:
                            send(topic, g, line.encode("utf-8"))
                            sent += 1
                            if not a.realtime and a.rate > 0 and (sent-start_sent)%max(1,min(256,int(a.rate/20)))==0:
                                wait = batch_start + (sent-start_sent) / a.rate - time.monotonic()
                                if wait > 0: time.sleep(wait)
                if a.realtime and not a.dry_run:
                    tick_g += 1
                    wait = batch_start + tick_g * a.interval - time.monotonic()
                    if wait > 0: time.sleep(wait)
            if not a.dry_run:
                flush()
        print("dt=%s done, sent=%d (%.0f msg/s) elapsed=%.1fs" % (dt, sent, sent / max(1e-6, time.time() - t0), time.time() - t0), flush=True)

    if a.dry_run:
        for s in ("vehicle", "power", "pile"):
            print("== %s total(selected scope)=%d msgs ==" % (s, total[s]))
            for x in sample[s]: print("   ", x)
    else:
        flush()
        print("DONE sent=%d delivered=%d elapsed=%.1fs" % (sent,delivered,time.time()-t0))


if __name__ == "__main__":
    main()
