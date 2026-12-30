# 阶段 5 · Hive、HBase 与多源问答验收

本阶段把 HiveServer2 与 HBase REST 接入正式问数路径，并完成单源、跨源和四源联合验收。实现严格复用真实本机服务，不生成替代业务数据。

## 已交付

- `hive_engine.py` 通过 HiveServer2 Thrift 直连 `cpw_agent_ads`，只允许六张登记表、单日分区、登记字段和最多 500 行。
- `hive_stage5_snapshot.py` 从 MySQL ADS TLS 只读一致性事务导出七日六表 ORC，发布到隔离 Hive 数据库。快照 ID 和每个分区摘要保存在 `work/stage5-hive-snapshot/manifest.json`。
- `source_agents.py` 提供 Hive 单值、区/街道排名、96 点曲线、网格全天指标和 HBase 街道曲线、日快照、网格快照。
- `source_execution.py` 把每个来源锁定为一个 `read` 步骤，最后用 `answer.merge` 合并。模型只能选择已登记来源和顺序，不能产生 SQL、URL 或自由工具参数。
- Hive/HBase 对账只允许同日、同范围、同指标、同时段精确键对齐。NULL 缺测和数值差值分别统计。
- 共同日期在多源子问题中显式传播。`预测 v5` 只计一个 forecast 来源。

## 真实验收

在 Docker 服务健康且 8319 使用当前源码时运行：

```powershell
preparation/agent/.venv/Scripts/python.exe -B -X utf8 preparation/agent/check_stage05.py
```

报告写入 `work/stage5-acceptance.json`。本机最近一次验收通过了 Hive 全市指标、Hive/HBase 桃浦镇 96 点曲线、96 点逐键对账、Hive/HBase/实时/预测四源联合、历史范围空结果、未知网格空结果、SQL 注入拒绝和异口径差值拒绝。真实 DeepSeek 规划也已实测，模型名和步骤事件保留在 trace 中。

## 来源边界

Hive 与 HBase 都来自同一份 MySQL ADS 教学快照，数据一致不能作为两个独立上游的独立性证明。快照不是 ODS、DWD、DWS 全量重建。Kafka 和 Flink 在本机没有启动，实时来源是 8320 保存的课程 ODS 回放末帧，断流时准确标记 `stale`。

Hive 本机教学部署使用认证 NONE 的 loopback HiveServer2。代码只执行固定业务读取，不能宣称已完成生产级数据库 RBAC。HBase 业务读取使用 REST RowKey Get 和有界 Scanner，不使用自由 SQL。

## 运行资源与安全

Docker 可用内存保持 10GB，阶段 5 没有修改资源配置。代码不打印、上传或展示 API Key。服务重启会清空内存会话和运行记录，浏览器历史仍可能保留旧回答，验收时新建会话。

## 交付接口

- Agent OpenAPI：[http://127.0.0.1:8319/docs](http://127.0.0.1:8319/docs)
- 运行 `check_stage05.py` 可重新生成阶段 5 验收报告。
- Hive 快照清单：[work/stage5-hive-snapshot/manifest.json](../../work/stage5-hive-snapshot/manifest.json)
