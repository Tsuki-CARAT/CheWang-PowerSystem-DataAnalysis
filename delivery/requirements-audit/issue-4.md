TSUKI-PIPELINE-001 · 完成离线数仓与 Kafka/Flink 实时链路
https://github.com/Tsuki-CARAT/CheWang-PowerSystem-DataAnalysis/issues/4
状态 OPEN
# TSUKI-PIPELINE-001

## 目标与责任边界
把任务书中的离线数仓和 P3 Kafka/Flink 实时数据链路做成可重复运行、可审计和可验证的工程任务。本 Issue 负责 ODS→DWD→DWS→ADS 的数据加工以及实时流生成、聚合、告警和落表。TSUKI-MODEL-001（Issue #1）继续负责 82 通道训练样本、P4 模型训练/评估/推理及预测 ADS。dashboard Issue #3 负责页面展示，Tina 的 Issue #2 负责 Agent 查询路由和数据源 adapters。

## 必做范围

### A. 离线数仓
1. ODS 按 `dt` 分区，原样保留给定车/桩/网 15 分钟数据；DIM 读取网格、桩、站和街道信息，核对 28,110 网格、56,708 桩、11,401 站等维度规模。
2. DWD 时间键统一到每日 96 个 slot，slot k 对应 `(k-1)*15 min` 起点。车侧以 `start_time_15min + grid_id + vehicle_type` 去重；桩侧和网侧按 `grid_id + slot` 去重。
3. 车侧按主键去重（任务书基准 2,079 行）、过滤无效网格（基准 14,457 行）；负功率（基准 59 行）、负负荷（基准 23 行）和约 0.15% 功率放大异常保留原值、打 dirty 标志、提供定位清单，禁止静默删除或把异常改 0。
4. 桩侧 55 列宽表转 12 桩型长表；验证 `pile_total = pile_occupied + pile_free`。网侧/车侧/桩侧以有桩网格·slot 对齐，未匹配保留 NULL 与缺测标记。网侧负荷与桩侧功率按 0.5kW 容差对账，差异可定位到 key/source。
5. DWS 生成 5,000 有桩网格 × 96 slot × 7 天完整骨架，缺测用 `missing_15min` 表示。无桩网格不进入面板，定义值 0 与缺失值不得混淆。
6. ADS 至少覆盖 KPI、区排名、街道日汇总/96 点序列、供需匹配/扩容候选、热力快照/分时、预测评估接入。Spark JDBC 写 MySQL 幂等，街道曲线与网格快照按约定导出 HBase。每一层单向依赖，可单独重跑并核对行数、主键和分区。

### B. P3 实时流
1. 实现并说明 `realtime/gen_10s_stream.py`，从 `01-数据/ods/` 的 15 分钟源按节拍展开车、网、桩三侧事件。默认每 10 秒一条节拍、每个 15 分钟窗口 90 个节拍，保留 `--interval`、`--dt`、`--slots`、`--only` 等任务书指定选择能力。生成规则须与 15 分钟离线口径一致，不能使用随机数。
2. Kafka 主题使用 `cpw-vehicle`、`cpw-power`、`cpw-pile`，长表聚合输出 `cpw-window-agg`，告警输出 `cpw-alert`。记录 schema、key、时间单位、生产/消费配置和重放方法。
3. Flink 使用事件时间和 30 秒 watermark，按 grid_id 做固定不重叠 15 分钟 TUMBLE。`charge_load/station_load/pv_gen` 取窗口 AVG，车辆 `num_vehicle/num_vehicle_c` SUM，`avg_soc` 按车辆数加权，桩侧 12 类型按约定汇总或透传。水位线超过窗口结束后输出，回放最后窗口可通过哨兵事件关闭。无消息的有桩网格要标缺测。
4. 输出 `rt_grid_15min`，主键 `grid_id + window_start` 幂等覆盖，并写 `rt_alert`。实时和离线同窗口的 `charge_load`、`veh`、`chg_veh` 可并排核对。必须保留窗口起止和最后更新时间。
5. R-OVERLOAD 为 p0 固定规则，单网格负载率 > 5%；R-CITY-PEAK 为 p1、全市窗口负荷 > 230,000 kW；R-MISSING 为 p1、窗口有桩网格缺测率 > 5%，slot 69–80 故障窗口应命中。p1 阈值在 `rt_rule_config` 可调并重算告警，p0 不可调。
6. 运行状态按 last_update 判定，≤8 秒为运行，超过 8 秒 stale，保留最后值但明确过期。停止 Kafka 后下游新值必须停止，表现为 stale/等待，不得由前端计时器生成新数据。

