# HBase 街道与网格点查 · 第 9 步

本机单节点教学部署，ZooKeeper、HMaster 和 RegionServer 各一个容器。HBase 2.6.7 Hadoop 3 发行版，Java 17。数据与 WAL 使用现有 HDFS 的 /cpw/hbase，ZooKeeper 使用 Docker 持久卷 cpw-data-platform_cpw_zk_data。HDFS 单副本，无高可用保障。管理页仅绑定本机 [Master](http://127.0.0.1:16010/) 和 [RegionServer](http://127.0.0.1:16030/)。容器内服务使用 cpw-network，ZooKeeper 地址 cpw-zk:2181，HBase 客户端配置见 [hbase-site.xml](hbase-site.xml)。管理端口用于查看状态，业务端使用 HBase 客户端。尚未接入 FastAPI、Thrift 或外部服务。

## 交付与核验

[导出清单](hb_manifest.json) 列出字段及 HDFS 批次。来源为已核验的 Hive ORC，输入以只读方式访问。[Spark 导出](export.py) 在 /cpw/hbase-export/ 下按批次保留独立副本，运行前应确保可用空间。7 天日汇总均与 ads_kpi 一致，9 月 7 日最新网格快照合计 2,465,487.45 kWh。原有 MySQL、模型及 GPU 环境未调整。

| HBase 表 | 可见行数 | RowKey 示例 | 来源 |
|---|---:|---|---|
| cpw:street_dim | 226 | 06004 | dim_street |
| cpw:street_15min | 151,872 | 06004&#124;20260907&#124;01 | ads_street_series、ads_grid_15min、dwd_power_15min 与网格及街道维表 |
| cpw:street_daily | 1,582 | 06004&#124;20260907 | ads_street_daily 与前述分时汇总 |
| cpw:grid_latest | 28,110 | 92_131 | 9 月 7 日 ads_grid_heatmap、dwd_power_15min 及街道维表 |

课程目录没有数据字典提到的 street_dim.csv 或 03-HBase实训/脚本代码/README.md。因此本地按 Spark 字符串顺序对区名排序编号 01–16，再将各区街道按名称排序编号 001 起，拼成 5 位字符串。该编码用于当前维度快照，不能认定与其他小组或课程预制编码一致。联调按 [街道对照表](street_dim.csv) 的区、街道组合查 ID，保留前导零。维度变动后需固定旧编码或单独迁移，再导入。日期使用 yyyyMMdd，slot 为 01–96，竖线分隔。按日期读取街道曲线时前缀应以竖线结尾。

列族 d，最多保留 1 个可见版本，列值为 UTF-8 文本，NULL 对应缺少该列。读取方按字段类型转换并保留 NULL。街道 charge_load 是 kW，日能量按 96 点之和乘 0.25 小时。num_vehicle、num_charging 为车辆和充电车辆数，pile_occupied 取桩侧上报，未按 30 kW 折算。网格 charge_load 为 96 点功率之和，平均功率使用 avg_load_kw，电量使用 energy_kwh。veh、chg 表示日内时段累计量，日均读取 veh_avg、chg_avg。分时故障窗口由 fault_window 标识。

[导入日志](audit_sync.txt) 记录同一导出批次的两次 Put 和回读。每轮 181,790 个可见键，按行核对键、所有非空列值、列数及多余记录。跨轮比较校验摘要。街道前缀 06004 对应普陀区桃浦镇，9 月 7 日按前缀返回 96 点，故障标记 12 个，复算为 70,192.025 kWh。网格 92_131 查询得到 4 根桩和 329.65 kWh。两轮分别对该键预热后测 50 次 Get，中位数 0.710 与 0.565 ms，仅代表本机同一热键。审计允许全表核验，应用只用 Get 与限定前缀的 Scan。

## 操作方法

在项目 implementation/data-platform/hbase 下执行。既有 HDFS 与 Spark 容器需运行。部署脚本校验 Apache 发行包 SHA-512 后构建镜像，只启动本阶段的三个容器。已有服务只需最后一条即可复核，无需重新部署。

```powershell
./deploy.ps1
./export.ps1
./import.ps1
./import.ps1 -CheckOnly
```

[导入程序](CpwImport.java) 仅管理 cpw 命名空间内标记为 cpw-history-09-v1 的四张表。普通导入对同一批次重复写两轮并核对，无清表操作。写入按行提交，跨表没有原子切换。重复导入保障同一批次可见值一致，不能自动删除后续批次消失的行或由非空变为 NULL 的旧列。若数据范围或字段变化，先单独设计迁移。只读核验见 [核验记录](audit_check.txt)。

从 PowerShell 执行 `docker exec -it cpw-hmaster /opt/hbase/bin/hbase shell` 后可以使用以下命令。

```ruby
get 'cpw:street_dim', '06004'
get 'cpw:street_daily', '06004|20260907', 'd:energy_kwh'
scan 'cpw:street_15min', {ROWPREFIXFILTER => '06004|20260907|', COLUMNS => ['d:slot','d:charge_load','d:fault_window'], LIMIT => 96}
get 'cpw:grid_latest', '92_131', 'd:jd_name', 'd:pile_cnt', 'd:energy_kwh'
```
