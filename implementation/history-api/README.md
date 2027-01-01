# 当前数据接口与 DWS 推理

> [第 17.9 步预测 ADS 跨版本验收](17.9-预测ADS跨版本发布与回滚验收.md)已完成 MySQL 隔离表切换、回退和接口对账。正式 v5 不变，Hive / Spark 跨版本上线未执行。下文待办按原阶段保留。

> [第 17.8 步四步预测与预警交接](17.8-四步预测与预警交接.md)已补齐单网格四步只读接口，默认正式 v5。full82 实验版仅显式查询，不替换正式 ADS。下文保留此前的阶段记录。

## 当前联调版本

[运行说明](../../本机联调.md) · [请求去向与数据库恢复](../../delivery/FINAL-DELIVERY.md) · [网关 OpenAPI](../../delivery/requirements-audit/openapi-8320.json)

本机通过 `work/agent30` 的 `启动课设.cmd` 启动。8320 与 8319 均使用 `preparation/agent/.venv`。8197 为正式入口，8198 的实时请求使用 8322 隔离网关。正式库保留至 slot73，8319 已接通 MySQL、Hive、HBase、正式实时和预测查询。单格四步用 `GET /api/v1/forecast/grids/{grid_id}/outlook`。正式数据 GET 走归档，推理 POST 调用 8014。

## 第 17.6 步历史记录

[统一接口与负责人交接](17.6-统一预测接口与负责人交接.md) · [你负责部分的待办](../../outputs/你负责部分的完成与待办-17.6.md)

8014 已切换到隔离 GPU 的正式 DWS 服务，8320 /api/v1/forecast 提供统一入口，release_id=cpw-dws-v5-20260907-63dc369943ed。44 项接口测试、实际模型停服与恢复、三条预测追溯、生产构建、11 项前端测试以及生产构建 P4 浏览器测试均已通过。

独立前端 worktree 的 Forecast.vue 已有本地修改，补丁在 evidence/frontend-17.6.patch，尚未提交推送。GPU 环境新增接口依赖，未改训练库和权重。当时 chat 使用预览服务，后续联调见[正式来源验收](../../delivery/智能问数数据来源核验.md)。下文为 17.2–17.4 的阶段记录，其中未修改前端源码和 GPU 环境的描述仅限当时。

# 第 17.2–17.4 步 · 历史、实时与 Swin-MoE v5 预测联调

