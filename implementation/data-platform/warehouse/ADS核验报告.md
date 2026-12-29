# ADS 核验报告 · 2026-09-01 至 09-07

本机 Hive 库 `cpw_ads`，HDFS 路径 `/cpw/ads/`。10 张历史外部表按 dt 分区，ORC / ZSTD 存储。7 天共 70 个分区通过行数、主键和指标核验。另有 3 张预测表、3 个榜单视图。第 15 步已导入 9 月 7 日的 v5 预测，见 [预测分区验收](Forecast-ADS.md)。此次未写 MySQL 或 HBase。

## 演示日与任务书核对

| 9 月 7 日指标 | 实测 | 来源与换算 |
|---|---:|---|
| 网格 / 有桩网格 | 28,110 / 5,000 | dim_grid_capacity，pile_cnt > 0 |
| 站 / 桩 / 正常桩 | 11,401 / 56,708 / 54,987 | dim_station_info 与 dim_pile_info 经 dim_grid_capacity 汇总 |
| 额定 / 正常容量 | 7,176,144 / 6,972,965 kW | 逐桩求和，差额占总容量 2.83% |
| 全天电量 | 2,465,487.45 kWh | ads_region_series 的 city 曲线逐点加总乘 0.25 小时 |
| 日均功率 / 负载率 | 102,728.64 kW / 1.43% | 全天电量除 24，再除额定容量 |
| 峰值 / 负载率 | 204,550.6 kW / 2.85% | slot 72，17:45，按时段全市功率最大值除以额定容量 |
| 故障窗口缺测率 | 全量 3.12%，有桩 17.53% | 10,519 个缺网位置分别除以 28,110×12 与 5,000×12 |
| AC 数量 / 容量占比 | 41.92% / 2.32% | 23,772 根 / 166,404 kW |
| 日均负载率低于 1% | 2,655 个，占 53.1% | 有桩网格 |
| 充电量首位 | 杨浦区 392,410.675 kWh | 区排行按电量降序 |
| 街道级首位 | 普陀区桃浦镇 70,192.025 kWh | 街道全市排行 |

《00-数据部分》列出的 3.46% 无法由本批 96 点功率与额定容量复算。采用任务书的计算式和实际值 2.85%。9 月 7 日 96 点已与 [DWD 来源追溯](dws_trace_20260907.csv) 逐点核对。故障窗口按起点 17:00–19:45 标记，未平滑。无桩网格缺报不计负荷缺测，非故障日故障专项比率为 NULL。

## 表与查询约定

所有主键都包含 dt（yyyyMMdd），下表省略日期部分。地图请求 slot=0 查全天快照，1–96 查分时表。经纬度取 dim_grid 的 centroid_x、centroid_y。页面显示百分数时将比值乘 100。

| 表 | 日行数 | 分区内主键 | 上游与用途 |
|---|---:|---|---|
| ads_grid_15min | 480,000 | grid_id, slot | dws_panel 提供骨架、桩指标和质量，dws_source 提供各侧独立上报值，dim_grid 提供坐标 |
| ads_grid_heatmap | 28,110 | grid_id | 全量维表左连分时汇总及 DWD 全网格去重车流，供地图与详情 |
| ads_street_daily | 226 | xzq_name, jd_name | 快照汇总，city_rank 全市名次、district_rank 区内名次 |
| ads_district_supply | 16 | xzq_name | 快照汇总，energy_rank 是日充电量名次 |
| ads_street_series | 21,696 | xzq_name, jd_name, slot | 街道维表补齐 96 点，负荷用分时表，车流用全量 DWD |
| ads_region_series | 1,632 | scope, xzq_name, slot | 街道序列逐时汇总，city 的区名为 NULL，district 按区分组 |
| ads_quality | 96 | slot | 区域序列的全市缺测计数、异常计数与故障标志 |
| ads_kpi | 1 | 每日一行 | 区供给汇总与全市曲线 |
| ads_grid_gap | 28,110 | grid_id | 全量快照评分及排名 |
| ads_pile_structure | 4 | pile_group | dim_pile_info 按 ac、dc、v2g、inf 归并，dc_inf 和 v2g_inf 归入 inf |

