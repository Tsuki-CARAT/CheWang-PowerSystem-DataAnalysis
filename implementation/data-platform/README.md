# 本机数据平台当前入口

Compose 项目为 cpw-data-platform，使用 cpw-network。历史初始规划已保留为 [原始计划](README-initial-plan.md)，其中服务为空与规划端口仅代表初始阶段。

当前已搭建单节点 Hadoop/Hive、Spark、MySQL、HBase、Kafka、Flink，历史 ODS/DWD/DWS/ADS 七日已加工，MySQL/HBase 已交付并有专项验收。本机教学部署不具备高可用保障。

## 数据与验收

- [DWD 七日](warehouse/DWD核验报告.md)、[DWS 七日](warehouse/DWS核验报告.md)、[ADS](warehouse/ADS核验报告.md)
- [MySQL 交付](spark/MySQL-delivery.md)、[HBase 访问与 RowKey](hbase/README.md)
- [Kafka/Flink](flink/README.md)、[P3 联调](../history-api/P3-integration.md)
- [正式预测 ADS](warehouse/Forecast-ADS.md)、[统一接口与负责人交接](../history-api/17.6-统一预测接口与负责人交接.md)
- [当前交付与职责](../../delivery/FINAL-DELIVERY.md) · [分层重跑验收](warehouse/17.10-离线数仓分层重跑与一致性验收.md) · [第 17.6 步历史待办](../../outputs/你负责部分的完成与待办-17.6.md)

## 本机入口

| 组件 | 宿主机入口 | 用途 |
|---|---|---|
| MySQL | 127.0.0.1:13306 | cpw_app，使用受控凭据 |
| HiveServer2 | 127.0.0.1:11000 → 容器10000 | Hive 客户端，不能连接本机其他软件占用的10000 |
| HBase | 127.0.0.1:16010、16030 和 18080 | 前两个为管理页，18080 为 REST，供 Agent 进行有界查询 |
| Kafka | 127.0.0.1:19092 | ODS 10秒确定性回放 |
| Flink 控制台 | 127.0.0.1:18081 | 作业监测 |
| 数据 API | 127.0.0.1:8320/docs | 历史、实时、预测统一文档 |
| 正式联调 | 127.0.0.1:8197 | 8320 提供历史、正式实时与预测，8319 提供问数 |
| 隔离演示 | 127.0.0.1:8198/realtime | 8322 单独连接演示实时库，Agent 仍读正式来源 |

## 准备与维护

[Compose 文件](docker-compose.yml)定义容器、挂载与 profiles。参考 [.env.example](.env.example) 确认本机数据根目录、回环地址和端口。在本目录用 `docker compose --profile spark --profile hbase --profile kafka --profile flink config --services` 检查服务清单。需要先在本机准备 secrets、JDBC 驱动、Java 17 和自建镜像，参见 [Hive Dockerfile](hive/Dockerfile)、[HBase](hbase/README.md)、[Kafka](kafka/README.md)、[Flink](flink/README.md)。已有集群日常启动由运行工作树中的 `启动课设.cmd` 负责。勿重新格式化 NameNode 或删除现有卷。

`cpw_app` 供正式服务使用。最新[快照清单](../../delivery/results-20261230.json)覆盖 slot69–73，最后窗口为 18:00–18:15。恢复工具固定指向 `cpw-mysql` 中的 `cpw_app`，新备份必须显式加 `--latest`。只在新空库按[交付指南第 3 节](../../delivery/FINAL-DELIVERY.md)执行导入。问数侧的 `cpw_agent_ads` 由正式 ADS 快照提供，需单独准备。HBase 的 RowKey 查询与 HiveServer2 快照读取已有[核验记录](../../delivery/智能问数数据来源核验.md)。

`cpw_demo` 使用独立账号、主题、作业和检查点，循环 slot69–73。两种演示共用容器及 8198 入口，切换时会替换演示作业。`CPW-P3-15min` 属于正式链路，`CPW-DEMO-15min` 属于演示链路。Flink 作业存活和生产者在发送是两项独立检查，见[断流排查](../../本机联调.md)。

## 验收范围

- 17.10 在隔离路径完成 ODS/DIM 核验、DWD/DWS 重跑对账、ADS 七日对账及不完整快照拒绝晋级。原始容量和画像存在已记录差异。
- [阶段 7](../../preparation/agent/STAGE-07.md)记录 slot71、72 的完整处理。slot73 的补齐见[修复记录](../../work/cpw-repair-20260907-73-e8da31b65e.json)。历史报告中的窗口和端口只适用于各自阶段。
- 仍待当前整合版真实停流和恢复验证。正式 Hive/Spark 跨版本发布、生产级 Hive 权限隔离和换机演练尚未完成。
