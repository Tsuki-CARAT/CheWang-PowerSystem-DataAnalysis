# 第 15 步 · 2026-09-07 预测分区验收

本次从 [P4 已验收目录](../../../preparation/model/runs/p4-dws-v5/validated/) 导入 cpw-swin-v5 提前 15 分钟的真实滚动预测。目标为本机 Docker 的 Hive 库 cpw_ads，分区 dt=20260907。导入前 Hive 三张表各 0 行，HDFS 三个表目录均为空。未改动训练环境、模型权重、历史数据表、MySQL 业务表或后端服务。

| Hive 表 | 首次导入 | 再次执行 | 字段数（不含 dt） |
|---|---:|---:|---:|
| ads_forecast | 480,000 | 480,000 | 19 |
| ads_forecast_series | 96 | 96 | 11 |
| ads_forecast_metrics | 1 | 1 | 10 |

每张表各有一个 ORC / ZSTD 文件，路径为 /cpw/ads/表名/dt=20260907/swin-v5.orc。每时段 5,000 个不同网格，slot 1–96，time_idx 576–671，horizon=1，placeholder=0。四步预警[单独存档](../../../preparation/model/runs/p4-dws-v5/validated/alerts.parquet)，未写入首步表。当前数据用于历史回放。

## 从 Hive 明细重算

451,070 行有有效实测，另 28,930 行的 actual_kw 保留 NULL，scored=0。明细的 WAPE 为 39.9006%，MAE 为 8.3198 kW，RMSE 为 19.7602 kW。指标表中保存的训练集同网格同时段均值基线 WAPE 为 46.0838%，相对改善 13.42%。全市曲线的实际值与预测值在相同有效网格上汇总，全市 WAPE 为 1.8540%。网格误差带以验证集残差 P05、P95 校准，实测覆盖率 88.75%。

以下 SQL 可在本机 Hive 连接中查看曲线与评分，误差比例乘 100 后显示百分数。

~~~sql
SELECT slot, pred_sum, actual_sum, lower_kw, upper_kw, n_scored, n_predicted
FROM cpw_ads.ads_forecast_series
WHERE dt='20260907' AND horizon=1
ORDER BY slot;

SELECT model_version, n_scored, wape, mae, rmse, baseline_wape
FROM cpw_ads.ads_forecast_metrics
WHERE dt='20260907' AND horizon=1;
~~~

## 检查与重放

1. [Spark 转换](forecast_orc.py) 校验输入摘要、字段类型和键，逐表执行双向 EXCEPT ALL，确认 Parquet 与 ORC 数据完全一致。
2. [导入程序](load_forecast.py) 核对实际 Hive DDL、表路径和分区状态。首次仅在三个目标均为空时创建分区目录，上传后比对 HDFS 文件 SHA-256，再向 Hive 注册。三表没有跨表事务，遇到部分写入、不同内容或额外文件会停止，需核对状态后再操作。
3. [Hive SQL](forecast_checks.sql) 禁用统计信息代替读取，核对行数、每时段网格去重、时刻、版本、质量标志、非负值、误差带、负荷配对汇总和指标。脚本同时将权重摘要与本地验收报告比对。
4. [重复执行核验](check_forecast.py) 第二次调用相同导入程序时三个分区均命中相同摘要，返回 skip_identical。写入前后两轮 SQL 结果一致。此处只验证同一批次幂等重放，未用另一版本测试覆盖更新。

[导入日志](forecast_import.jsonl) · [验收结果](forecast_verified.json) · [第一次查询](../../../preparation/model/runs/p4-dws-v5/validated/hive_orc/before_repeat.json) · [第二次查询](../../../preparation/model/runs/p4-dws-v5/validated/hive_orc/after_repeat.json)

在项目根目录通过 PowerShell 只读查询已入库数据，需本机 HiveServer2 可用。

~~~powershell
docker exec cpw-hiveserver2 /opt/hive/bin/beeline -u jdbc:hive2://localhost:10000/cpw_ads -n hive -e "SELECT model_version,n_scored,wape,mae,rmse FROM ads_forecast_metrics WHERE dt='20260907';"
~~~

维护入口为 warehouse 下的 load_forecast.py convert、load_forecast.py publish 和 check_forecast.py。convert 要求尚无本地 hive_orc 目录。publish 仅支持此批次，识别相同文件时只记录跳过。check_forecast.py 包含重复发布测试并记录结果。原有 check_ads.py 识别空仓初始化与已验收分区两种状态，已有验收记录时会校验行数和 HDFS 摘要。完整复验需要保留本地 P4 产物和校验记录。
