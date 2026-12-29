# 第 16 步 · MySQL 业务数据交付与联调

本机 MySQL 的 cpw_app 已具备 10 张历史 ADS 表和 3 张预测表，共 4,399,334 行。历史数据覆盖 2026-09-01 至 09-07，预测数据只覆盖 2026-09-07。以上统计不含实时表。本次没有修改实时表、Hive 原表、HBase 或后端接口。

## 从哪里查询

Windows 本机连接 127.0.0.1，端口 13306。同一个 Docker 网络内连接 mysql，端口 3306。数据库名为 cpw_app。使用已有连接即可刷新表清单。前端通过后端请求数据，智能问数使用授权的只读连接。导入账户有写权限，不要把它交给前端或问数模块。本次未创建或分发数据库账户。

[可直接执行的只读 SQL](business_queries.sql) 包括总览、区排名、供需缺口、全市曲线、单网格曲线及误差复算。页面展示优先查预聚合的序列和指标表。末尾扫描全量明细的查询用于离线对账。

| 业务用途 | 物理表 | 行数 | 取数条件 |
|---|---|---:|---|
| 每日总览 | ads_kpi | 7 | dt |
| 分时质量 | ads_quality | 672 | dt、slot |
| 桩型结构 | ads_pile_structure | 28 | dt、pile_group |
| 区排名 | ads_district_supply | 112 | dt、energy_rank |
| 街道日排名 | ads_street_daily | 1,582 | dt、xzq_name、jd_name |
| 全市或区曲线 | ads_region_series | 11,424 | dt、scope、region_key、slot |
| 街道曲线 | ads_street_series | 151,872 | dt、xzq_name、jd_name、slot |
| 全天热力快照 | ads_grid_heatmap | 196,770 | dt、grid_id |
| 供需缺口与扩容 | ads_grid_gap | 196,770 | dt、gap_rank 或 idle_rank |
| 15 分钟网格热力 | ads_grid_15min | 3,360,000 | dt、slot、grid_id |
| 单网格预测与实测 | ads_forecast | 480,000 | grid_id、data_date、slot、horizon |
| 全市配对曲线 | ads_forecast_series | 96 | data_date、slot、horizon |
| 模型与均值基线评估 | ads_forecast_metrics | 1 | data_date、horizon、model_version |

历史 dt 为八位字符，例如 20260907。预测表同时保存 dt 和 DATE 类型的 data_date。slot 1 表示 00:00，96 表示 23:45。全天热力图用快照表，每天 28,110 格。分时表只含 5,000 个有桩网格。全市曲线 scope='city'，region_key 为空字符串。负荷单位 kW，电量 kWh，负载率和 WAPE 存比值。

现有 Agent 设计中 ads_region_rank、ads_grid_latest、ads_gap 是逻辑名，适配器应分别映射至 ads_district_supply、ads_grid_heatmap、ads_grid_gap。当前未另建同名视图，未修改 SQL 白名单。物理表及列仍须按授权校验。后端骨架仍有读取 local_csv 或返回 unavailable 的路由，MySQL 发布不会自动切换这些路由。

## 预测接口字段

- 版本为 cpw-swin-v5，horizon=1，提前 15 分钟，placeholder=0。模型输入来自正式 DWS。全天是滚动回放，非提前一天一次预测。其他日期无数据时应返回不可用。
- charge_load_kw 是预测负荷，actual_kw 是实测。charge_load 与 pred_load 为预测值的虚拟列，actual_load 为实测的虚拟列。v5 没有预测光伏或站点负荷，pv_gen 和 station_load 始终为 NULL。lower_kw、upper_kw 为验证残差 P05/P95 区间，pred_charging_vehicle 为预测充电车数。
- scored=0 的 28,930 条保留预测，实测为 NULL。missing_rate 描述上一帧输入缺失比例，dirty 描述目标质量。不得用零补空。序列 pred_sum 和 actual_sum 按同一有效网格集合汇总，n_scored 表示参与评分的网格数。n_predicted 固定为 5,000。
- 模型指标以 451,070 个有效网格时段计算。WAPE 为 39.9006%，MAE 为 8.3198 kW，RMSE 为 19.7602 kW，基线 WAPE 为 46.0838%，相对改善 13.42%。全市汇总 WAPE 1.8540% 不能替代网格 WAPE。
- 业务表只发布首步预测。[四步预测告警](../../../preparation/model/runs/p4-dws-v5/validated/alerts.parquet) 单独存档。不得把不同起点的四条首步预测拼成同一起点的四步预警。rt_alert 为独立的 P3 实时告警。

## 实测与重复运行

[历史表核验](step16_history.json) 对 70 个表日期组合检查行数、全字段摘要和 NULL 位置、主键及索引。3,919,237 行均与 Hive 一致，历史表未重写。9 月 7 日全市用电量为 2,465,487.45 kWh，峰值 204,550.60 kW 出现在 slot 72，杨浦区电量第一，供需缺口首位为普陀区桃浦镇 92_131。

[首次发布](forecast_3afe4a3b24.json) 与 [再次执行](forecast_86b0b8b69b.json) 均校验第 15 步的 HDFS ORC 文件摘要、分区、行数、主键、索引、MySQL 与 Hive 的全字段摘要和双向 EXCEPT ALL。已从 MySQL 明细重算误差，逐时段核对 96 点序列。第二次执行返回 unchanged，未替换或追加任何正式表。EXPLAIN 显示单网格曲线及全市序列使用主键，单时段网格查询使用 ix_time。当前不支持替换已有不同内容的同名表。

首次读回明细时 Spark 等待未完成，作业在发布前终止。恢复批次 3afe4a3b24 沿用原临时表，按 8 个时段一批回读到容器临时 Parquet，核验通过后以一条 RENAME TABLE 发布三表。没有重写明细或遗留此次发布的 MySQL 临时表。分批核验文件位于 Spark 容器 /tmp，不进入仓库。

[历史 DDL](mysql_schema.sql) · [预测 DDL](forecast_schema.sql) · [历史核验程序](check_history.py) · [预测同步程序](sync_forecast.py) · [PowerShell 入口](delivery.ps1)

在项目根目录执行以下命令会重新核验历史数据，并尝试发布经核验的预测分区。需要本机原有 Docker 服务及卷、JDBC 驱动和应用连接配置。作业读取挂载的应用配置，运行报告不包含密码。

~~~powershell
& .\implementation\data-platform\spark\delivery.ps1
~~~

仅核验历史表可使用 -HistoryOnly。当前容器已有成功的历史核验记录时，-ForecastOnly 可单独复验预测表。-ResumeId 仅用于已确认归属的未完成临时批次。若已有不同内容、部分目标表或其他来源的同名表，脚本停止。不要手动执行生成的 DDL 覆盖现有表。
