#!/bin/bash
set -eu
export HADOOP_HOME=/opt/hadoop HIVE_HOME=/opt/hive TEZ_HOME=/opt/tez
export HADOOP_CONF_DIR=/opt/hadoop/etc/hadoop
export HADOOP_MAPRED_HOME=/opt/hadoop HADOOP_YARN_HOME=/opt/hadoop HADOOP_HDFS_HOME=/opt/hadoop HADOOP_COMMON_HOME=/opt/hadoop
export PATH=/opt/hadoop/bin:/opt/hive/bin:$PATH
export HADOOP_LOG_DIR=/tmp YARN_LOG_DIR=/tmp
export JAVA_TOOL_OPTIONS="--add-opens=java.base/java.lang=ALL-UNNAMED --add-opens=java.base/java.util=ALL-UNNAMED --add-opens=java.base/java.nio=ALL-UNNAMED --add-opens=java.base/java.net=ALL-UNNAMED --add-opens=java.base/java.io=ALL-UNNAMED --add-opens=java.base/java.lang.reflect=ALL-UNNAMED --add-opens=java.base/java.util.concurrent=ALL-UNNAMED --add-opens=java.base/sun.nio.ch=ALL-UNNAMED"
case "$1" in
  resourcemanager|nodemanager) exec yarn "$1" ;;
  tez)
    tar -C /opt/tez -czf /tmp/cpw-tez.tar.gz ./
    exec hdfs dfs -put /tmp/cpw-tez.tar.gz /apps/tez/cpw-tez.tar.gz ;;
esac
export HADOOP_CLASSPATH="/opt/tez/*:/opt/tez/lib/*:/opt/hive/lib/*"
export HIVE_CONF_DIR=/tmp/cpw-conf
mkdir -p "$HIVE_CONF_DIR"
cp /opt/hive/conf/*.xml "$HIVE_CONF_DIR/" 2>/dev/null || true
cp /cpw/tez-site.xml "$HIVE_CONF_DIR/"
cd /tmp
if [ "$1" = hiveserver2 ]; then
  cp /cpw/hive-site.xml "$HIVE_CONF_DIR/"
  exec /opt/hive/bin/hiveserver2
fi
umask 077
secret=$(cat /run/secrets/cpw_hive_password)
[[ "$secret" =~ ^[0-9a-f]{48}$ ]]
while IFS= read -r line; do
  echo "${line/__METASTORE_PASSWORD__/$secret}"
done < /cpw/metastore-site.template.xml > "$HIVE_CONF_DIR/hive-site.xml"
unset secret
case "$1" in
  init) exec /opt/hive/bin/schematool -dbType mysql -initSchema ;;
  metastore) exec /opt/hive/bin/hive --service metastore -p 9083 ;;
  *) exit 2 ;;
esac
