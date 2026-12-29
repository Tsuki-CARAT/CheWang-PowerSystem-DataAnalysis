> 当前交付见 [第 16 步 · MySQL 业务表与联调说明](MySQL-delivery.md)。10 张历史表已复核，3 张预测表已发布。以下保留第 8 步历史同步记录。

# 第 8 步 · Spark JDBC 历史数据交付

2026 年 9 月 1 日至 7 日的历史指标已写入本机 MySQL 8.4.13 的 cpw_app。10 张 InnoDB 表，70 组表与日期，共 3,919,237 行。首次发布前库内无业务表。[发布核验](audit_ca4c81ebf9.json) 与 [重复运行核验](audit_397dbded96.json) 均保留。第二次逐表回读后 10 张表全部 unchanged，替换 0 张。8 个容器均健康。预测空表和 HBase 未参与交付。

## 使用与复跑

- Windows 本机连接 127.0.0.1，端口 13306，数据库 cpw_app。使用此前测试成功的应用连接，刷新表列表即可。Docker 同网络内主机为 mysql，端口 3306。不要在前端、仓库或日志保存密码。应用账户有建表和写权限，页面应通过后端读取。
- [Compose](../docker-compose.yml) 的 spark profile 以非 root 用户运行 Apache Spark 3.5.5、Java 17、本地四线程，容器限 4 CPU 和 4 GiB。作业按需提交，无自动排程，不对外开放 Spark UI。启动健康检查覆盖依赖端口及驱动可读性，实际计算结果见核验文件。
- 作业经 HiveServer2 JDBC 读取分区与表位置，Spark 直接读 HDFS 的 Hive ORC 分区，经 MySQL Connector/J 8.4.0 用 TLS 写入，复用既有应用 secret。TLS 使用 REQUIRED，未额外配置证书身份校验。
- 在项目 implementation/data-platform 目录执行以下命令。上游 Hive、Hadoop、MySQL 应已运行，先确认 warehouse/ads_week.json 和 ads_audit.csv 已由最新上游核验生成。首次部署若无本地镜像，可先执行 docker compose --profile spark pull spark。

```powershell
docker compose --profile spark up -d --no-deps spark
./spark/sync.ps1
```

同步以这 7 天为完整快照。仅在项目自管的历史表内使用，不要手动向这些表加其他日期或业务数据。若将来扩充日期，应先更新同步范围和上游核验。脚本获取 MySQL 命名锁，拒绝替换没有本作业标识的同名表。内容无变化时跳过写入，发生变化时写入独立暂存表，以一次 RENAME TABLE 发布全部变更。原表保留为 prior_ 开头的备份，未自动清理。首次大表回读时曾发生 Java 堆内存不足，发布尚未发生。现已改用服务端游标并按每天 8 个时段分段读取，每批最多 40,000 条正常网格记录。

如果写入完成但回读中断，可用 `./spark/sync.ps1 -ResumeId <运行编号>` 重新核对该批暂存表，运行编号取暂存表末尾 10 位。暂存表只部分写入时应启动新批次，旧暂存须单独确认后再处置。每次成功生成 latest.json、独立 audit 文件与 [MySQL 表结构](mysql_schema.sql)。建表和索引由作业管理，无需另执行 DDL。同步依赖 Windows 本机的既有驱动路径和 Docker 网络。

## 验收与字段

每表按 dt 对比上游记录数、全字段含 NULL 位置的 xxhash64 行摘要之和、最小值和最大值，MySQL 主键约束唯一性，发布后再核对各日记录数。摘要用于对账，不能替代逐行精确比对。区域曲线全市行保留 xzq_name 为 NULL，附加非空 region_key 参与主键，city 用空字符串，district 用区名。其余指标参见 [ADS 口径](../warehouse/ADS核验报告.md)。三个榜单分别对 ads_grid_gap 使用 gap_rank、idle_rank 或无桩条件，查询样例见下文。

| MySQL 表 | 全周行数 |
|---|---:|
| ads_grid_15min | 3,360,000 |
| ads_grid_heatmap | 196,770 |
| ads_grid_gap | 196,770 |
| ads_street_series | 151,872 |
| ads_region_series | 11,424 |
| ads_street_daily | 1,582 |
| ads_quality | 672 |
| ads_district_supply | 112 |
| ads_pile_structure | 28 |
| ads_kpi | 7 |

9 月 7 日 MySQL 抽查为 2,465,487.45 kWh，峰值 204,550.6 kW，slot 72，负载率峰值 2.85%。分时表 480,000 行，5,000 个网格，至少缺一侧 35,275 个位置。街道曲线共 21,696 行，96 个不同时段。

```sql
SELECT dt, ROUND(energy_kwh,2), peak_slot, ROUND(peak_kw,1), ROUND(peak_load_ratio*100,2)
FROM cpw_app.ads_kpi ORDER BY dt;

SELECT slot,p96,charge_load_kw,vehicle_count,fault_window
FROM cpw_app.ads_region_series
WHERE dt='20260907' AND scope='city' ORDER BY slot;

SELECT grid_id, xzq_name, jd_name, gap_score FROM cpw_app.ads_grid_gap
WHERE dt='20260907' AND gap_rank<=50 ORDER BY gap_rank;

SELECT grid_id, avg_free, load_ratio FROM cpw_app.ads_grid_gap
WHERE dt='20260907' AND idle_rank<=50 ORDER BY idle_rank;

SELECT grid_id, veh_avg, gap_score FROM cpw_app.ads_grid_gap
WHERE dt='20260907' AND pile_cnt=0 AND gap_score IS NOT NULL
ORDER BY gap_score DESC,grid_id LIMIT 50;
```
