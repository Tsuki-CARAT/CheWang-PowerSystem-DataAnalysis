# 第 11 步 · Kafka → Flink → MySQL 验收

本机 [Flink 控制台](http://127.0.0.1:18081/) 使用 1.20.2、Java 17、Kafka SQL 连接器 3.3.0-1.20 和 MySQL Connector/J 8.4。单个 JobManager、单个 TaskManager、2 个槽，作业并行度 1。数据来自课程 15 分钟 ODS 的 10 秒节拍回放，source_mode 为 ods_replay。实测覆盖 2026 年 9 月 7 日 slot 69、70。生产者已结束，空闲超过 8 秒显示 stale 是预期行为。未接前端、FastAPI 或生产采集。

## 两个相邻窗口的结果

| 上海时间 | 负荷 kW | 车流 | 充电车辆 | 报送桩数 | 缺网 | 缺网率 | 过载 | 缺测告警 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 17:00–17:15 | 174,246 | 362,296 | 14,495 | 45,481 | 892 | 17.84% | 994 | 1 |
| 17:15–17:30 | 194,712.4 | 386,919 | 15,792 | 45,564 | 871 | 17.42% | 1,043 | 1 |

[验收 JSON](acceptance.json) 记录两个窗口的 10,000 个键。comparison_rows 的列依次为 slot、行数、节拍错误数、compared 中各列的错误数，13 项错误计数全部为 0。容差为 0.000001，NULL 与 0 分开验证。独立功率与车流分别对照 ads_grid_15min.charge_load、veh、chg_veh（离线 dws_source 口径），不用缺桩后为空的 aligned_kw。在线桩数按有桩侧报文的各桩型 pile_total 汇总，未据此判断单台设备连通性。

[作业源码](CpwJob.java) 从 cpw-power、cpw-vehicle、cpw-pile 读取事件。按 event_ts 毫秒向下取整到 900 秒窗口，左闭右开，按网格维护累加器。网侧取均值，车辆取和，SOC 按有效车流加权，桩分型先取均值再加总。基于 ads_grid_heatmap 的 9 月 7 日静态容量维度补齐 5,000 个有桩格。无上报留空，缺网率分母为 5,000。每个网格按流、桩型、窗口内秒去重，适用课程整秒节拍。负功率与桩数不平衡保留并打标。窗口内至少一条有效数据才能注册计时器，全部断流时保留最后一帧。

水位线为最大事件时间减 30 秒，空闲分区 45 秒退出最小值计算。回放结束后向 9 个输入分区写 control=watermark 的控制消息，不参与数值聚合。脚本及作业使用该扩展，其他消费者也需过滤控制消息。[断流证据](outage.json) 数组依次为状态、处理更新时间、最近处理事件时间、迟到数、窗口数、网格记录数、最近落表时间。实测 Kafka 停止 10 秒后转 stale，数据未变。重启并恢复发送后回到 running。控制时间为窗口末尾加 29 秒时未结算，加 31 秒后完成。重复发送同一采样未增加网侧节拍数，迟到的两条旧事件被拒绝。心跳按真正消费新采样及完成窗口更新。10 秒批量节拍比 8 秒超时长，若真实按批回放，批次间可能短暂显示 stale。未用定时器虚构新数据。

## 告警和重复消费

- R-OVERLOAD 固定为单格功率除额定容量严格大于 5%。首版发生 1 条边界浮点误报，现按 9 位小数稳定均值再比较。网格 95_153 的历史误报已置 active=0，并向 cpw-alert 发送相同键的修正事件。
- R-CITY-PEAK 默认阈值 230,000 kW，两个窗口均未命中。R-MISSING 默认 5%，两个窗口均命中。测试事务中全市阈值改为 180,000 和 174,246 后均只命中第二个窗口，缺测率阈值改为 18% 与 17.5% 时分别命中 0 和 1 个窗口。已回滚并确认原配置。p0 修改请求被拒绝。规则编号采用任务书的连字符拼写。
- MySQL 结果按主键更新，告警确认字段 ack_by、ack_at 保留。业务读取 rt_active_alert 或筛选 active=1。cpw-window-agg 用 grid_id 与 window_start 组合键，cpw-alert 用 alert_id。Kafka 输出为至少一次投递，数据库与 Kafka 不具备跨系统原子提交。旧作业重放后累计窗口消息 15,000 条，按键取最新为 10,000 个。告警消息 3,036 条，按键取最新且排除 active=0 后为 2,039 个，与 MySQL 一致。未带 active 的告警按有效处理。p1 配置重算只更新 MySQL，历史 Kafka 消息不会被改写。页面以 MySQL 为准。
- 首次作业默认内存检查点限制为 5 MiB，实际状态约 11 MB，导致重启。修正版将检查点存入两个容器共享的 cpw_flink_checkpoints 卷，周期 15 秒，验收时成功 17 次、失败 0 次。该卷用于运行中故障恢复，没有配置 JobManager 高可用。手工取消并重提时要规划保存点或从完整窗口重新回放，仅靠已提交的 Kafka 偏移无法找回未完成的聚合状态。

## 本机操作

使用项目 implementation/data-platform/flink 目录下的 PowerShell。部署需要已运行的项目 Kafka、MySQL 和已同步的历史表、Java 17 或兼容 JDK、前一步的 Kafka 虚拟环境。连接器和编译缓存由脚本准备。首次部署运行以下命令。已在运行时不必再次提交。

```powershell
./deploy.ps1
./sql.ps1
./sql.ps1 rules.sql
./run.ps1 -Earliest
```

正常提交 ./run.ps1 使用已提交的组偏移，无记录时从最早保留位置开始。-Earliest 将从 Kafka 当前保留起点读取，若原始消息已过期，应使用新时段回放。不要在同一运行作业重复回放已被水位线关闭的窗口。手动测试请按时间递增，示例选择下一个新时段，以下命令会实际写入数据。

```powershell
../kafka/.venv/Scripts/python.exe -X utf8 ../../../realtime/gen_10s_stream.py --slots 71 --only all --interval 10 --pile-include-zero --rate 0
if ($LASTEXITCODE -eq 0) { ../kafka/.venv/Scripts/python.exe control.py 71 }
./sql.ps1 checks.sql
```

[断流测试](outage.py) 仅适用仅有 slot 69 完成的新测试环境，会短暂停止并恢复 cpw-kafka，不用于日常查看。[验收脚本](audit.py) 依赖本次窗口和仍在保留期内的 Kafka 记录，包含回滚测试和旧误报修正。查询无需运行测试，直接执行 ./sql.ps1 checks.sql 或在 cpw_app 中运行以下 SQL。

```sql
SELECT * FROM rt_status;
SELECT * FROM rt_window_compare ORDER BY window_start DESC LIMIT 2;
SELECT * FROM rt_active_alert ORDER BY window_start DESC LIMIT 20;
SELECT * FROM rt_grid_compare WHERE grid_id='100_119' ORDER BY window_start;
SELECT * FROM rt_rule_config;
```

后端修改阈值时，在同一事务中执行 CALL cpw_set_p1('R-MISSING',0.05) 或 CALL cpw_set_p1('R-CITY-PEAK',230000)，成功后提交，失败回滚。[表与对照视图](schema.sql) 和 [规则过程](rules.sql) 可供接口开发参考。