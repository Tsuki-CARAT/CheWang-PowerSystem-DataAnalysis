import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.security.MessageDigest;
import java.util.concurrent.TimeUnit;
import org.apache.hadoop.conf.Configuration;
import org.apache.hadoop.fs.FileSystem;
import org.apache.hadoop.fs.Path;
import org.apache.hadoop.hbase.*;
import org.apache.hadoop.hbase.client.*;
import org.apache.hadoop.hbase.util.Bytes;

/** Single-week, versioned snapshot loader. Never truncate, drop or change foreign tables. */
public final class CpwImport {
    static final String OWNER="cpw-history-09-v1";
    static final byte[] F=Bytes.toBytes("d");
    static final Map<String,Integer> expected=new LinkedHashMap<>();
    static {
        expected.put("street_dim",226);
        expected.put("street_15min",151872);
        expected.put("street_daily",1582);
        expected.put("grid_latest",28110);
    }
    static byte[] b(String v){return Bytes.toBytes(v);}
    static String val(Result row,String qualifier){return Bytes.toString(row.getValue(F,b(qualifier)));}
    static void require(boolean ok,String reason) throws IOException {
        if(!ok)throw new IOException(reason);
    }
    static void event(String s){System.out.println("CPW9 "+s);}
    static TableName name(String n){return TableName.valueOf("cpw:"+n);}
    static void init(Admin a)throws Exception{
        try {a.getNamespaceDescriptor("cpw");}
        catch (NamespaceNotFoundException no){a.createNamespace(NamespaceDescriptor.create("cpw").build());}
        for(String n:expected.keySet()){
            TableName tn=name(n);
            if(!a.tableExists(tn)){
                ColumnFamilyDescriptor cf=ColumnFamilyDescriptorBuilder.newBuilder(F).setMaxVersions(1).build();
                a.createTable(TableDescriptorBuilder.newBuilder(tn).setColumnFamily(cf).setValue("cpw_owner",OWNER).build());
            }
            TableDescriptor desc=a.getDescriptor(tn);
            require(OWNER.equals(desc.getValue("cpw_owner")) && desc.getColumnFamily(F).getMaxVersions()==1 && a.isTableAvailable(tn),"unexpected schema or unavailable "+n);
        }
    }
    static int load(FileSystem fs,Path src,String n,Connection c,boolean verify)throws Exception{
        int rows=0;
        MessageDigest digest=MessageDigest.getInstance("SHA-256");
        try(Table t=c.getTable(name(n));
            BufferedReader in=new BufferedReader(new InputStreamReader(fs.open(src),StandardCharsets.UTF_8),262144);
            ResultScanner scan=verify?t.getScanner(new Scan().setCaching(600).setCacheBlocks(false)):null){
            String[] cols=in.readLine().split("\t",-1);
            require(cols[0].equals("rk") && new HashSet<>(Arrays.asList(cols)).size()==cols.length,"invalid header");
            byte[][] qs=Arrays.stream(cols).map(CpwImport::b).toArray(byte[][]::new);
            String prev="",line;
            List<Put> batch=new ArrayList<>(500);
            while((line=in.readLine())!=null){
                String[] fields=line.split("\t",-1);
                String k=fields[0];
                require(fields.length==cols.length && k.compareTo(prev)>0 && line.indexOf('"')<0,"invalid input "+n+" "+k);
                prev=k;
                byte[] key=b(k);
                Result row=verify?scan.next():null;
                if(verify)require(row!=null && Arrays.equals(key,row.getRow()),"row mismatch "+n+" "+k);
                Put p=verify?null:new Put(key);
                int cells=0;
                for(int i=1;i<fields.length;i++){
                    if(fields[i].isEmpty())continue;
                    cells++;
                    byte[] v=b(fields[i]);
                    if(verify){
                        if(!Arrays.equals(v,row.getValue(F,qs[i])))throw new IOException("value mismatch "+k+" "+cols[i]);
                    } else p.addColumn(F,qs[i],v);
                }
                if(verify){
                    require(cells==row.size(),"null or extra cell "+k);
                    digest.update(b(line+"\n"));
                } else {
                    batch.add(p);
                    if(batch.size()==500){t.put(batch);batch.clear();}
                }
                rows++;
            }
            if(!batch.isEmpty())t.put(batch);
            require(rows==expected.get(n) && (!verify||scan.next()==null),"row count "+n+" "+rows);
        }
        event((verify?"MATCH ":"PUT ")+n+" "+rows+(verify?" "+HexFormat.of().formatHex(digest.digest()):""));
        return rows;
    }
    static void probe(Connection c,String id)throws Exception{
        String prefix=id+"|20260907";
        try(Table d=c.getTable(name("street_dim"));Table st=c.getTable(name("street_15min"));
            Table daily=c.getTable(name("street_daily"));Table grid=c.getTable(name("grid_latest"))){
            Result dim=d.get(new Get(b(id)));
            require("普陀区".equals(val(dim,"xzq_name"))&&"桃浦镇".equals(val(dim,"jd_name")),"street dimension");
            Result r=daily.get(new Get(b(prefix)));
            double energy=Double.parseDouble(val(r,"energy_kwh")), total=0;
            long start=System.nanoTime();
            int count=0,flag=0;
            try(ResultScanner scanner=st.getScanner(new Scan().setRowPrefixFilter(b(prefix+"|")).setCaching(96).setLimit(97))){
                for(Result item:scanner){
                    int slot=Integer.parseInt(val(item,"slot"));
                    require(slot==++count,"slot "+slot);
                    int f=Integer.parseInt(val(item,"fault_window"));
                    require(f==(slot>=69&&slot<=80?1:0),"fault flag");
                    flag+=f;
                    total+=Double.parseDouble(val(item,"charge_load"))*0.25;
                }
            }
            require(count==96 && flag==12 && Math.abs(total-energy)<0.001 && Math.abs(energy-70192.025)<0.001,"street/energy");
            event("CURVE "+prefix+" 96 "+flag+" "+energy+" "+TimeUnit.NANOSECONDS.toMicros(System.nanoTime()-start)+"us");
            Result point=grid.get(new Get(b("92_131")));
            require("桃浦镇".equals(val(point,"jd_name")) && "4".equals(val(point,"pile_cnt")) && "20260907".equals(val(point,"dt")),"grid");
            long[] lat=new long[50];
            for(int i=0;i<lat.length;i++){
                long a=System.nanoTime();
                Result g=grid.get(new Get(b("92_131")));
                lat[i]=System.nanoTime()-a;
                require(!g.isEmpty(),"empty result");
            }
            Arrays.sort(lat);
            event("GRID 92_131 "+val(point,"energy_kwh")+" "+val(point,"pile_cnt")+" p50_us="+lat[24]/1000+" p95_us="+lat[47]/1000);
        }
    }
    public static void main(String[] args)throws Exception{
        String stamp=args[0], sample=args[1];
        require(stamp.matches("[0-9]{8}T[0-9]{12}")&&sample.matches("[0-9]{5}"),"arguments");
        Configuration conf=HBaseConfiguration.create();
        Path path=new Path("hdfs://namenode:8020/cpw/hbase-export/"+stamp);
        try(Connection c=ConnectionFactory.createConnection(conf);Admin a=c.getAdmin();FileSystem fs=path.getFileSystem(conf)){
            require(a.getRegionServers().size()>0,"no live regionserver");
            boolean checkOnly=args.length>2 && args[2].equals("check");
            if(!checkOnly)init(a);
            for(int pass=1;pass<=(checkOnly?1:2);pass++){
                event("RUN "+stamp+" "+pass);
                int total=0;
                for(String n:expected.keySet()){
                    org.apache.hadoop.fs.FileStatus[] files=fs.globStatus(new Path(path,n+"/part-*.csv"));
                    require(files!=null&&files.length==1,"files for "+n);
                    Path src=files[0].getPath();
                    if(!checkOnly){
                        load(fs,src,n,c,false);
                        a.flush(name(n));
                    }
                    total+=load(fs,src,n,c,true);
                }
                probe(c,sample);
                event("PASS "+pass+" "+total);
            }
        }
    }
}
