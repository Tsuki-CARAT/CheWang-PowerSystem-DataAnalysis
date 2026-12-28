# P1/P3/P4 大屏接口契约

接口以 FastAPI 为服务入口，前端只依赖以下稳定字段。所有时间字段使用 ISO 8601，功率单位 kW，电量单位 kWh，比例字段以 0~1 小数返回，页面再转成百分比。离线数据来自 `cpw_app`，网格点查来自 HBase `cpw:`，实时结果来自 Flink 落表 `rt_*`。

## P1 监测大屏（canonical API）

- `GET /api/v1/meta/overview?dt=2026-09-07` 返回全局元数据与口径摘要。旧别名 `/api/v1/overview?date=...` 仅用于兼容。
- `GET /api/v1/kpi?dt=...&slot=0&mode=history` 返回 KPI 条及口径说明，字段映射见 `api-adapter.js`。
- `GET /api/v1/rankings/districts?dt=...&metric=energy_kwh&limit=16` 返回 `{data:{items:[{xzq_name,value,rank}]},meta}`，点击行后以 `xzq_name` 作为联动筛选。旧别名 `/api/v1/districts` 可在网关层转发。
- `GET /api/v1/rankings/streets?dt=...&district=浦东新区&metric=energy_kwh&limit=10` 返回街道 Top10。旧别名 `/api/v1/streets/top` 可在网关层转发。
- `GET /api/v1/heatmap?dt=...&slot=0&metric=charge_load&mode=grid&source=history` 返回 `{data:{mode,points:[{id,xzq_name,jd_name,lon,lat,value,missing}]},meta}`。`slot=0` 为全天快照，`slot=1..96` 为分时。切换指标或模式使用同一请求的合并参数，前端不重建底图。
- `GET /api/v1/grids/{grid_id}?dt=...&slot=0` 返回网格详情，至少包含 `grid_id, xzq_name, jd_name, energy_kwh, avg_load_kw, capacity_kw, load_ratio, pile_cnt, veh_avg, chg_avg, veh_pile_ratio`。
- `GET /api/v1/supply-demand/gaps?dt=...&limit=50` 返回缺口 Top50。缺口修正公式为 `0.45*demand + 0.25*(100-supply) + 0.30*pressure`，无桩网格压力项取 0。
- `GET /api/v1/timeseries?date=...&scope=city|district|street&name=...` 返回 96 点 `{items:[{slot,p96,charge_load_kw,vehicle_count,missing,offline}]}`，故障窗口 69~80 必须带 `missing=true`，前端标红，不平滑。

## P3 实时流

- `GET /api/v1/realtime/current` 返回 `{data:{window_start,window_end,last_update,realtime,offline,delta,alerts},meta}`。旧别名 `/api/v1/realtime/window/latest` 可在网关层转发。
- `GET /api/v1/realtime/stream`（SSE）返回窗口更新。`last_update <= 8s` 为 `running`，超过 8s 为 `stale`，无消息为 `waiting`。停止 Kafka 后数字必须停在最近值并灰显。
- `PATCH /api/v1/alerts/{alert_id}/ack` 确认告警，写入操作人和审计时间。`GET /api/v1/alerts?source=realtime` 读取列表。
- `GET /api/v1/rules` 与 `PATCH /api/v1/rules/{rule_id}` 展示/更新 p1 阈值。`R-OVERLOAD` 为 p0 固定 5%，`R-CITY-PEAK` 默认 230000 kW，`R-MISSING` 默认 5%。

Flink 口径必须固定为 15 分钟非重叠窗口、事件时间、水位线 `event_ts - 30s`。`charge_load=AVG(10s charge_load)`，`veh=SUM(num_vehicle)`，`chg_veh=SUM(num_vehicle_c)`。

## P4 预测与预警

- `GET /api/v1/forecast/series?date=...&scope=city|grid&grid_id=...&horizon=1` 返回 `{meta:{model,placeholder,horizon,interval_method},items:[{slot,p96,actual_kw,pred_kw,lower_kw,upper_kw}]}`。占位预测必须 `meta.placeholder=true`，不可用时返回 503 或 `data_status=unavailable`，前端不能沿用旧值。
- `GET /api/v1/forecast/metrics?date=...` 返回 `{wape,mae_kw,rmse_kw,baseline_wape,relative_improvement,excluded_slots}`。课程基线主线指标为 WAPE 51.77%、MAE 10.32 kW、RMSE 30.41 kW，前端需标注口径。
- `GET /api/v1/forecast/alerts?date=...&horizon=4` 返回未来 4 个时段 `{items:[{slot,level,rule,grid_id,pred_kw,pile_cnt,capacity_kw,pred_veh}]}`。过载规则为 `pred_kw > capacity_kw*0.9`，排队规则为 `pred_veh > pile_cnt*0.8`，阈值需来自配置并可调。

## 联动协议

P2 返回的定位链接使用 `/?focus={区}&slot={1..96}&street={街道}&grid={网格}`。P1 初始化时解析 URL 并依次设置区、街道、时段、网格高亮，返回 P2 时保留上次状态。所有错误返回 `{code,message,trace_id}`，前端显示可读提示，不展示堆栈。

## 地图热力渲染约定

- 网格模式只渲染网格中心点，不返回多边形。接口支持 `bbox` 视窗裁剪，前端按缩放级别做 LOD，优先保留有桩网格和高值点，避免 28,110 个点在拼接屏上互相遮挡。
- 颜色使用连续单色渐变和透明度表达 `normalized_value`，缺测点使用灰色并保留 `missing=true`，不把缺测绘成 0。鼠标/触控命中后显示网格详情浮层。
- 区划模式由服务端聚合 16 区返回 16 个点，切换 `mode` 只更新点集和图例，底图与当前视窗不重建。实时来源使用最近窗口的 `source=realtime`，预测来源使用 `source=forecast` 并在图例标注。
- 前端可将 500 m 网格点按屏幕像素桶聚合，桶内使用最大值或加权均值，保证同一帧更新不超过 5,000 个 DOM/SVG 元素，帧刷新目标 ≤5 s。
