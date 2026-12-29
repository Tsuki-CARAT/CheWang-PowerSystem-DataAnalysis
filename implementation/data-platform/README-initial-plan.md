# 车桩网数据平台

Compose 项目名为 cpw-data-platform。现阶段仅创建目录和独立桥接网络 cpw-network。Compose 的默认网络指向这张外部网络，由 Docker 单独管理。当前服务列表为空。

## 目录

- config 存放公共配置，mysql、hadoop、hive、spark、hbase、kafka、flink 分别存放组件配置。
- warehouse 存放分层建表和加工 SQL，scripts 存放运行脚本，tests 存放验收用例。
- E:/CPW-Docker-Data 下的 mysql、hadoop、hive、hbase、kafka、flink、logs、backups 为本机持久化目录。实际挂载在添加服务时配置。
- 原始数据保留在项目根目录的 01-数据 下。模型训练环境继续独立使用。

## 端口计划

以下宿主机端口只计划绑定 127.0.0.1。模板尚未发布任何端口，启动组件前需复查占用情况。容器之间使用服务名和内部端口。Kafka 另设容器内监听器。

| 组件 | 本机端口 | 容器端口 |
|---|---:|---:|
| MySQL | 13306 | 3306 |
| HDFS NameNode UI | 19870 | 9870 |
| YARN UI | 18088 | 8088 |
| HiveServer2 | 11000 | 10000 |
| Spark UI | 14040 | 4040 |
| HBase Master UI | 26010 | 16010 |
| Kafka | 19092 | 9092 |
| Flink UI | 18081 | 8081 |

## 检查

在本目录用 PowerShell 执行以下命令核对配置和网络。真实密码应保存在本地忽略的文件中。

    docker compose --env-file .env.example -f docker-compose.yml config --quiet
    docker network inspect cpw-network
