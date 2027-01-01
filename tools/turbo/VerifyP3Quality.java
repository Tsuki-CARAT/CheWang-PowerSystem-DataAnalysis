import java.nio.ByteBuffer;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.zip.InflaterInputStream;

/** Local parity test for both production and speed90 Grid accumulators. No Kafka writes. */
public class VerifyP3Quality {
  public static void main(String[] args) throws Exception {
    Path folder=Path.of(args[0]);
    for(int i=0;i<CpwJob.TYPES.length;i++){
      double bound=CpwJob.RATED_KW[i]+.5;
      if(CpwJob.abnormalPile(i,1,1,0,bound) ||
         !CpwJob.abnormalPile(i,1,1,0,Math.nextUp(bound))) throw new AssertionError("boundary");
    }
    for(int slot=69;slot<=73;slot++){
      Speed90.Grid[] fast=new Speed90.Grid[5000];
      CpwJob.Grid[] normal=new CpwJob.Grid[5000];
      for(int j=0;j<5000;j++){
        fast[j]=new Speed90.Grid();
        normal[j]=new CpwJob.Grid();
      }
      for(int kind=0;kind<3;kind++){
        ByteBuffer data;
        try(var input=new InflaterInputStream(Files.newInputStream(folder.resolve("tick-"+slot+"-"+kind+".bin")))){
          data=ByteBuffer.wrap(input.readAllBytes());
        }
        int type=data.get(), n=data.getInt();
        for(int j=0;j<n;j++){
          int id=Short.toUnsignedInt(data.getShort());
          int stream=type==2 ? 2+data.get() : type;
          var node=CpwJob.JSON.createObjectNode();
          int pos=data.position();
          if(type==0){
            node.put("charge_load",data.getDouble()).put("station_load",data.getDouble()).put("pv_gen",data.getDouble());
          }else if(type==1){
            node.put("num_vehicle",data.getDouble()).put("num_vehicle_c",data.getDouble());
            double soc=data.getDouble();
            if(Double.isFinite(soc))node.put("avg_soc",soc);
          }else{
            node.put("pile_type",CpwJob.TYPES[stream-2]).put("pile_total",data.getDouble())
                .put("pile_occupied",data.getDouble()).put("pile_free",data.getDouble())
                .put("pile_power",data.getDouble()).put("swap_orders",data.getDouble());
          }
          for(int tick=0;tick<90;tick++){
            data.position(pos);
            fast[id].append(stream,data,tick*10000L);
            normal[id].append(node,tick*10000L);
          }
        }
        if(data.hasRemaining())throw new AssertionError("payload");
      }
      for(int i=0;i<5000;i++){
        if(fast[i].dirty!=normal[i].dirty)throw new AssertionError("quality");
        if(fast[i].dirty)System.out.println("DIRTY "+slot+" "+i);
      }
    }
  }
}
