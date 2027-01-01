"""Transform the isolated lab sources only. Fail closed if any patch site changes."""
from pathlib import Path


def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError("Unrecognized source: " + old[:65])
    return text.replace(old, new)


def producer(s):
    s = once(s, 'pace=1.80', 'pace=1.15')
    s = once(s, 'began+2.85', 'began+2.75')
    s = once(s, '            for tick in range(90):', '''            headers=[bytes([i])+hashlib.sha256(b).digest() for i,b in enumerate(blocks)]
            sent_bytes=0
            delivered=[0,0,0]
            def confirmed(err,msg):
                ack(err,msg)
                if not err: delivered[TOPICS.index(msg.topic())]+=1
            for tick in range(90):''')
    s = once(s, 'producer.produce(TOPICS[tid],value=ts+block,partition=0,on_delivery=ack)',
             '''payload=ts+headers[tid]+(block if tick==0 else b"")
                    sent_bytes+=len(payload)
                    producer.produce(TOPICS[tid],value=payload,partition=0,on_delivery=confirmed)''')
    s = once(s, ',partition=0,on_delivery=ack)', ',partition=0,on_delivery=confirmed)')
    s = once(s, 'uncertain=bool(pending or errors)', 'uncertain=bool(pending or errors or delivered!=[91]*3)')
    s = once(s, 'result=dict(sent_at=', '''result=dict(payload_bytes=sent_bytes+24,original_bytes=sum(len(b)+8 for b in blocks)*90+24,
                        delivered=delivered, sent_at=''')
    return s


