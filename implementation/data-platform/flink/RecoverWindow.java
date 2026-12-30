import java.sql.*;
import java.time.Duration;
import java.util.*;
import org.apache.flink.api.common.eventtime.WatermarkStrategy;
import org.apache.flink.api.common.serialization.SimpleStringSchema;
import org.apache.flink.api.common.restartstrategy.RestartStrategies;
import org.apache.flink.connector.kafka.source.KafkaSource;
import org.apache.flink.connector.kafka.source.enumerator.initializer.OffsetsInitializer;
import org.apache.flink.kafka.shaded.org.apache.kafka.common.TopicPartition;
import org.apache.flink.kafka.shaded.org.apache.kafka.clients.consumer.OffsetResetStrategy;
import org.apache.flink.streaming.api.environment.StreamExecutionEnvironment;
import org.apache.flink.streaming.api.functions.sink.v2.DiscardingSink;
import org.apache.flink.util.Collector;

/** One sealed ODS window. Uses the normal aggregator and sinks, with checks before publication. */
public class RecoverWindow extends CpwJob {
  public static class CheckedWindows extends Windows {
    final long first;
    public CheckedWindows(long first){this.first=first;}
    @Override public void processElement(String s,Context ctx,Collector<String> out)throws Exception {
      long delta=ctx.timestamp()-first;
      if(delta<0 || delta>=SIZE || delta%10000!=0)
        throw new IllegalArgumentException("Out of scope timestamp");
      super.processElement(s,ctx,out);
    }
    @Override public void onTimer(long timer,OnTimerContext ctx,Collector<String> out)throws Exception {
      if(timer+1!=first+SIZE)throw new IllegalStateException("Unexpected window");
      try(PreparedStatement q=db.prepareStatement(
            "SELECT COUNT(*) FROM rt_window WHERE window_start>=?")){
        q.setString(1,fmt(first));
        try(ResultSet r=q.executeQuery()){
          if(!r.next() || r.getInt(1)!=0)throw new IllegalStateException("Window already closed");
        }
      }
      Set<String> remaining=new HashSet<>(dim.keySet());
      try(PreparedStatement q=db.prepareStatement(
          "SELECT grid_id,missing_power,missing_vehicle,missing_pile,charge_load,veh,chg_veh FROM ads_grid_15min WHERE dt=? AND slot=?")){
        q.setString(1,fmt(first).substring(0,10).replace("-",""));
        q.setInt(2,1+(int)(java.time.Instant.ofEpochMilli(first).atZone(Z).toLocalTime().toSecondOfDay()/900));
        try(ResultSet r=q.executeQuery()){
          while(r.next()){
            String id=r.getString(1);
            if(!remaining.remove(id))throw new IllegalStateException("Invalid grid "+id);
            Grid g=grids.get(id);
            if(g==null)g=new Grid();
            for(int i=0;i<g.counts.length;i++){
              int flag=r.getInt(2+Math.min(i,2));
              if(r.wasNull() || g.counts[i]!=90*(1-flag))
                throw new IllegalStateException("Incomplete grid "+id+" stream "+i);
            }
            if((g.counts[0]>0 && Math.abs(g.kw/90-r.getDouble(5))>1e-6)
              || Math.abs(g.veh-r.getDouble(6))>1e-6 || Math.abs(g.chg-r.getDouble(7))>1e-6)
              throw new IllegalStateException("ADS mismatch "+id);
          }
        }
      }
      if(!remaining.isEmpty())throw new IllegalStateException("Incomplete ADS scope");
      super.onTimer(timer,ctx,out);
    }
  }
  public static void main(String[] args)throws Exception {
    if(args.length!=11 || !args[0].matches("cpw-repair-[0-9]{8}-[0-9]{1,2}-[a-f0-9]{10}"))
      throw new IllegalArgumentException("Expected isolated prefix, start ms and nine exclusive offsets");
    long first=Long.parseLong(args[1]);
    if(first%SIZE!=0)throw new IllegalArgumentException("Window alignment");
    Map<TopicPartition,Long> from=new HashMap<>(),to=new HashMap<>();
    List<String> topics=new ArrayList<>();
    int idx=2;
    for(String stream:new String[]{"vehicle","power","pile"}){
      String topic=args[0]+"-"+stream;
      topics.add(topic);
      for(int p=0;p<3;p++){
        TopicPartition tp=new TopicPartition(topic,p);
        long end=Long.parseLong(args[idx++]);
        if(end<=0)throw new IllegalArgumentException("Missing partition");
        from.put(tp,0L);
        to.put(tp,end);
      }
    }
    var env=StreamExecutionEnvironment.getExecutionEnvironment();
    env.setParallelism(1);
    env.setRestartStrategy(RestartStrategies.noRestart());
    env.enableCheckpointing(15000);
    env.getCheckpointConfig().setCheckpointStorage("file:///checkpoints/cpw");
    var source=KafkaSource.<String>builder().setBootstrapServers(BROKER).setTopics(topics)
      .setGroupId(args[0]+"-bounded").setValueOnlyDeserializer(new SimpleStringSchema())
      .setStartingOffsets(OffsetsInitializer.offsets(from,OffsetResetStrategy.NONE))
      .setBounded(OffsetsInitializer.offsets(to,OffsetResetStrategy.NONE)).build();
    var strategy=WatermarkStrategy.<String>forBoundedOutOfOrderness(Duration.ofSeconds(30))
      .withTimestampAssigner((s,prev)->timestamp(s));
    env.fromSource(source,strategy,"Isolated ODS input")
      .keyBy(s->timestamp(s)/SIZE*SIZE).process(new CheckedWindows(first))
      .name("Validated window").sinkTo(new DiscardingSink<>());
    env.execute(args[0]);
  }
}
