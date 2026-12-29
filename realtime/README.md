# realtime · Flink 10 秒实时流（由 15 分钟明细按需生成）

本目录**不预存秒级数据文件**。`gen_10s_stream.py` 读取 `../01-数据/ods/` 的 15 分钟明细作为原始数据源，按时钟节拍实时展开为 **10 秒** 消息并写入 Kafka，覆盖车侧、网侧、桩侧三条流。
默认 10 秒（每 15 分钟 90 个节拍）；`--interval` 可调整节拍长度（须整除 900，如 5 / 15 / 30 / 60 秒）。7 天 10 秒全量约 18 亿条，因此按需实时生成、不随包分发。

本机第 10 步已完成 [Kafka 部署与实收核验](../implementation/data-platform/kafka/README.md)。主机连接 127.0.0.1:19092，容器内使用 kafka:9092。生成器使用 source_mode=ods_replay 标明课程数据回放，默认端口可由 CPW_KAFKA 或 --bootstrap 覆盖。事件时间取消息体 event_ts，Broker 时间为入库时间。现有 Flink SQL 属于参考文件，投用前应核对地址、水位线和连接器。10 秒节拍对应每时段 90 次。

## 文件清单

| 文件 | 说明 |
|---|---|
| `gen_10s_stream.py` | 10 秒流生成器：读 15 分钟 ODS → 展开 → 写 Kafka（支持 --dry-run 离线自检） |
| `flink_10s_aggregation.sql` | Flink SQL 参考：10 秒流 → 15 分钟滚动窗口（AVG / SUM，30 s 水位线） |
| `dim_grid_capacity_20260907.csv.gz` | Flink 维表：grid_id, capacity_kw（28,110 行；来自 ads_grid_heatmap 当日快照） |
| `rt_rule_config.csv` | 告警规则与阈值：R-OVERLOAD（p0，5%，固定）、R-CITY-PEAK（p1，230,000 kW，可调）、R-MISSING（p1，5%，可调）、R-UTIL_LOW（p2，默认关闭） |

## 三条流与消息体（10 秒节拍，event_ts 为节拍起点毫秒时间戳）

| 主题 | 来源文件（`01-数据/ods/`） | 10 秒展开规则 | 消息字段 |
|---|---|---|---|
| `cpw-vehicle` | `vehicle/dt=YYYYMMDD/vehicle_15min.csv` | 6 种车型合并为“全部车型”；`num_vehicle`、`num_vehicle_c` = 15 分钟合计 ÷ 90；`avg_soc` 按车辆数加权 | event_ts, grid_id, vehicle_type, num_vehicle, num_vehicle_c, avg_soc |
| `cpw-power` | `power/dt=YYYYMMDD/power_15min.csv` | `charge_load`、`station_load`、`pv_gen` 在该时段各节拍保持不变（= 15 分钟值） | event_ts, grid_id, charge_load, station_load, pv_gen |
| `cpw-pile` | `pile/dt=YYYYMMDD/charge_15min.csv` | 12 种桩型展开为长表消息，各节拍保持该 15 分钟值；默认跳过全零桩型（`--pile-include-zero` 可全发） | event_ts, grid_id, pile_type, pile_total, pile_occupied, pile_free, pile_power, swap_orders |

```json
// cpw-power
{"event_ts":1788771600000,"grid_id":"100_119","charge_load":22.5,"station_load":2029.86,"pv_gen":0.0}
// cpw-vehicle
{"event_ts":1788771600000,"grid_id":"100_119","vehicle_type":"全部车型","num_vehicle":0.555556,"num_vehicle_c":0.022222,"avg_soc":65.1874}
// cpw-pile
{"event_ts":1788771600000,"grid_id":"100_119","pile_type":"ac","pile_total":5,"pile_occupied":5.0,"pile_free":0.0,"pile_power":22.5,"swap_orders":0}
```

