# 阶段 7 · 全系统验收与本机运行结果

> 2026-12-30 更新。slot73 已从真实 ODS 独立恢复并通过验收，slot71、72、73 均已完成。下方原始记录反映恢复前的情况。

## slot73 恢复验收

恢复前核实原消费组 9 个分区均已到末端，检查点卷为空，目标窗口、网格与告警均未写入。独立 Kafka 主题收到车侧 428,490、网侧 372,060、桩侧 4,402,080 条记录，全部确认。[有界恢复作业](../../implementation/data-platform/flink/RecoverWindow.java) 只读取清单指定的分区范围，输入结束后由 Flink 自动关闭窗口。作业已正常结束，无需重复提交。

2026-09-07 18:00–18:15 全市负荷 170,906 kW，车流 333,959，充电车辆 13,862，缺网 866 格。过载告警 910 条，缺测告警 1 条。三个窗口各 5,000 格，节拍检查及 13 项逐格对账均为 0 差异，原窗口更新时间不变。回放结束后新鲜度会回到 stale。

## 以下为原验收和中断时的历史记录

阶段 7 已在本机完成 Kafka → Flink → MySQL 的真实有限 ODS 回放验收。Docker Desktop 保持 10GB，没有调整资源上限。

## 本轮执行

1. 只启动 Kafka，核实健康状态、19092端口和五个登记主题。
2. 启动 Flink JobManager 和 TaskManager，验证一个 TaskManager、两个可用槽位。
3. 使用项目安装的 JDK 17 编译并提交 `CPW-P3-15min`，使用正常提交偏移模式，没有使用 `-Earliest`。
4. 从真实 `01-数据/ods` 发送 2026-09-07 slot71 与 slot72 的车、网、桩三侧数据。发送器各自确认全部消息。
5. 为两个窗口分别发送显式水位线控制消息，等待 Flink 关闭窗口并落 MySQL。
6. 按 `grid_id` 与日期/时段逐项和 `ads_grid_15min` 对账，数值容差为 1e-6，NULL 与数值零分别处理。
7. 检查告警、消费偏移、API provenance、容器健康、内存和前序阶段回归。

## 实测结果

- slot71 发送 5,230,350 条，全部确认，耗时约273秒。
- slot72 发送 5,216,850 条，全部确认，耗时约276秒。
- 两个窗口各写入5,000个网格，核心业务列和缺测标记对账不一致数均为0。
- slot71全市负荷196,728.4 kW，离线差值约2.9e-10 kW，缺网889格。
- slot72全市负荷204,550.6 kW，离线差值约4.4e-10 kW，缺网880格。
- 告警来自真实规则执行。slot71有1条 R-MISSING 和1,095条 R-OVERLOAD，slot72有1条 R-MISSING 和1,122条 R-OVERLOAD。两个窗口的 R-CITY-PEAK 均未命中。
- 最后核验时 Kafka 消费组各分区 lag 为0，Flink作业继续运行，MySQL实时API返回slot72、来源为 `ods_replay`、`placeholder=false`。
- 有限课程数据结束后 API 正确报告 `stale`。没有伪造持续心跳或新实时值。

原始验收记录已归档至项目同级目录 `电力课设-清理备份-20261230/已移出/work/stage7-acceptance.json`。

## 资源与运行限制

最终检查时 Docker 内存为10,428,301,312字节。TaskManager约1.53GiB、JobManager约419MiB、Kafka约598MiB、MySQL约710MiB，所有12个项目容器健康，没有观察到 OOM 或 fatal 错误。当时 Flink 作业和 Kafka 仍在运行。

第一次编译时主机 `javac` 指向 Java 8，因不支持 `--release` 失败。切换到本机已有 JDK 17 后编译和提交成功。启动阶段记录到一次 Kafka coordinator rediscovery 警告，Flink恢复后完成两个窗口且 lag归零。

## slot73 中断后的恢复审计

- Kafka当前运行，Flink JobManager与TaskManager已停止。Docker Desktop内存仍为10,428,301,312字节。Kafka数据卷和Flink checkpoint卷都保留，未清空主题、重置消费组或删除卷。
- `cpw-p3-v1`没有活动成员。车、网、桩输入topic的每个分区 `CURRENT-OFFSET == LOG-END-OFFSET`，所有分区lag为0。这只表示该消费组已读到目前Kafka末端，不能证明slot73完整或已落库。
- 只读检查 `cpw-data-platform_cpw_flink_checkpoints` 后，作业目录 `cpw/bdccc7e3640ecf3851863dcb7c40c3e5` 下 `shared` 与 `taskowned` 均为空，没有可恢复的完整检查点元数据。
- 当时各输入主题分区末端偏移之和为 `cpw-vehicle` 1,223,205、`cpw-power` 1,026,042、`cpw-pile` 12,186,654。末端车侧样本带有slot73时段内的真实 `event_ts`，可确认slot73确有部分输入。此前slot71/72已分别完整验收，slot73尚无完整MySQL窗口。
- 因为Kafka组偏移在末端且无Flink状态，直接重启现有组会跳过已消费的slot73部分，无法补全聚合；`-Earliest`则会重读保留的旧数据并可能造成已关闭窗口的重复处理。两种方式都不能作为恢复动作。
- 中断当晚暂缓补回 slot73。当晚不启动Flink，不重发slot73，也不重置消费偏移。Kafka topic、消费组偏移和持久卷均保留原状。
- 当晚阶段7的通过范围只包括完整的slot71与slot72。slot73记录为中断且未验收，不计入窗口数量、数据正确性或实时新鲜度结论。实时API继续显示slot72及 `stale`，这是有限课程回放结束后的真实状态。

中断时的审计详情保存在上述归档记录中。

本次是有限课程 ODS 回放，不是持续现场采集。Hive/HBase仍使用共同的MySQL ADS教学快照。Kafka/Flink单节点配置没有高可用承诺。