分时地图可读 charge_load、veh、chg_veh、avg_soc、pile_free、load_ratio。独立上报负荷用于电量统计，aligned_kw、aligned_veh 用于按桩对齐核对。负荷或车辆缺报保留 NULL，dirty 标记保留原始异常。快照 charge_load 为 96 点功率和，日均按固定 96 作分母，另提供 energy_kwh、avg_load_kw、load_ratio、veh_avg、chg_avg、veh_pile_ratio。无桩网格功率为定义值 0，负载率、车桩比无定义。vehicle_slots 记录实际有车侧上报的时段数，avg_free 按桩侧实报时段平均。车流覆盖无桩网格。画曲线时按 slot 排序，以 fault_window 标红故障区间，保留各侧实际缺测计数。

## 供需评分的参考差异

按《00-数据部分》§5.3，综合分为 0.45 × 需求 + 0.25 × (100 − 供给) + 0.30 × 压力。需求以全量车流日均值除以当日全网格 P99 后乘 100 封顶。供给以桩数除以有桩网格桩数中位数后乘 100 封顶，全量中位数为零不能作分母。文档未限定压力归一化分母，本次采用负载率乘 100、限制在 0–100，无桩取 0。按分数降序，同分按 grid_id 排序。

9 月 7 日 P99 为 127.6542，桩数中位数为 9。无桩网格充电车数均为 0，用旧公式会全部得到 25 分。改用车流后产生 1,107 个不同分值，范围 25.46–35.69，综合榜第 50 名为 48.31。实测综合榜前 50 均有桩，与资料中“全部无桩”的描述不同。最高分 60.60，网格 92_131 位于普陀区桃浦镇。保留原始排名，将新建选址和已有设施利用情况分开提供。

- ads_gap_top50 按 gap_rank 查询综合缺口。
- ads_new_site_top50 限无桩网格，按 site_rank 查询新建候选。
- ads_idle_top50 限有桩、负载率低于 1% 且平均空闲桩数大于零的网格，按平均空闲数降序、负载率升序、网格编号排序，使用 idle_rank。该筛选是本次明确采用的运营口径。

三个视图全周逐日各 50 个不同网格。[评分及榜单复查](ads_gap_check.sql) 与 [结果](ads_gap_check.json) 可复核。预测三表 ads_forecast、ads_forecast_series、ads_forecast_metrics 按 [现有模型导出定义](../../../preparation/model/export_ads.py) 建立并增加 dt 分区。建表初验时均为 0 行。第 15 步导入真实推理后，明细、序列、指标分别为 480,000、96、1 行。预测接口未接入前仍应显示不可用。

## 复算与验收

在本目录、现有 Docker 服务运行时执行。第一条覆盖本周历史分区，第二条只读核验并生成本地证据，第三条更新榜单视图并单独重写 9 月 7 日 KPI 做复跑对照。单日运行将 week 换成 20260907，可在末尾附加作业名如 kpi。重跑上游时须同步刷新受影响的下游。SQL 使用 load_ads.py 的会话参数，未更改集群配置。

```powershell
python -X utf8 -u load_ads.py week
python -X utf8 -u check_ads.py
python -X utf8 -u verify_ads.py
```

```sql
SELECT * FROM cpw_ads.ads_kpi WHERE dt='20260907';
SELECT * FROM cpw_ads.ads_street_daily WHERE dt='20260907' AND xzq_name='普陀区' AND district_rank<=10 ORDER BY district_rank;
SELECT * FROM cpw_ads.ads_street_series WHERE dt='20260907' AND xzq_name='普陀区' AND jd_name='桃浦镇' ORDER BY slot;
SELECT * FROM cpw_ads.ads_new_site_top50 WHERE dt='20260907' ORDER BY site_rank;
```

[DDL](ads_ddl.sql) · [分区及键核验](ads_audit.csv) · [核验 SQL](ads_checks.sql) · [全周指标](ads_week.json) · [曲线与抽查](ads_detail.json) · [KPI 重跑记录](ads_repeat.json) · [执行日志](ads_runs.jsonl)

全周电量按 Wh 精度与 DWS 独立网侧对账。单独覆盖 9 月 7 日 KPI 后 7 天复核字段均一致，复跑验证范围限此表。此报告是本次运行记录，重跑后以最新机器核验文件为准。
