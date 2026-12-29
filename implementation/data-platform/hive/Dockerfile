FROM busybox:1.36.1-musl AS tools
FROM apache/hadoop:3.4.1 AS hadoop
FROM apache/hive:4.1.0
COPY --from=tools /bin/busybox /usr/bin/which
COPY --from=hadoop /usr/bin/find /usr/bin/find
RUN /usr/bin/find /opt/tez -maxdepth 0 -ls && /usr/bin/which bash
