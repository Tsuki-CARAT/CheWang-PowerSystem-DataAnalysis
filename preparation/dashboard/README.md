# 车网互动能源信息驾驶舱

> 这里是早期静态原型。当前使用 [Vue 前端](web/README.md)，运行与演示见[本机联调](../../本机联调.md)。

这是一个纯静态、无第三方依赖的可视化大屏原型。直接用浏览器打开 `p1p4.html` 即可查看严格按任务书 1920×1080 画布设计的 P1/P3/P4 页面，`chat.html` 是 P2 智能问数页。`index.html` 是早期通用驾驶舱草案，保留用于接口联调对比。原型内置 mock 数据，方便在后端接口尚未完成时联调页面结构和交互。

本地预览可在 `work/dashboard` 目录执行 `python -m http.server 8080`，然后打开 `http://127.0.0.1:8080/p1p4.html`。页面会按视口等比缩放 1920×1080 基准画布，避免 1366×768 或 2560×1440 下重排和滚动。

## 页面模块

- P1 顶栏、7 张 KPI 卡、16 区排名、桩型结构、问数入口、上海网格热力图、街道 Top10、供需缺口、数据质量、96 点日内曲线
- P3 实时流面板：15 分钟窗口实时/离线并排、最后更新时间、断流语义、告警确认
- P4 预测预警面板：预测 vs 实际、误差带、WAPE/MAE/RMSE、未来 4 个时段告警等级
- P2 独立问数页：中文提问、图表与结论、SQL 展开、定位回大屏

## 接口替换

接口契约见 `dashboard-contract.md` 和主契约 `../api/openapi.yaml`。接入真实后端时应将 `p1p4.js` 中明确标注的演示数据替换为 `api-adapter.js` 的 canonical API 调用，包括 `/api/v1/meta/overview`、`/api/v1/kpi`、`/api/v1/heatmap`、`/api/v1/grids/{grid_id}`、`/api/v1/timeseries`、`/api/v1/realtime/current`、`/api/v1/forecast/series`。`api-adapter.js` 统一处理 `{data, meta}` envelope、`trace_id`、`provenance`、`freshness` 和 `placeholder`。旧路径 `/overview`、`/districts`、`/streets/top`、`/realtime/window/latest` 仅作为网关兼容 aliases，不作为前端主调用路径。

## 设计约定

- 深色底、青蓝主色、荧光绿状态色，保证大屏环境的对比度
- 关键指标使用数值和单位同时展示，避免仅依赖颜色
- 图表和表格都保留文本信息，便于无障碍读取和后续自动化测试
- 告警确认属于写操作，生产环境需要鉴权、操作人和审计字段

## 当前假设

页面已按 `任务书.md`、`01-可视化大屏实践课程-扩展要求.txt` 和 `01-数据/00-数据部分.md` 对齐。演示数据使用任务书明确的 2026-09-07 基线和实时/预测口径，前端仍是 mock 展示，生产接入必须走真实 FastAPI、Kafka/Flink 和预测接口，不能用定时随机数替代。
