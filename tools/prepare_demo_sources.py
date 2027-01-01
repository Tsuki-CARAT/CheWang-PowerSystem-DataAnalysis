"""Build an isolated variant of the reviewed P3 aggregator and ODS generator.

Formal source files are read only. Generated sources live in work/demo-build.
Every replacement is checked to catch upstream changes before compilation.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "work/demo-build"


def replace(text, old, new):
    if text.count(old) != 1:
        raise RuntimeError("Upstream source changed, refusing unchecked demo build: " + old[:65])
    return text.replace(old, new)


def prepare():
    OUT.mkdir(parents=True, exist_ok=True)
    source = (ROOT / "implementation/data-platform/flink/CpwJob.java").read_text(encoding="utf-8")
    source = source.replace("CpwJob", "CpwDemoJob")
    source = source.replace('MODE="ods_replay"', 'MODE="continuous_demo"')
    source = source.replace('source_mode=\'ods_replay\'', 'source_mode=\'continuous_demo\'')
    source = source.replace('"cpw_app_user"', '"cpw_demo_user"')
    source = source.replace('/run/secrets/cpw_app_password', '/tmp/cpw-demo-password')
    source = source.replace('mysql:3306/cpw_app?', 'mysql:3306/cpw_demo?')
    source = source.replace('FROM ads_grid_heatmap', 'FROM cpw_app.ads_grid_heatmap')
    for topic in ('power', 'vehicle', 'pile', 'alert', 'window-agg'):
        source = source.replace('"cpw-' + topic + '"', '"cpw-demo-' + topic + '"')
    source = source.replace('"cpw-p3-v1"', '"cpw-demo-v1"')
    source = replace(source, '.setGroupId("cpw-demo-v1")', '.setGroupId(args[0])')
    source = replace(source, 'var init=args.length>0&&args[0].equals("earliest")?OffsetsInitializer.earliest():OffsetsInitializer.committedOffsets(OffsetResetStrategy.EARLIEST);', 'var init=OffsetsInitializer.latest();')
    source = source.replace('"file:///checkpoints/cpw"', '"file:///checkpoints/cpw-demo"')
    source = source.replace('env.execute("CPW-P3-15min")', 'env.execute("CPW-DEMO-15min")')
    source = replace(source, 'long touch;', '''long touch, pendingRecords;
    void flushIngest(long ts)throws Exception{
      if(pendingRecords==0)return;
      try(PreparedStatement p=db.prepareStatement("UPDATE demo_ingest SET received_records=received_records+?,last_consumed_at=CURRENT_TIMESTAMP(3),phase='consuming' WHERE id=1 AND logical_window=?")){
        p.setLong(1,pendingRecords);p.setLong(2,ts/SIZE*SIZE);
        if(p.executeUpdate()!=1)throw new IllegalStateException("Ingest window mismatch");
        pendingRecords=0;
      }
    }''')
    source = replace(source, 'if(g.append(n,ts)){grids.put(id,g);progress(ts,false);}',
        'if(g.append(n,ts)){grids.put(id,g);pendingRecords++;progress(ts,false);}')
    source = replace(source, 'try(PreparedStatement p=db.prepareStatement(q)){if(!late)p.setLong(1,ts);p.executeUpdate();}',
        'try(PreparedStatement p=db.prepareStatement(q)){if(!late)p.setLong(1,ts);p.executeUpdate();}\n      if(!late)flushIngest(ts);')
    source = replace(source, 'db.setAutoCommit(false);', 'flushIngest(ctx.getCurrentKey());\n      db.setAutoCommit(false);')
    source = replace(source, 'db.commit();', '''try(PreparedStatement p=db.prepareStatement("UPDATE demo_ingest SET phase='complete',completed_at=CURRENT_TIMESTAMP(3) WHERE id=1 AND logical_window=? AND received_records=expected_records")){
          p.setLong(1,ctx.getCurrentKey());
          if(p.executeUpdate()!=1)throw new IllegalStateException("Incomplete ingest counters");
        }
        db.commit();''')
    # A monotonic logical event time drives Flink. Business time cycles through
    # the five original source slots. Only this demo DB retains one latest window.
    source = replace(source, 'static final long SIZE=900000;', '''static final long SIZE=900000;
  static final long SOURCE_BASE=ZonedDateTime.of(2026,9,7,17,0,0,0,ZoneId.of("Asia/Shanghai")).toInstant().toEpochMilli();
  static long sourceTime(long logical){return SOURCE_BASE+Math.floorMod(logical-SOURCE_BASE,5*SIZE);}''')
    source = replace(source, 'String start=fmt(ctx.getCurrentKey()),end=fmt(timer+1);',
                     'String start=fmt(sourceTime(ctx.getCurrentKey())),end=fmt(sourceTime(ctx.getCurrentKey())+SIZE);')
    source = replace(source, 'st.executeUpdate("UPDATE rt_alert SET active=0 WHERE window_start=\'"+start+"\'");', '''st.executeUpdate("DELETE FROM rt_alert");
        st.executeUpdate("DELETE FROM rt_grid_15min");
        st.executeUpdate("DELETE FROM rt_window");
        try(PreparedStatement meta=db.prepareStatement("UPDATE demo_state SET sequence_no=sequence_no+1,logical_window=?,source_window=?,cycle=FLOOR((?-"+SOURCE_BASE+")/4500000) WHERE id=1")){
          meta.setLong(1,ctx.getCurrentKey());meta.setString(2,start);meta.setLong(3,ctx.getCurrentKey());meta.executeUpdate();
        }''')
    assert 'mysql:3306/cpw_app?' not in source and '"cpw-power"' not in source
    (OUT / "CpwDemoJob.java").write_text(source, encoding="utf-8")

    source = (ROOT / "realtime/gen_10s_stream.py").read_text(encoding="utf-8")
    source = replace(source, 'from pathlib import Path', '''from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from demo_pacing import DemoPacer''')
    source = replace(source, 'a = ap.parse_args()', '''ap.add_argument("--logical-shift", type=int, required=True)
    ap.add_argument("--demo-cycles", type=int, default=0, help="0 means continuous")
    ap.add_argument("--window-seconds", type=float, default=0)
    a = ap.parse_args()
    if (a.dt != "20260907" or a.slots != "69-73" or a.only != "all" or a.all_grids
            or not a.pile_include_zero or a.logical_shift < 0 or a.logical_shift % 4500000
            or a.demo_cycles < 0 or any(not t.startswith("cpw-demo-") for t in
            (a.topic_power, a.topic_vehicle, a.topic_pile))):
        ap.error("Demo accepts only isolated topics, all 5000 grids and source slots 69-73")
    if not math.isfinite(a.window_seconds) or a.window_seconds < 0 or (a.window_seconds and a.interval != 900):
        ap.error("Invalid fast pacing options")
    pacer = DemoPacer(a.window_seconds, a.interval)''')
    source = source.replace('"source_mode":"ods_replay"', '"source_mode":"continuous_demo"')
    begin = source.index('        batch_start=time.monotonic()')
    end = source.index('        print("dt=%s done', begin)
    block = source[begin:end]
    block = replace(block, '            for k in range(n_t):', '''            logical = int(start.timestamp()*1000) + a.logical_shift + cycle*4500000
            pacer.begin(logical, slot, (len(pl)+len(vl)+len(il))*n_t)
            batch_start=time.monotonic()
            start_sent=sent
            for k in range(n_t):''')
    block = replace(block, 'ts = int((start + timedelta(seconds=k * a.interval)).timestamp() * 1000)',
                    'source_ts = int((start + timedelta(seconds=k * a.interval)).timestamp() * 1000)\n                ts = source_ts + a.logical_shift + cycle * 4500000')
    block = replace(block, '''pre = '{"event_ts":%d,"source_mode":"continuous_demo",' % ts''',
                    '''pre = '{"event_ts":%d,"source_mode":"continuous_demo","source_event_ts":%d,"source_slot":%d,"demo_cycle":%d,' % (ts, source_ts, slot, cycle)''')
    # Across every input partition, advance the real event-time watermark only
    # after all source records were acknowledged. Control messages never touch freshness.
    block = replace(block, '                flush()\n', '''                flush()
                watermark = int((start + timedelta(minutes=15)).timestamp()*1000) + a.logical_shift + cycle*4500000 + 31000
                for topic in (a.topic_power, a.topic_vehicle, a.topic_pile):
                    send(topic, "__demo_watermark__", json.dumps({"event_ts":watermark,"control":"watermark"}).encode())
                    sent += 1
                flush()
                print("DEMO-SENT cycle=%d slot=%d logical=%d" % (cycle, slot, watermark), flush=True)
                pacer.finish(logical)
''')
    loop = '        cycle = 0\n        while not a.demo_cycles or cycle < a.demo_cycles:\n'
    loop += ''.join('    ' + line if line.strip() else line for line in block.splitlines(keepends=True))
    loop += '            cycle += 1\n'
    source = source[:begin] + loop + source[end:]
    compile(source, "demo_generator.py", "exec")
    (OUT / "demo_generator.py").write_text(source, encoding="utf-8")
    print("Prepared isolated Java aggregator and ODS generator", flush=True)


if __name__ == "__main__":
    prepare()
