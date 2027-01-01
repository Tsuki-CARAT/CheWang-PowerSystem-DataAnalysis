transient byte[] buffer;
    transient String[] keys;
    transient java.util.zip.Inflater decoder;
    public void processElement(byte[] block,Context ctx,Collector<String> out)throws Exception{
      long ts=ctx.timestamp(), end=ctx.getCurrentKey()+SIZE-1;
      if(block.length==8)return; // event-time watermark control
      if(end<=ctx.timerService().currentWatermark()){progress(ts,true);return;}
      if(ts%10000!=0)throw new IllegalArgumentException("sampling interval");
      if(registered.value()==null){ctx.timerService().registerEventTimeTimer(end);registered.update(true);}
      if(buffer==null){
        buffer=new byte[3200000];
        decoder=new java.util.zip.Inflater();
        keys=dim.keySet().toArray(new String[0]);
      }
      decoder.reset();decoder.setInput(block,8,block.length-8);
      int size=decoder.inflate(buffer);
      if(!decoder.finished() || decoder.getRemaining()!=0)throw new IllegalArgumentException("invalid compressed tick");
      java.nio.ByteBuffer raw=java.nio.ByteBuffer.wrap(buffer,0,size);
      int stream=raw.get()&255, n=raw.getInt();
      if(stream>2 || n<=0 || n>60000 || raw.remaining()!=n*(stream==2?43:26))
        throw new IllegalArgumentException("batch shape");
      int previous=-1;
      Grid g=null;
      for(int r=0;r<n;r++){
        int index=Short.toUnsignedInt(raw.getShort());
        int type=stream==2?2+Byte.toUnsignedInt(raw.get()):stream;
        if(index>=keys.length || type>=14 || index<previous)throw new IllegalArgumentException("bad grid or type");
        if(index!=previous){
          if(g!=null)grids.put(keys[previous],g);
          previous=index;
          g=grids.get(keys[index]);
          if(g==null)g=new Grid();
        }
        g.append(type,raw,ts);
      }
      grids.put(keys[previous],g);
      pendingRecords+=n;progress(ts,false);
    }
