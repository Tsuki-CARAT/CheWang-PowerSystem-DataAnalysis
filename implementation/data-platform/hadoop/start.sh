#!/bin/bash
 set -eu
 case "$1" in
   namenode)
     if [ ! -s /data/name/current/VERSION ]; then
       if [ -n "$(ls -A /data/name)" ]; then
         echo "Unrecognized nonempty NameNode directory. Refusing to format." >&2
         exit 1
       fi
       hdfs namenode -format -nonInteractive -clusterid CID-cpw-data-platform
     fi
     exec hdfs namenode
     ;;
   datanode)
     exec hdfs datanode
     ;;
   *) exit 2 ;;
 esac
 