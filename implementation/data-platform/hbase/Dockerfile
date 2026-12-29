FROM apache/spark:3.5.5-scala2.12-java17-python3-ubuntu
USER root
ENV HBASE_HOME=/opt/hbase HBASE_LOG_DIR=/tmp/hbase-logs HBASE_PID_DIR=/tmp HBASE_MANAGES_ZK=false HADOOP_USER_NAME=hbase LANG=C.UTF-8
RUN mkdir -p /opt/hbase /data/zk /tmp/hbase-logs && chown -R 185:185 /data/zk /tmp/hbase-logs
ADD hbase-2.6.7-hadoop3-bin.tar.gz /opt/dist/
RUN mv /opt/dist/hbase-*/* /opt/hbase/ && test -x /opt/hbase/bin/hbase
USER 185:185
WORKDIR /tmp
ENTRYPOINT ["/opt/hbase/bin/hbase"]
