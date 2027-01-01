import org.apache.flink.api.common.eventtime.WatermarkStrategy;
import org.apache.flink.api.common.serialization.SimpleStringSchema;
import org.apache.flink.api.common.state.*;
import org.apache.flink.configuration.Configuration;
import org.apache.flink.connector.kafka.source.KafkaSource;
import org.apache.flink.connector.kafka.source.enumerator.initializer.OffsetsInitializer;
import org.apache.flink.streaming.api.environment.StreamExecutionEnvironment;
import org.apache.flink.streaming.api.functions.KeyedProcessFunction;
import org.apache.flink.streaming.api.functions.sink.v2.DiscardingSink;
import org.apache.flink.util.Collector;
import org.apache.flink.shaded.jackson2.com.fasterxml.jackson.databind.*;
import org.apache.flink.kafka.shaded.org.apache.kafka.clients.producer.*;
import org.apache.flink.kafka.shaded.org.apache.kafka.common.serialization.StringSerializer;
import org.apache.flink.kafka.shaded.org.apache.kafka.clients.consumer.OffsetResetStrategy;
import java.nio.file.*;
import java.time.*;
import java.time.format.DateTimeFormatter;
import java.util.*;
import java.sql.*;
import java.util.concurrent.atomic.AtomicReference;

public class CpwJob {
  static final String BROKER="kafka:9092", MODE="ods_replay";
  static final long SIZE=900000;
  static final ObjectMapper JSON=new ObjectMapper();
  static final ZoneId Z=ZoneId.of("Asia/Shanghai");
  static final String[] TYPES={"v2g_30","v2g_60","v2g_120","v2g_inf","ac","dc_30","dc_60","dc_120","dc_250","dc_480","dc_1k","dc_inf"};
  static final List<String> PILES=Arrays.asList(TYPES);
  // Fixed course dimension in TYPES order. verify_quality.py checks it against pile_info.csv.
  static final double[] RATED_KW={30,60,120,150,7,30,60,120,250,480,1000,600};
  static boolean abnormalPile(int type,double total,double occupied,double free,double kw){
    // Same 0.5 kW tolerance as cpw_dwd.dwd_pile_long. Preserve the observed power.
    return kw<0 || Math.abs(total-occupied-free)>0.00001 || kw>occupied*RATED_KW[type]+0.5;
  }
  static final String[] COLUMNS=("grid_id window_start window_end charge_load station_load pv_gen veh chg_veh avg_soc "+
      "charge_ratio pile_cnt capacity_kw load_ratio online_piles pile_occupied pile_free pile_power power_ticks vehicle_ticks "+
      "missing_power missing_vehicle missing_pile dirty source_mode").split(" ");
  static long timestamp(String s){
    int i=s.indexOf("\"event_ts\"");
    if(i<0)throw new IllegalArgumentException("event_ts required");
    int b=s.indexOf(':',i)+1;while(s.charAt(b)==' ')b++;
    int e=b;while(e<s.length() && Character.isDigit(s.charAt(e)))e++;
    if(e-b!=13)throw new IllegalArgumentException("epoch milliseconds required");
    return Long.parseLong(s.substring(b,e));
  }
  static String fmt(long t){return Instant.ofEpochMilli(t).atZone(Z).format(DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss"));}
  public static class Grid {
    public long[] ticks=new long[14*15];
    public double[] pile=new double[48];
    public int[] counts=new int[14];
    public double kw,station,pv,veh,chg,soc,weight;
    public boolean dirty;
    public Grid(){}
    boolean append(JsonNode n,long ts) {
      int i=n.has("charge_load")?0:n.has("num_vehicle")?1:2+PILES.indexOf(n.path("pile_type").asText());
      if(i==1&&!n.has("num_vehicle")) throw new IllegalArgumentException("unknown stream");
      int second=(int)((ts%SIZE)/1000);
      int a=i*15+second/64;long bit=1L<<(second%64);
      if((ticks[a]&bit)!=0)return false;
      ticks[a]|=bit; counts[i]++;
      if(i==0){
        double x=n.get("charge_load").doubleValue();
        kw+=x; station+=n.get("station_load").doubleValue();pv+=n.get("pv_gen").doubleValue();dirty|=x<0;
      } else if(i==1){
        double v=n.get("num_vehicle").doubleValue();veh+=v;chg+=n.get("num_vehicle_c").doubleValue();
        if(n.hasNonNull("avg_soc")){soc+=v*n.get("avg_soc").doubleValue();weight+=v;}
      } else {
        int j=(i-2)*4;
        double t=n.get("pile_total").doubleValue(),o=n.get("pile_occupied").doubleValue(),f=n.get("pile_free").doubleValue(),w=n.get("pile_power").doubleValue();
        pile[j]+=t;pile[j+1]+=o;pile[j+2]+=f;pile[j+3]+=w;dirty|=abnormalPile(i-2,t,o,f,w);
      }
      return true;
    }
    Double pileValue(int k){
      double sum=0;boolean any=false;
      for(int i=2;i<14;i++)if(counts[i]>0){any=true;sum+=pile[(i-2)*4+k]/counts[i];}
      return any?sum:null;
    }
  }
  static class Windows extends KeyedProcessFunction<Long,String,String>{
    transient MapState<String,Grid> grids;
    transient ValueState<Boolean> registered;
    transient Connection db;
    transient KafkaProducer<String,String> producer;
    transient AtomicReference<Exception> trouble;
    transient TreeMap<String,int[]> dim;
    long touch;
    public void open(Configuration ignored)throws Exception{
      grids=getRuntimeContext().getMapState(new MapStateDescriptor<>("measurements",String.class,Grid.class));
      registered=getRuntimeContext().getState(new ValueStateDescriptor<>("scheduled",Boolean.class));
      Properties props=new Properties();props.setProperty("user","cpw_app_user");
      props.setProperty("password",Files.readString(Path.of("/run/secrets/cpw_app_password")).trim());
      db=new com.mysql.cj.jdbc.Driver().connect("jdbc:mysql://mysql:3306/cpw_app?sslMode=REQUIRED&rewriteBatchedStatements=true&connectionTimeZone=Asia/Shanghai&connectTimeout=10000",props);
      dim=new TreeMap<>();
      try(Statement s=db.createStatement();ResultSet r=s.executeQuery("SELECT grid_id,pile_cnt,capacity_kw FROM ads_grid_heatmap WHERE dt='20260907' AND pile_cnt>0")){
        while(r.next())dim.put(r.getString(1),new int[]{r.getInt(2),r.getInt(3)});
      }
      if(dim.size()!=5000)throw new IllegalStateException("dimension count "+dim.size());
      Properties cfg=new Properties();cfg.setProperty("bootstrap.servers",BROKER);cfg.setProperty("acks","all");
      cfg.setProperty("enable.idempotence","true");cfg.setProperty("linger.ms","10");
      producer=new KafkaProducer<>(cfg,new StringSerializer(),new StringSerializer());trouble=new AtomicReference<>();
    }
    void progress(long ts,boolean late)throws Exception{
      if(!late && System.currentTimeMillis()-touch<1500)return;
      touch=System.currentTimeMillis();
      String q=late?"UPDATE rt_progress SET late_events=late_events+1 WHERE id=1":
        "UPDATE rt_progress SET last_update=CURRENT_TIMESTAMP(3),event_ts=?,source_mode='ods_replay' WHERE id=1";
      try(PreparedStatement p=db.prepareStatement(q)){if(!late)p.setLong(1,ts);p.executeUpdate();}
    }
    public void processElement(String s,Context ctx,Collector<String> out)throws Exception{
      long ts=ctx.timestamp(),end=ctx.getCurrentKey()+SIZE-1;
      JsonNode n=JSON.readTree(s);
      if("watermark".equals(n.path("control").asText()))return;
      if(!MODE.equals(n.path("source_mode").asText()))throw new IllegalArgumentException("unexpected source mode");
      String id=n.path("grid_id").asText();
      if(!dim.containsKey(id))return;
      if(end<=ctx.timerService().currentWatermark()){progress(ts,true);return;}
      if(registered.value()==null){ctx.timerService().registerEventTimeTimer(end);registered.update(true);}
      Grid g=grids.get(id);
      if(g==null)g=new Grid();
      if(g.append(n,ts)){grids.put(id,g);progress(ts,false);}
    }
    void publish(String topic,String key,Object value)throws Exception{
      producer.send(new ProducerRecord<>(topic,key,JSON.writeValueAsString(value)),(m,e)->{if(e!=null)trouble.compareAndSet(null,e);});
    }
    void alert(PreparedStatement ps,String rule,String grid,String start,String end,double value,double threshold)throws Exception{
      if(value<=threshold)return;
      String key=rule+"|"+start.replaceAll("[^0-9]","").substring(0,12)+"|"+(grid==null?"CITY":grid);
      String priority=grid==null?"p1":"p0";
      Object[] a={key,rule,priority,grid,start,end,value,threshold,MODE};
      String[] fields={"alert_id","rule_id","priority","grid_id","window_start","window_end","metric_value","threshold","source_mode"};
      Map<String,Object> map=new LinkedHashMap<>();
      for(int i=0;i<a.length;i++){ps.setObject(i+1,a[i]);map.put(fields[i],a[i]);}
      ps.addBatch();publish("cpw-alert",key,map);
    }
    public void onTimer(long timer,OnTimerContext ctx,Collector<String> out)throws Exception{
      String start=fmt(ctx.getCurrentKey()),end=fmt(timer+1);
      double city=0,veh=0,chg=0,online=0,missLimit=0.05,peakLimit=230000;
      int missing=0,nv=0,nl=0;
      String names=String.join(",",COLUMNS);
      String up=String.join(",",Arrays.stream(COLUMNS).skip(2).map(c->c+"=VALUES("+c+")").toArray(String[]::new));
      db.setAutoCommit(false);
      try(Statement st=db.createStatement();
          PreparedStatement put=db.prepareStatement("INSERT INTO rt_grid_15min("+names+",last_update) VALUES("+ "?,".repeat(COLUMNS.length)+"CURRENT_TIMESTAMP(3)) ON DUPLICATE KEY UPDATE "+up+",last_update=CURRENT_TIMESTAMP(3)");
          PreparedStatement alerts=db.prepareStatement("INSERT INTO rt_alert(alert_id,rule_id,priority,grid_id,window_start,window_end,metric_value,threshold,source_mode) VALUES(?,?,?,?,?,?,?,?,?) ON DUPLICATE KEY UPDATE active=1,metric_value=VALUES(metric_value),threshold=VALUES(threshold),last_update=CURRENT_TIMESTAMP(3)");
          PreparedStatement summary=db.prepareStatement("INSERT INTO rt_window VALUES(?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP(3)) ON DUPLICATE KEY UPDATE charge_load=VALUES(charge_load),veh=VALUES(veh),chg_veh=VALUES(chg_veh),online_piles=VALUES(online_piles),missing_grids=VALUES(missing_grids),missing_ratio=VALUES(missing_ratio),last_update=CURRENT_TIMESTAMP(3)")){
        try(ResultSet rules=st.executeQuery("SELECT rule_id,threshold FROM rt_rule_config FOR SHARE")){
          while(rules.next()){
            if(rules.getString(1).equals("R-MISSING"))missLimit=rules.getDouble(2);
            if(rules.getString(1).equals("R-CITY-PEAK"))peakLimit=rules.getDouble(2);
          }
        }
        st.executeUpdate("UPDATE rt_alert SET active=0 WHERE window_start='"+start+"'");
        int batch=0;
        for(var entry:dim.entrySet()){
          String id=entry.getKey();int[] d=entry.getValue();
          Grid g=grids.get(id);if(g==null)g=new Grid();
          int p=g.counts[0],v=g.counts[1];Double kw=p==0?null:Math.rint(g.kw/p*1e9)/1e9;
          Double ratio=p==0||d[1]==0?null:kw/d[1];
          Double total=g.pileValue(0);
          if(p==0)missing++;else city+=kw;
          if(v>0){veh+=g.veh;chg+=g.chg;nv++;}
          if(total!=null){online+=total;nl++;}
          Object[] row={id,start,end,kw,p==0?null:g.station/p,p==0?null:g.pv/p,v==0?null:g.veh,v==0?null:g.chg,
           g.weight>0?g.soc/g.weight:null,g.veh>0?g.chg/g.veh:null,d[0],d[1],ratio,total,g.pileValue(1),g.pileValue(2),g.pileValue(3),
           p,v,p==0?1:0,v==0?1:0,total==null?1:0,g.dirty?1:0,MODE};
          Map<String,Object> obj=new LinkedHashMap<>();
          for(int i=0;i<row.length;i++){put.setObject(i+1,row[i]);obj.put(COLUMNS[i],row[i]);}
          put.addBatch();if(++batch%500==0)put.executeBatch();
          publish("cpw-window-agg",id+"|"+start,obj);
          if(ratio!=null)alert(alerts,"R-OVERLOAD",id,start,end,ratio,0.05);
        }
        if(batch%500!=0)put.executeBatch();
        city=Math.rint(city*1e6)/1e6;
        double rate=missing/(double)dim.size();
        Object[] vals={start,end,missing==dim.size()?null:city,nv==0?null:veh,nv==0?null:chg,nl==0?null:online,missing,rate,MODE};
        for(int i=0;i<vals.length;i++)summary.setObject(i+1,vals[i]);
        summary.executeUpdate();
        alert(alerts,"R-MISSING",null,start,end,rate,missLimit);
        alert(alerts,"R-CITY-PEAK",null,start,end,city,peakLimit);
        alerts.executeBatch();
        producer.flush();
        if(trouble.get()!=null)throw trouble.get();
        st.executeUpdate("UPDATE rt_progress SET last_update=CURRENT_TIMESTAMP(3) WHERE id=1");
        db.commit();
        System.out.println("CPW-CLOSED "+start+" wm="+ctx.timerService().currentWatermark()+" kw="+city+" missing="+missing);
        grids.clear();registered.clear();
      }catch(Exception e){db.rollback();throw e;}finally{db.setAutoCommit(true);}
    }
    public void close() throws Exception{if(producer!=null)producer.close();if(db!=null)db.close();}
  }
  public static void main(String[] args)throws Exception{
    var env=StreamExecutionEnvironment.getExecutionEnvironment();
    env.setParallelism(1);env.enableCheckpointing(15000);
    env.getCheckpointConfig().setCheckpointStorage("file:///checkpoints/cpw");
    env.getConfig().setAutoWatermarkInterval(250);
    var init=args.length>0&&args[0].equals("earliest")?OffsetsInitializer.earliest():OffsetsInitializer.committedOffsets(OffsetResetStrategy.EARLIEST);
    var src=KafkaSource.<String>builder().setTopics("cpw-power","cpw-vehicle","cpw-pile").setBootstrapServers(BROKER)
      .setGroupId("cpw-p3-v1").setStartingOffsets(init).setValueOnlyDeserializer(new SimpleStringSchema()).build();
    var strategy=WatermarkStrategy.<String>forBoundedOutOfOrderness(Duration.ofSeconds(30))
       .withTimestampAssigner((s,prev)->timestamp(s)).withIdleness(Duration.ofSeconds(45));
    env.fromSource(src,strategy,"Kafka 3 inputs").uid("cpw-source")
       .keyBy(s->timestamp(s)/SIZE*SIZE)
       .process(new Windows()).name("15 min event-time + MySQL + Kafka").uid("cpw-window")
       .sinkTo(new DiscardingSink<>());
    env.execute("CPW-P3-15min");
  }
}