[联调总览](http://127.0.0.1:8197/) · [历史分析](http://127.0.0.1:8197/history) · [实时监测](http://127.0.0.1:8197/realtime) · [P3 验收报告](P3-integration.md) · [预测与预警](http://127.0.0.1:8197/forecast?slot=72) · [P4 验收报告](P4-integration.md) · [接口文档](http://127.0.0.1:8320/docs) · [原版预览](http://127.0.0.1:8196/)

联调大屏使用同级目录 CPW-Frontend-Integration 内 293a97e 的 Vue 源码，Vite 进程单独监听 127.0.0.1:8197。原 8196 和 8318 保持运行。未修改前端仓库跟踪文件、GPU 环境或历史与预测数据。历史数据来自本机 MySQL 的 cpw_app，覆盖 2026 年 9 月 1–7 日。实时页面显示 ODS 派生回放，空闲超过 8 秒时显示断流。

## 历史数据范围

| /api/v1 下的路径 | 数据来源 | 说明 |
|---|---|---|
| /kpi、/meta/overview | ads_kpi、ads_pile_structure、ads_quality | 全市日值、七日趋势、桩型和 69–80 时段网侧缺测 |
| /quality | ads_quality | 96 个时段的网、桩、车侧缺测、联合缺测、脏数据与故障标志 |
| /heatmap（历史） | ads_grid_heatmap、ads_grid_15min | slot=0 为 28,110 格，slot=1–96 为 5,000 个有桩格，支持网格和区汇总 |
| /grids/{grid_id} | ads_grid_heatmap、ads_grid_15min | 日值详情八项指标，传入时段可取 current |
| /timeseries | ads_region_series、ads_street_series、ads_grid_15min | city、district、street、grid 曲线，以 id 指定区名、街道名或有桩网格编号 |
| /rankings/districts | ads_district_supply、ads_region_series | 16 区日榜、分时负荷、负载率和网侧缺测 |
| /rankings/streets | ads_street_daily | 全市或区内排行，limit 上限 226 |
| /supply-demand/gaps | ads_grid_gap | 供需缺口和空闲桩分别使用 gap_rank、idle_rank，返回 items 与 idle |

接口接受日期 YYYY-MM-DD 或 YYYYMMDD，默认 2026-09-07。历史数据使用 data、meta 封装，meta.source 为 mysql。字段选择限于固定映射，其余查询值使用驱动参数绑定。负荷单位 kW，电量 kWh，负载率为比值。全市、区、街道的车辆曲线来自 ADS 全网格车流，包含无桩网格。原 DuckDB 预览只用有桩网格的车辆曲线。正式分时热力图仅含有桩网格，因此两者车流量不可直接对比。无桩网格的负荷按定义为零，实测缺失保留 null，分时缺测不填零。

## 预测与预警

在 8197 打开 2026 年 9 月 7 日，Vite 将历史和预测请求转到 8320。原版 8196 仍使用 8318 预览。实时、规则、告警也已接入 8320，智能问数仍使用 8318 预览。历史和预测接口出错时不会自动切换到预览数据。

| /api/v1 下的路径 | 数据来源与用途 |
|---|---|
| /forecast/series、/forecast/metrics | MySQL 的 ads_forecast_series 与 ads_forecast_metrics，提供全市首步曲线及网格误差 |
| /forecast/grids/{grid_id} | ads_forecast 的单网格首步预测与实测 |
| /heatmap?source=forecast&slot=73&metric=charge_load | 目标时段的 5,000 格预测或 16 区合计 |
| /forecast/alerts?slot=72&horizon=4 | 从输入时段 72 预测接下来四个时段，读取 v5 预警存档并核对 MySQL 网格维度 |

预测仅支持 2026-09-07 的历史滚动回放。其他日期返回 404。默认阈值为负荷超过容量的 90%、充电车辆数超过桩数的 80%。调整阈值仅对当前请求试算，已读状态保存在本地浏览器。详见 [演示操作与指标解释](P4-integration.md)。

## 实时监测

[第 17.4 步](P3-integration.md) 已接入 Kafka + Flink。当前最后一个已完成窗口为 2026-09-07 17:45–18:00。回放结束后页面保留最后一帧并显示断流。实时地图和指标来自 MySQL 的 rt_grid_15min、rt_window，离线对比使用同一时段 5,000 个有桩网格。规则和已读确认写入专用实时表。现场演示命令及影响见验收报告。

## 运行与验证

在本机主项目的 implementation/history-api 目录使用 PowerShell。已有依赖和服务时直接访问上方地址。首次安装或重新创建环境可执行前两行。启动前确保 MySQL 及实时表、原版预览、同级前端依赖和主项目 preparation/model/runs/p4-dws-v5/validated 下的验收存档可用，8197、8320 未被其他进程使用。

~~~powershell
uv venv --python 3.12 .venv
uv pip install --python .venv/Scripts/python.exe -r requirements.txt
powershell.exe -NoProfile -File .\start.ps1
~~~

启动脚本从本机 MySQL 容器复制公开 CA 证书到 .runtime，API 以 TLS 连接 127.0.0.1:13306，校验证书链。容器证书没有回环 IP 的 SAN，未验证主机名。默认沿用本地应用连接文件，不在代码、日志或前端保存密码。所有 GET 使用只读事务。两个实时 PATCH 接口使用独立写事务，支持 p1 规则重算和告警确认。CPW_DB_USER 与 CPW_PASSWORD_FILE 可指定连接账户，纯只读账户无法保存这两项操作。此部署只监听本机。日志在 .runtime。

~~~powershell
.\.venv\Scripts\python.exe -m pytest -q --tb=short
.\.venv\Scripts\python.exe verify_frames.py
.\.venv\Scripts\python.exe verify_forecast.py
.\.venv\Scripts\python.exe verify_realtime.py
~~~

[接口测试](test_history.py) 22 项通过，覆盖七天、地图指标、区域与街道钻取、错误输入、隔离预览和只读事务。[96 帧核验记录](history_verified.json) 核对每帧 5,000 个网格键、NULL 掩码、缺测数及总负荷。9 月 7 日累计 480,000 个格次，网侧缺测 16,791 个，全天 2,465,487.45 kWh。经本机 8197 顺序请求的单帧耗时 P95 为 244 ms，最大 264 ms，未包含浏览器绘图。

使用原版 Edge 测试脚本的临时副本访问 8197，确认页面出现 mysql 标识并通过总览、时间轴、网格、街道、区排名、历史页及三个桌面分辨率检查。临时测试和截图位于同级前端 web/.cache 下。切换至 9 月 1 日时，联调预测接口返回 404，页面清除预测指标。

历史与预测接口合计 35 项测试通过。[预测核验记录](forecast_verified.json) 显示 480,000 条首步预测与 22,974 条四步告警全部匹配。预测热力图单帧请求 P95 为 109 ms，最大 114 ms，不含浏览器绘图。

[实时接口测试](test_realtime.py) 新增 5 项，三类接口合计 40 项通过。[实时核验记录](realtime_verified.json) 覆盖四个窗口、20,000 条网格记录，以及停机和恢复后的页面变化。
