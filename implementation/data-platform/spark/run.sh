set -eu
exec /opt/spark/bin/spark-submit --master 'local[4]' --driver-memory 2304m \
  --conf spark.ui.enabled=false --conf spark.sql.shuffle.partitions=8 \
  --conf spark.hadoop.dfs.client.use.datanode.hostname=true \
  --conf spark.sql.sources.partitionColumnTypeInference.enabled=false \
  --conf spark.sql.session.timeZone=Asia/Shanghai --jars /jdbc/mysql.jar /cpw/sync.py
