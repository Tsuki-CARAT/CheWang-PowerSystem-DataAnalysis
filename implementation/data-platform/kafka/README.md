# 第 10 步 · Kafka 部署与回放验收

本机使用 apache/kafka:3.9.1 单节点 KRaft，独立于 HBase 的 ZooKeeper。三分区、单副本、持久卷 cpw-data-platform_cpw_kafka_data。未提供高可用。容器限 3 CPU、1700 MiB，堆上限 768 MiB。主机只监听 127.0.0.1:19092，cpw-network 内使用 kafka:9092，明文连接仅限本机教学环境。项目现有 SQL 参考 Flink 1.20，后续应选该版本匹配的 Kafka SQL 连接器。此次只验证 Kafka 端协议和客户端，尚未运行 Flink。

## 实收验收记录

真实来源为课程包 01-数据/ods，回放方式 ods_replay。对 2026-09-07 slot 69 的 15 分钟记录加速展开，每个有效键 90 个事件，事件时间从上海时间 17:00:00 到 17:14:50，间隔 10 秒。生产者发送与确认各 5,211,360 条，独立消费者按读写前后的分区偏移区间消费同样数量。未持续运行生产者。所有主题使用 LogAppendTime 记录入库时刻以支持历史回放留存。事件窗口应读取 JSON 中的 event_ts（Unix 毫秒），不得使用入库时间替代。保留策略为 24 小时或每分区 512 MiB，按日志段清理，旧偏移可能过期。

| Topic | 记录数 | 用途 |
|---|---:|---|
| cpw-vehicle | 447,120 | 4,968 个上报网格，6 类车辆合并，选中范围去掉 9 条重复记录 |
| cpw-power | 369,720 | 4,108 个上报网格，3 项功率每个节拍保持不变 |
| cpw-pile | 4,394,520 | 4,069 个上报网格，每格每拍 12 个桩型，含全零桩型 |
| cpw-window-agg | 0 | 留给 Flink 聚合 |
| cpw-alert | 0 | 留给 Flink 告警 |

输入 key 为 UTF-8 grid_id，消息体为 JSON，均含 grid_id、source_mode 和 event_ts。车辆字段为 vehicle_type、num_vehicle、num_vehicle_c、avg_soc。车流与充电车按 90 等分，SOC 按有效车辆数加权。网侧包含 charge_load、station_load、pv_gen（kW）。桩侧包含 pile_type、pile_total、pile_occupied、pile_free、pile_power 和 swap_orders，后者在不同桩型间重复，不能直接累加。窗口内桩型快照可取末值。字段示例、偏移、分区摘要见 [验收文件](verification.json)。

对照 Hive cpw_dws.dws_source 和 dws_panel。全部 5,000 个有桩网格核对了各侧是否缺报，三侧齐全 3,966 个，缺网 892、缺桩 931、缺车 32，缺测允许重叠。独立网侧功率合计 174,246 kW，桩侧对齐后 168,402.8 kW，差异来自桩侧无上报时对齐值为 NULL。对每个上报键检验节拍、稳定值、分区及字段。车流和充电车复算为每拍值乘 90，功率取恒定采样值，SOC 为相同的加权值，桩指标按 12 型汇总。浮点绝对容差 1e-7、相对容差 1e-10。检验未把缺报补为零。[抽查 30 个网格](grid_checks.csv) 以固定种子从三侧齐全的网格中选择。

[重复生成核验](repeat.json) 使用真实消费的键与分区映射，在本地逐条重新生成，分区内按顺序计算 key 和原始消息内容的摘要，与 9 个实收输入分区一致。该测试未再次写入。生产者幂等仅覆盖客户端重试，单独重新执行会向主题追加另一轮事件。启动下一阶段时应限定消费范围或使用新偏移，避免历史批次重复进入同一逻辑窗口。

## 复跑

在 implementation/data-platform/kafka 目录使用 PowerShell。首次执行 deploy.ps1 会启动独立 Kafka 并建立本目录 .venv，使用 confluent-kafka 2.10.1。已有主题会保留。完整验收要求没有同时写入这些主题的其他生产者，需现有 Hive 已运行。以下命令中的 verify.py 会追加一个完整测试时段。

```powershell
./deploy.ps1
./.venv/Scripts/python.exe -X utf8 test_replay.py -v
./.venv/Scripts/python.exe -X utf8 reference.py
./.venv/Scripts/python.exe -X utf8 verify.py
./.venv/Scripts/python.exe -X utf8 repeat.py
```

已有数据仍在保留期内时可执行 `./.venv/Scripts/python.exe -X utf8 verify.py --check-only`，按 offsets.json 复核已有批次。reference.local.json 为临时对账数据，缺失时先运行 reference.py。单元测试使用本地小样本和模拟发送端检查去重、节拍、非法参数和确认失败，独立于上述真实收发验收。

只发送车网数据并按实际 10 秒节拍运行可使用下列命令。添加 --dry-run 可只打印样例。现阶段不要同时运行多个生产者。

```powershell
./.venv/Scripts/python.exe -X utf8 ../../../realtime/gen_10s_stream.py --dt 20260907 --slots 69 --only vehicle,power --realtime --bootstrap 127.0.0.1:19092
```

[生成器](../../../realtime/gen_10s_stream.py) 支持直接日期目录和重复日期目录，采用课程网格维表过滤与 DWD 同键车侧去重。默认跳过全零桩型，本次验收显式使用 --pile-include-zero。窗口末尾哨兵、30 秒水位线、告警和断流联调留给 Flink 阶段。