def java(s):
    # New input topics avoid mixing incompatible wire formats. Original output schemas retained.
    for source in ("vehicle","power","pile"):
        s=once(s,'"cpw-s5lab-'+source+'"','"cpw-s5lab-v2-'+source+'"')
    s=once(s,"transient byte[] buffer;",'''transient MapState<Integer,byte[]> frames;
    transient MapState<Integer,byte[]> digests;
    transient MapState<Integer,Integer> counts;
    transient byte[] buffer;''')
    s=once(s,"      grids=getRuntimeContext()",'''      frames=getRuntimeContext().getMapState(new MapStateDescriptor<>("tick-payload",Integer.class,byte[].class));
      digests=getRuntimeContext().getMapState(new MapStateDescriptor<>("tick-digest",Integer.class,byte[].class));
      counts=getRuntimeContext().getMapState(new MapStateDescriptor<>("next-tick",Integer.class,Integer.class));
      grids=getRuntimeContext()''')
    start=s.index("      decoder.reset();decoder.setInput")
    end=s.index("      int previous=-1;",start)
    s=s[:start]+'''      if(block.length<41) throw new IllegalArgumentException("missing frame header");
      int source=block[8]&255;
      if(source>2)throw new IllegalArgumentException("bad source");
      int tick=(int)((ts-ctx.getCurrentKey())/10000);
      Integer next=counts.get(source);
      if(tick!=(next==null?0:next)||tick>=90)throw new IllegalStateException("missing, unordered or duplicate tick");
      byte[] digest=Arrays.copyOfRange(block,9,41);
      byte[] frame;
      if(tick==0){
        if(block.length==41)throw new IllegalArgumentException("first frame required");
        var sha=java.security.MessageDigest.getInstance("SHA-256");
        sha.update(block,41,block.length-41);
        if(!Arrays.equals(digest,sha.digest()))throw new IllegalArgumentException("bad frame digest");
        decoder.reset();decoder.setInput(block,41,block.length-41);
        int size=decoder.inflate(buffer);
        if(!decoder.finished()||decoder.getRemaining()!=0)throw new IllegalArgumentException("invalid compressed tick");
        frame=Arrays.copyOf(buffer,size);
        frames.put(source,frame);digests.put(source,digest);
      }else{
        if(block.length!=41||!Arrays.equals(digest,digests.get(source)))throw new IllegalArgumentException("invalid tick reference");
        frame=frames.get(source);
        if(frame==null)throw new IllegalStateException("missing window payload");
      }
      java.nio.ByteBuffer raw=java.nio.ByteBuffer.wrap(frame);
      int stream=raw.get()&255, n=raw.getInt();
      if(stream!=source || n<=0 || n>60000 || raw.remaining()!=n*(stream==2?43:26))
        throw new IllegalArgumentException("batch shape");
      counts.put(source,tick+1);
'''+s[end:]
    s=once(s,'String start=fmt(sourceTime(ctx.getCurrentKey()))','''
      for(int source=0;source<3;source++)
        if(!Integer.valueOf(90).equals(counts.get(source)))throw new IllegalStateException("not 90 input ticks");
      String start=fmt(sourceTime(ctx.getCurrentKey()))''')
    s=once(s,'grids.clear();registered.clear();','grids.clear();registered.clear();frames.clear();digests.clear();counts.clear();')
    # One atomic progress update per interval. Do not advance activity on a stale source.
    start=s.index('      if(!late && System.currentTimeMillis()')
    end=s.index('transient MapState<Integer,byte[]> frames;',start)
    s=s[:start]+'''      if(late){
        try(Statement q=db.createStatement()){q.executeUpdate("UPDATE rt_progress SET late_events=late_events+1 WHERE id=1");}
        return;
      }
      if(System.currentTimeMillis()-touch<400)return;
      String sql="UPDATE rt_progress r JOIN demo_ingest i ON i.id=r.id SET r.last_update=CURRENT_TIMESTAMP(3),r.event_ts=?,r.source_mode='continuous_demo',i.received_records=i.received_records+?,i.last_consumed_at=CURRENT_TIMESTAMP(3),i.phase='consuming' WHERE r.id=1 AND i.logical_window=?";
      try(PreparedStatement p=db.prepareStatement(sql)){
        p.setLong(1,ts);p.setLong(2,pendingRecords);p.setLong(3,ts/SIZE*SIZE);
        if(p.executeUpdate()<1)throw new IllegalStateException("progress window mismatch");
        pendingRecords=0;touch=System.currentTimeMillis();
      }
    }
'''+s[end:]
    s=once(s,"      flushIngest(ctx.getCurrentKey());\n      db.setAutoCommit(false);",
           "      db.setAutoCommit(false);")
    s=once(s,'        try(ResultSet rules=', '''        flushIngest(ctx.getCurrentKey());
        try(ResultSet rules=''')
    s=once(s,'&rewriteBatchedStatements=true','&rewriteBatchedStatements=true&cachePrepStmts=true&prepStmtCacheSqlLimit=4096&useLocalSessionState=true')
    s=once(s,'cfg.setProperty("compression.type","lz4");','cfg.setProperty("compression.type","lz4");cfg.setProperty("batch.size","131072");')
    s=once(s,'        int batch=0;', '        long cleared=System.currentTimeMillis();int batch=0;')
    s=s.replace('batch%500','batch%1250')
    s=once(s,'        producer.flush();','''        long written=System.currentTimeMillis();
        producer.flush();
        long published=System.currentTimeMillis();''')
    s=once(s,'        grids.clear();','''        System.out.println("LAB_PHASE "+ctx.getCurrentKey()+" "+cleared+" "+written+" "+published);
        grids.clear();''')
    return s


def cluster(s):
    s=once(s,'TOPICS=[NAME+"-"+x for x in ("power","vehicle","pile","alert","window-agg")]',
           'TOPICS=[NAME+"-v2-"+x for x in ("power","vehicle","pile")]+[NAME+"-alert",NAME+"-window-agg"]')
    # This run must find the pre-existing test database. Never provision accounts or change grants.
    begin=s.index("    existing=base.admin")
    end=s.index("    admin=AdminClient",begin)
    s=s[:begin]+'''    if not PASSWORD.is_file() or base.admin("SELECT owner FROM cpw_s5lab.owner_check").strip()!="isolated-s5lab":
        raise RuntimeError("18.13 isolated database required")
'''+s[end:]
    return s
