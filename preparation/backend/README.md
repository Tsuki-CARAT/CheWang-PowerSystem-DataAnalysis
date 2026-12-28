# FastAPI 接口骨架

该目录提供基于本地 ODS/DIM CSV 的可运行骨架，目标是先把前后端字段和状态语义固定下来，再接入 Hive、HBase、MySQL、Kafka/Flink 与模型产物。

## 启动

```powershell
$env:CPW_DATA_DIR = 'E:\能源电力课设\电力&能源\电力系统数据分析综合实践\01-数据'
python -m uvicorn app.main:app --app-dir . --host 0.0.0.0 --port 8020
```

浏览器打开 `http://localhost:8020/docs` 查看 OpenAPI。

## 当前状态

- `overview`、`kpi`、`heatmap`、`grids/{grid_id}`、`timeseries` 已可基于本地 power 与 dim 文件复算。
- `realtime` 明确返回 `waiting`，不会用定时随机数冒充 Kafka/Flink。
- `forecast` 明确返回 `unavailable` 与 `placeholder=true`，不会沿用旧预测值。
- 问数接口先返回契约兼容的 fallback，主子 Agent 逻辑由 `work/agent` 接入。
