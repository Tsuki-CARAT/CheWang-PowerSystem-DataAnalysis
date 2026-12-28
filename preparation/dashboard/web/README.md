# 上海车桩网充电服务运行监测

`preparation/dashboard/web` 是独立 Vue 3 + ECharts 5 应用。上一级目录保留团队原型。开发代理只监听本机。演示数据由 FastAPI 查询本机 DuckDB，团队集群通路尚未验证。

## 展示版与第一版

[展示版](http://127.0.0.1:8196/) 默认打开。右上角“第一版”可保留当前日期、时段和筛选条件切回原布局。点击[第一版](http://127.0.0.1:8196/?edition=classic)左上角的上海车桩网标志可切回展示版。

- 在展示版的总览网格地图中，外环从正上方零点开始，按顺时针排列全天 96 个 15 分钟时段。每段长度表示该时段全市充电负荷相对于当天观测峰值的比例。悬停显示原始值，点击切换时段。平移或缩放后可按“复位”找回外环。点左上角的最高值网格可查看网格详情。
- “全市峰谷”按 00–06、06–11、11–16、16–22 四个左闭右开的时间窗口分别取最小值、最大值、最小值、最大值。相同读数取最早时段，空值跳过。若当天存在缺测，区间极值可能受到影响。顶部两个小曲线分别表示全市负荷及缺测格数。
- “峰谷巡演”预读各代表时段，用这些时段内最高的网格 P99 统一柱高和颜色标尺。场景切换时仅对画面做过渡，标签、详情和图表使用课程观测值。巡演可暂停、选时段、按 Esc 退出，退出时恢复进入前的筛选条件。实时流有数据时，巡演入口移至页头。

[展示版总览](screenshots/showcase/home.png) · [夜谷](screenshots/showcase/night.png) · [晚峰](screenshots/showcase/tour.png) · [高分屏 04:00](screenshots/showcase/high.png)

## 启动

这台电脑已安装前端和预览依赖，双击 **启动上海车桩网.cmd** 即可。若服务已运行，可直接打开下面的链接。关闭窗口可停止该窗口新启动的服务。

| 入口 | 操作 |
| --- | --- |
| [运行总览](http://127.0.0.1:8196/) | 点卡片查看分区对比，点问号查看来源。选区后街道榜和曲线联动 |
| [空间分布](http://127.0.0.1:8196/?view=map&slot=17) | 右键拖动旋转和俯仰，滚轮缩放，火焰键切换热力点。点网格查看全天详情 |
| [额定容量](http://127.0.0.1:8196/?view=capacity_kw&slot=17) | 全量与正常容量、16 区排名。地图指标可单独切换 |
| [历史分析](http://127.0.0.1:8196/history) | 选日期、行政区和街道，点故障窗口跳至 17:00。时间轴以 800 ms 为最短帧间隔，缓存 8 帧 |
| [预测预警](http://127.0.0.1:8196/forecast?slot=17) | 调整阈值后移出输入框，点预警行定位网格，确认占位告警会保存在本浏览器 |
| [实时监测](http://127.0.0.1:8196/realtime) | 无流时显示等待。每 4 秒轮询，最后更新超过 8 秒灰显并保留最近窗口 |
| [智能问数](http://127.0.0.1:8196/chat?q=17:45负荷最高的网格) | 点回答切换结果。在回复上方展开查询过程，查看文字回答、数据表和重点分析，可从右栏定位到大屏。最近 40 轮含收藏保存在本浏览器 |

新环境建议 Node 22.16 及 Python 3.12。在此目录运行下列 PowerShell 命令。将 CPW_DATA 设为实际含 dim、ods 的课程目录，原始 CSV 需完整下载。重新导入前关闭本地数据服务。

```powershell
npm ci
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r preview/requirements.txt
$env:CPW_DATA = 'D:\课程目录\01-数据'
.\.venv\Scripts\python.exe preview/prepare.py
node preview/start.mjs
```

## 数据口径与接口

- 预览导入 sh_grid_500m、pile_info、station_info、七天的 power_15min 与 vehicle_15min。车侧按网格、时段和车型去重并剔除坏网格。分时车流及曲线按有桩格汇总，全天车流含无桩格。网侧缺行保留空值，快照按 96 个时段折算。此口径未按桩侧记录再次筛标签，不能直接替代团队训练评估。
- 9 月 7 日共 28,110 格、5,000 有桩格、56,708 根桩，额定容量 7,176,144 kW。分时功率求和乘 0.25 h 得 2,465,487.45 kWh，17:45 峰值 204,550.6 kW。第 69 至 80 时段有桩缺测 10,519 格次，除以 28,110 × 12 得 3.12%，除以 5,000 × 12 得 17.53%。无桩格用车流计需求，压力取零。缺口得分由 45% 需求、25% 供给不足和 30% 压力组成。
- 预测仅 9 月 7 日可用。工作日占位取 1 至 4 日网格同刻均值，误差带取 5 至 6 日全市残差样本标准差的 1.96 倍，基线取前 6 日同刻均值。评估只比较有实测与预测的格次。未来四个时段按容量 90% 与桩数 80% 判定，日末没有次日数据时显示缺失。占位结果不可用于正式模型评价。
- 本地问数只使用受限模板和绑定参数，支持快捷问题及部分区域追问。团队 Agent 未接入时不提供通用推理、Hive 或 HBase 查询。预览环境的实时规则只读，不产生 Kafka 消息。
- 地图使用本地 16 区轮廓和 OpenStreetMap 路网矢量，路网 © [OpenStreetMap 贡献者](https://www.openstreetmap.org/copyright)，按 ODbL 提供。沿用本机已有上海矢量底图的近似坐标配准，适用于市级展示。两层 Canvas 分离底图和动态点，P99 截断后用平方根映射颜色。
- 团队联调时，在本目录 `.env.local` 配置 `CPW_API` 为团队 FastAPI 根地址，可分别覆盖 `CPW_AGENT`、`CPW_MODEL`、`CPW_STREAM`，再运行 `npm run dev`。构建部署需反代 /api 并将前端深链接回写到 index.html。
- 以 dashboard-contract.md 和 preparation/api/openapi.yaml 的 /api/v1 为准。使用 kpi、heatmap、grids/{id}、timeseries、rankings、supply-demand/gaps、forecast/series、forecast/alerts、realtime/current、rules、alerts 和 chat/sessions。前端读取 data 和 meta。模型底层 /api/forecast/series 是单网格契约，需要团队提供全市聚合网关。预测和实时的空间点同样由 CPW_API 的 heatmap 按 source 区分。
- 本地接口扩展了 kpi.structure、kpi.week、kpi.missing、timeseries 的 veh 和 missing_count、gaps.idle、按 slot 排名、全量街道选项，以及 forecast/alerts 的 slot、overload、queue 参数。团队骨架尚未完全覆盖这些字段，需联调核对。实时、告警写入、真实模型与主子 Agent 需用对应服务再次验收。

## 验证

运行中执行 `node tests/chat.mjs` 可单独验证问数历史、收藏和移动端。执行 `npm run smoke` 和 `npm run screenshots`，默认用本机 Edge，设置 BROWSER=chrome 可改用 Chrome。另有 `npm test`、`npm run lint`（格式检查）和 `npm run build`。

本机 Windows，Edge 159.0.4402.78 无头浏览器，Vite 开发服务，独立浏览器上下文。一次回归中，导航至 28,110 点和预测指标就绪用时 636 ms，点故障窗口至 5,000 点就绪用时 120 ms。该记录包含本机服务缓存，不等同于集群性能。总览在 1366×768、1920×1080、2560×1440 下检查了边界和文档高度。断流与恢复使用浏览器拦截的受控响应。

[第一版总览截图](screenshots/home.png) · [地图](screenshots/map.png) · [容量对比](screenshots/capacity.png) · [预测占位](screenshots/forecast.png) · [实时等待](screenshots/realtime.png) · [历史](screenshots/history.png) · [问数三栏界面](screenshots/showcase/chat.png)

截图由本地课程数据生成，日期为 2026-09-07，总览为全天，分屏与历史为 04:00。实时截图没有活动窗口。预测为 placeholder。
