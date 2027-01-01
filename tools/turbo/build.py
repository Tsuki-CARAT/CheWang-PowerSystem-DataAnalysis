"""Build a separate Flink worker from the existing reviewed demo. Never edit work/demo-build."""
from pathlib import Path
import sys
import subprocess
import shutil
import textwrap

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
TOOLS=ROOT/"tools"
sys.path.insert(0,str(TOOLS))
import prepare_demo_sources as source

RUN=ROOT/"preparation/dashboard/web/.runtime/18.6-speed"
LIB=RUN/"lib"


def section(s,left,right,replacement):
    i=s.index(left)
    j=s.index(right,i)
    return s[:i]+replacement+s[j:]


def build():
    RUN.mkdir(parents=True,exist_ok=True)
    source.OUT=RUN
    source.prepare()
    s=(RUN/"CpwDemoJob.java").read_text(encoding="utf8")
    s=section(s,'    boolean append(','    Double pileValue(', (HERE/"append.java.inc").read_text(encoding="utf8").rstrip()+"\n")
    s=section(s,'    public void processElement(', '    void publish(', (HERE/"process.java.inc").read_text(encoding="utf8").rstrip()+"\n")
    s=section(s,'  static long timestamp(', '  static String fmt(','''  static long timestamp(byte[] row){return java.nio.ByteBuffer.wrap(row).getLong();}
  static class Binary implements org.apache.flink.api.common.serialization.DeserializationSchema<byte[]>{
    public byte[] deserialize(byte[] b){return b;}
    public boolean isEndOfStream(byte[] b){return false;}
    public org.apache.flink.api.common.typeinfo.TypeInformation<byte[]> getProducedType(){
      return org.apache.flink.api.common.typeinfo.TypeInformation.of(byte[].class);
    }
  }
''')
    for a,b in [
        ("CpwDemoJob","Speed90"),("cpw_demo","cpw_speed90"),("cpw-demo-","cpw-speed90-"),
        ("CPW-DEMO-15min","CPW-SPEED90-15min"),("Long,String,String","Long,byte[],String"),
        ("KafkaSource.<String>","KafkaSource.<byte[]>"),("new SimpleStringSchema()","new Binary()"),
        ("WatermarkStrategy.<String>","WatermarkStrategy.<byte[]>"),
        ("<1500","<350"),("setAutoWatermarkInterval(250)","setAutoWatermarkInterval(60)"),
        ("file:///checkpoints/cpw-demo","file:///tmp/checkpoints-speed90"),
        ("env.setParallelism(1);","env.setParallelism(1);env.setRestartStrategy(org.apache.flink.api.common.restartstrategy.RestartStrategies.noRestart());"),
        ("int p=g.counts[0],v=g.counts[1];",'''for(int c:g.counts)if(c!=0 && c!=90)throw new IllegalStateException("incomplete grid window");
          int p=g.counts[0],v=g.counts[1];'''),
        ('getExecutionEnvironment();','createLocalEnvironmentWithWebUI(new Configuration());')
    ]:
        if a not in s:raise RuntimeError("上游源码变化 "+a)
        s=s.replace(a,b)
    if "cpw_demo" in s or "cpw-demo-" in s or "mysql:3306/cpw_app?" in s:raise RuntimeError("unisolated target")
    # Independent loopback REST port for startup checks, no second external Flink cluster.
    s=s.replace('var env=StreamExecutionEnvironment.createLocalEnvironmentWithWebUI(new Configuration());',
        '''Configuration config=new Configuration();
    config.setString("rest.port","8081");
    config.setString("rest.bind-address","0.0.0.0");
    config.setString("taskmanager.numberOfTaskSlots","1");
    var env=StreamExecutionEnvironment.createLocalEnvironmentWithWebUI(config);''')
    (RUN/"Speed90.java").write_text(s,encoding="utf8")
    gen=(RUN/"demo_generator.py").read_text(encoding="utf8")
    # Use the existing ODS filter, numeric rounding, vehicle deduplication and pile expansion.
    pre=gen[gen.index('    if not a.all_grids:'):gen.index('    print("data=')]
    load=gen[gen.index("        power = {}"):gen.index("        cycle = 0")]
    common=gen[gen.index('PILE_TYPES ='):gen.index('def main():')]
    body="""import csv,os,math
from pathlib import Path
from types import SimpleNamespace
"""+common+"""
def load(folder):
    a=SimpleNamespace(data=str(folder),all_grids=False,pile_include_zero=True)
    ticks,slots,dt,only=90,list(range(69,74)),"20260907",("power","vehicle","pile")
    slot_set=set(slots)
"""+pre+textwrap.indent(textwrap.dedent(load),"    ")+"""
    return sorted(allowed),power,vehicle,pile
"""
    compile(body,"ods90.py","exec")
    (RUN/"ods90.py").write_text(body,encoding="utf8")
    for name in ("cpw-kafka.jar","cpw-mysql.jar","flink-dist-1.20.2.jar"):
        file=ROOT/"work/demo-build/lib"/name
        if not file.exists():
            LIB.mkdir(exist_ok=True)
            subprocess.run(["docker","cp","cpw-flink-tm:/opt/flink/lib/"+name,str(LIB/name)],check=True)
    classes=RUN/"classes"
    classes.mkdir(exist_ok=True)
    cp=str(ROOT/"work/demo-build/lib/*")+";"+str(LIB/"*")
    subprocess.run(["javac","-encoding","UTF-8","--release","17","-proc:none","-cp",cp,
                    "-d",str(classes),str(RUN/"Speed90.java")],check=True)
    subprocess.run(["jar","--create","--file",str(RUN/"speed90.jar"),"-C",str(classes),"."],check=True)
    print("独立作业编译完成",flush=True)


if __name__=="__main__":
    build()
