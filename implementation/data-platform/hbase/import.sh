set -eu
cd /tmp
mkdir -p /tmp/cpw-hb
CP=$(/opt/hbase/bin/hbase classpath)
javac -encoding UTF-8 -proc:none -cp "$CP" -d /tmp/cpw-hb /cpw/CpwImport.java
export HBASE_CLASSPATH="/tmp/cpw-hb"
export HBASE_HEAPSIZE=448
exec /opt/hbase/bin/hbase CpwImport "$@"