- `event_ts`：节拍起点的毫秒时间戳（Asia/Shanghai）；slot k 的节拍为 `(k−1)×15 分钟 + 0, 10, 20, …, 890` 秒；
- key = `grid_id`；默认只取 5,000 个有桩网格（`dim/grid_pile_profile.csv`），`--all-grids` 可关闭过滤；
- ODS 中该时段没有记录的网格不发消息，在 15 分钟窗口内记为缺测。

## 使用方法

```bash
# 1) 离线自检（不连 Kafka，打印各样例与条数）
python gen_10s_stream.py --dry-run --slots 69 --only vehicle,power,pile

# 2) 写 Kafka：slot 69 车侧 + 网侧（81.7 万条，按 2 万条/秒约 41 秒发完）
python gen_10s_stream.py --slots 69 --only vehicle,power --rate 20000 --bootstrap 127.0.0.1:19092

# 3) 含桩侧（slot 69 桩侧 176 万条）
python gen_10s_stream.py --slots 69 --only vehicle,power,pile --rate 20000

# 4) 多时段 / 多天：slot 69–72；或 7 天全部（--dt all --slots all）
python gen_10s_stream.py --slots 69-72 --only vehicle,power --rate 20000
python gen_10s_stream.py --dt all --slots all --only power --rate 50000

# 5) 按真实节拍发送（每 10 秒一批）；或改 5 秒节拍
python gen_10s_stream.py --slots 69 --only vehicle,power --realtime
python gen_10s_stream.py --interval 5 --slots 69 --only vehicle,power
```

常用参数：`--dt`（默认 20260907；all 为 7 天）、`--slots`（默认 69；支持 69,70 / 69-72 / all）、`--interval`（默认 10）、`--only`（默认 vehicle,power；可加 pile 或 all）、`--rate`（默认 10000 条/秒，0 不限速）、`--all-grids`、`--pile-include-zero`、`--realtime`、`--dry-run`。
依赖：写 Kafka 需 `confluent-kafka` 或 `kafka-python`；`--dry-run` 仅需 Python 标准库。

## 规模参考（10 秒粒度，5,000 个有桩网格）

| 流 | slot 69 网格数 | 条/节拍（10 秒） | 条/时段（15 分钟） | 7 天全部时段（估算） |
|---|---|---|---|---|
| cpw-vehicle | 4,968 | 4,968 | 447,120 | 约 3.0 亿条 |
| cpw-power | 4,108 | 4,108 | 369,720 | 约 3.0 亿条 |
| cpw-pile | 4,069 | 19,548（平均每网格约 4.8 个非零桩型） | 1,759,320 | 约 11.8 亿条 |

实际使用请用 `--slots` / `--dt` / `--only` 控制范围；`--rate` 控制发送速率。

## 与 Flink 的对接

- `cpw-vehicle`、`cpw-power`：进入 15 分钟滚动窗口（`TUMBLE`，事件时间 + 30 s 水位线）——`charge_load = AVG(10 秒采样)`（kW），`veh = SUM(num_vehicle)`，`chg_veh = SUM(num_vehicle_c)`；参考 `flink_10s_aggregation.sql`；
- `cpw-pile`：15 分钟窗口内按 `grid_id, pile_type` 取窗口末值或均值（`pile_total / pile_occupied / pile_free / pile_power`），用于桩型结构与桩状态展示，不参与三条告警规则；
- 聚合结果写入 `rt_grid_15min` / `rt_alert`，与离线时间汇总（DWD 步骤 02 的 AVG / SUM）同一口径；
- 回放结束时向各分区发送哨兵事件（如 `event_ts` = 窗口结束 + 30 s）以推进水位线、关闭最后一个窗口。

## 与 01-数据 的关系

- `01-数据/ods/`：7 天 15 分钟明细（车侧 / 桩侧 / 网侧，21 个文件，3.45 GB），是本目录生成 10 秒流的原始数据源；
- `01-数据/dim/`：4 张维表（sh_grid_500m、pile_info、station_info、grid_pile_profile）；
- 10 秒流不预先生成、不随包分发，统一由 `gen_10s_stream.py` 按需实时生成。