## 交付物
- 离线 DDL/建表与分层 SQL 或可执行作业，字段映射、分区、主键、重跑/幂等说明。
- `realtime/` 生成器、Kafka topic/schema 示例、Flink SQL 或作业代码、规则配置与落表 DDL。
- `.env.example` 和部署/本地回放说明，不得提交真实密钥。
- 数据质量、行数、对账、窗口、告警和断流自动测试，以及一份脱敏运行报告。
- 更新现有 API/OpenAPI 字段和 README，并与 Agent、仪表盘使用的 realtime/offline API 契约保持一致。

## 完成定义
- 车/桩/网数据可从给定 ODS 复算为正确 DWD/DWS，分区重跑不产生重复，NULL、0、dirty、missing 语义稳定。
- 实时 generator → Kafka → Flink → rt_grid_15min/rt_alert 链路可按文档复现，实时/离线口径相同。
- 规则配置、告警状态、窗口 freshness 和断流状态由后端数据产生并可查询。
- 关键输出能够追溯来源文件/表、分区、变换规则和运行版本。

## 验收标准
1. 对 7 天分区逐日运行并报告行数。车侧重复、坏 grid_id、脏值计数与任务书基准一致，若受源文件实际差异影响，必须附可复现 SQL/命令、原始 key 清单和解释，不得无说明改基准。
2. 桩侧宽转长每个输入 grid/slot 的类型行数符合 12 类契约；`pile_total=occupied+free` 违规为 0 或全部进入 dirty 清单。DWS 骨架恰覆盖 5,000×96×7 个键，重复键为 0，无桩网格不混入。
3. 网/桩对账误差绝对值≤0.5kW 的格点统计可复算；所有超差项能按 grid/date/slot 查看，NULL/missing 不参与误判为零的对账。
4. 用固定日期、slot 和 interval 的 generator 回放可重复得到相同消息值/顺序；验证三 topic 字段、key 和时间戳单位。随机检查至少 20 个 grid/slot，实时聚合按 AVG/SUM/加权平均与离线结果一致，误差仅允许由明示的输入精度产生。
5. 测试水位线 30 秒、15 分钟窗口边界、晚到/缺失消息和最后窗口哨兵。相邻窗口不得重叠或漏接，重复消费不能产生重复落表主键。
6. 规则 fixture 分别验证 5% p0 过载、230,000kW p1 峰值、5% p1 缺测阈值以及 slot 69–80 必触发缺测。调整 p1 阈值后命中集合按数据变化，p0 修改请求被拒绝或忽略并有测试。
7. 关闭 Kafka 后停止新窗口写入，8 秒后状态转 stale，最近值带 last_update 保留；恢复消息后 freshness 正常更新。不能通过浏览器刷新伪造在线状态。
8. 同一分区连续执行两次，ODS/DWD/DWS/ADS 目标主键不重复，结果一致；失败重跑有记录。随机抽查 3 个页面指标能追到来源表、分区和口径。
9. `pytest`/SQL 质量测试全绿，README 提供一条可复制运行的本地/集成回放流程和预期结果。没有真实集群凭据时，集成用 fixture 必须标注，不能宣称真实集群已联通。

## 参考边界
本 Issue 落实任务书第二部分第六节离线数仓、第四节 P3 实时流、第五节部分预警数据支撑及第七节数据真实/断流反向验证，并覆盖扩展要求中实时大屏的数据接口基础。P4 模型指标与训练器由 Issue #1 负责，P1/P2/P3/P4 可视化由 Issue #3 负责，问数多 Agent 由 Issue #2 负责。


## 数据来源语义与防误标
任务书指定的 10 秒车/网/桩流来自 `gen_10s_stream.py` 对课程 ODS 15 分钟真实源数据的确定性展开。因此本链路实现为 Kafka + Flink 上的 ODS 派生回放/演示流，不得描述成已经接入生产现场实时采集。API/状态中需提供明确的 `source_mode`（例如 `ods_replay`、`production_live`、`fixture`），并透传到消费端。fixture 只用于测试。回放消息按任务书口径生成，不得用随机数伪造；告警/窗口与离线基准可复算。
