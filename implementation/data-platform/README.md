# 本机数据平台当前入口

Compose 项目为 cpw-data-platform，使用 cpw-network。历史初始规划已保留为 [原始计划](README-initial-plan.md)，其中服务为空与规划端口仅代表初始阶段。

当前已搭建单节点 Hadoop/Hive、Spark、MySQL、HBase、Kafka、Flink，历史 ODS/DWD/DWS/ADS 七日已加工，MySQL/HBase 已交付并有专项验收。本机教学部署不具备高可用保障。

## 数据与验收

- [DWD 七日](warehouse/DWD核验报告.md)、[DWS 七日](warehouse/DWS核验报告.md)、[ADS](warehouse/ADS核验报告.md)
- [MySQL 交付](spark/MySQL-delivery.md)、[HBase 访问与 RowKey](hbase/README.md)
- [Kafka/Flink](flink/README.md)、[P3 联调](../history-api/P3-integration.md)
- [正式预测 ADS](warehouse/Forecast-ADS.md)、[统一接口与负责人交接](../history-api/17.6-统一预测接口与负责人交接.md)
- [完成和待办](../../outputs/你负责部分的完成与待办-17.6.md)

## 本机入口

| 组件 | 宿主机入口 | 用途 |
|---|---|---|
| MySQL | 127.0.0.1:13306 | cpw_app，使用受控凭据 |
| HiveServer2 | 127.0.0.1:11000 → 容器10000 | Hive 客户端，不能连接本机其他软件占用的10000 |
| HBase 管理页 | 127.0.0.1:16010、16030 | 管理页，业务使用 Docker 内 HBase 客户端，未提供外部 Thrift/REST |
| Kafka | 127.0.0.1:19092 | ODS 10秒确定性回放 |
| Flink 控制台 | 127.0.0.1:18081 | 作业监测 |
| 数据 API | 127.0.0.1:8320/docs | 历史、实时、预测统一文档 |
| 独立联调前端 | 127.0.0.1:8197 | 三类数据页面，问数仍为预览 |

查询账户权限和跨机访问需要单独落实，不交付写入账户或 secrets 文件。当前不支持其他电脑直接使用本机回环地址。各子目录说明若写未接前端，属于其初次交付记录，后续接口状态以上方 17.6 交接为准。

## 尚需收尾

预测不同版本的受控更新、分层重跑覆盖、Agent 四源真实联合验收和最终交付发布仍待完成。现有原始源数据容量/画像差异已记录，不能把 DIM 的 SOURCE_DIFFERENCES 写成无差异。恢复和重跑前先确认分区、版本和对下游的影响，本轮未自动重跑或重置任何平台。模型训练环境保持独立。

## 17.10 与最终交付状态（2026-12-29）

- 17.10 已在隔离路径完成 ODS/DIM 核验、DWD/DWS 重跑对账、ADS 七日对账及不完整快照晋级拒绝测试。隔离验收不改正式 Hive 分区。
- 数据模型交付包在 outputs/最终交付-数据与模型。总指南、接口字典、模型 ZIP、原始数据 ZIP 及 SHA-256 清单均单独提供。
- 本机 14 个 cpw 容器报告 healthy；统一网关对 19 个 GET 端点本次烟测均返回 200。PATCH 写路径没有被烟测触发。
- 智能问数正式 Agent 四源接入、前端负责人补丁提交/合并和生产分支复测、正式 Hive/Spark 跨版本发布，仍是独立后续事项。

## 阶段 7 本机实时链路增量

阶段 7 已在本机启动 Kafka 和 Flink，并使用真实课程 ODS 的 2026-09-07 slot71/72 连续回放。CPW-P3-15min 当前运行，两个窗口均完成 5,000 网格逐项核对，MySQL实时接口读取slot72并在回放结束后准确标记 stale。此前段落的“Agent 四源真实联合验收仍待完成”是交付时历史记录，当前状态以 `preparation/agent/STAGE-05.md`、`STAGE-06.md` 和 `STAGE-07.md` 为准。Docker Desktop仍保持10GB，没有执行完整数仓重跑或远端生产发布。
