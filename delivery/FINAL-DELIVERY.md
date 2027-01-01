# 车桩网系统交付指南

**第 18.2 步文档版 · 2026-12-31**。适用范围为 Windows 本机单节点教学系统。日常演示按[本机联调](../本机联调.md)操作。新电脑先读第 2、3 节。查数和讲解模型见第 4 至 6 节。还未验收的功能见第 7 节。

## 1. 用哪一版

| 对象 | 识别方式 | 使用范围 |
| --- | --- | --- |
| GitHub Agent 基线 | `release/shanghai-cpw-agent-complete-20261230`，提交 `26521fec6629bf5757910fff6aa08b66495934e3` | 获取同学发布的完整项目和 slot73 备份 |
| 本机正在使用的版本 | 课程目录下 `work/agent30`，分支 `local/cpw-agent30` | 已配置依赖与凭据，正式 8197 和演示 8198 的启动位置 |
| 后续修改版本 | `work/final-integration`，分支 `local/final-integration` | 已继承运行版本的业务文件和未提交内容，尚未单独部署，本步只更新文档 |
| 本机保护材料 | `work/protection-18-1` | 初始快照、覆盖包、校验清单和恢复说明。大文件还依赖本机 Git LFS 对象，不能仅携带 ZIP 换机 |

开发副本建立时核对了 960 个文件，其中 188 个 LFS 文件。两个工作树共享 Git 对象库，各有独立项目文件。本机改动尚未提交发布。不能只凭相同的 HEAD 判断两个目录都可运行。本文链接指向开发副本中的文件，执行命令时应选定已经准备好环境的运行目录。

### 服务和请求去向

| 入口 | 读取范围及检查方法 |
| --- | --- |
| [8197](http://127.0.0.1:8197/) | 正式联调前端。历史、实时、预测走 8320，问数与 Agent 工具走 8319 |
| [8198](http://127.0.0.1:8198/realtime) | 快速与完整演示共用。实时、实时规则与告警走 8322 的 `cpw_demo`。普通历史请求也走 8322，但读正式 `cpw_app`。预测走 8320，问数走 8319 |
| [8320](http://127.0.0.1:8320/docs) / [8322](http://127.0.0.1:8322/docs) | 同一 FastAPI 实现。8322 通过演示环境变量单独选择实时连接，详见 [database.py](../implementation/history-api/database.py) |
| [8319](http://127.0.0.1:8319/docs) | 正式 Agent。历史经 MySQL 只读账号，Hive/HBase 走已登记工具，实时及预测读取 8320 |
| [8014](http://127.0.0.1:8014/health) | 独立 v5 推理服务。查看 `device`、`inference_ready`、`release_id`。归档查询可独立于 GPU 工作 |
| 8196 / 8318 | 旧 DuckDB 预览及布局测试。不能用占位预测作为正式模型成绩 |
| 13306 / 11000 / 18080 | MySQL / HiveServer2 / HBase REST。16010、16030 是 HBase 管理页 |
| 19092 / [18081](http://127.0.0.1:18081/) | Kafka 宿主机入口 / Flink 控制台。分别检查正式及隔离作业 |

这些端口使用本机回环地址。双击脚本会向 Vite 注入代理目标，直接运行 `npm run dev` 可能沿用 8196/8318 默认配置。构建产生的静态文件仍需要 API 反向代理和前端路由回退。当前运行依据为[正式启动器](../tools/start_local.py)、[演示管理器](../tools/realtime_demo.py)和[Vite 配置](../preparation/dashboard/web/vite.config.js)。

## 2. 环境配置与启动顺序

### 已部署的原电脑

打开 Docker Desktop，检查当前运行目录，使用 `启动课设.cmd`。它复用现有容器，按依赖启动已停止的组件，复制 MySQL CA 至 `implementation/history-api/.runtime/mysql-ca.pem`，按需启动 API、Agent、前端和模型。它不会从零创建完整集群、恢复快照或自动生成新的正式实时消息。已有服务会检查工作树或发布号，端口冲突时先确认归属。选择回放方式和排查断流见[操作说明](../本机联调.md)。

### 新机器或新的独立运行目录

本节是配置顺序。尚未完成全新电脑从空环境到运行的复验。仅做文件检查时无需部署集群。若同一台机器已运行本项目，避免重复创建同名容器、使用相同端口或把空数据目录挂到旧实例。

| 顺序 | 组件 | 准备工作与通过条件 |
| --- | --- | --- |
| 1 | 代码与数据 | 按[首页](../README.md)拉取 Git LFS。核对 `verify-data.py`、`tools/verify_release.py` 和第 3 节的新备份摘要。确认交付版本包含所需演示脚本 |
| 2 | Docker Desktop | 使用 Linux 容器。核对 [Compose](../implementation/data-platform/docker-compose.yml) 和 [.env.example](../implementation/data-platform/.env.example)，设置 `CPW_DATA_ROOT`，示例为 `E:/CPW-Docker-Data`。准备 MySQL、HDFS、Hive JDBC 驱动及具名卷，先核实旧数据位置 |
| 3 | Java 与镜像 | 让 `java`、`javac`、`jar` 指向支持 Java 17 的同一 JDK。按[平台说明](../implementation/data-platform/README.md)准备自建镜像、Hive 元数据库和 HBase。Compose 需包含 spark、hbase、kafka、flink 相关服务。启动器期望 15 个已配置容器 |
| 4 | 应用库与权限 | 在 `implementation/data-platform/secrets/` 本地配置与集群匹配的 `root.txt`、`app.txt`、`hive.txt`。仅在新空库按第 3 节导入。按 [Agent 只读部署](../preparation/agent/STAGE-02.md)配置 `cpw_p2_reader` 与 `p2-reader.txt`。不要把应用写账号给问数 |
| 5 | 数据来源 | 另行准备数仓分区、HBase 导出和 Hive 问数快照。核对 [HBase](../preparation/agent/STAGE-04.md)、[Hive](../preparation/agent/STAGE-05.md) 和 [Flink](../implementation/data-platform/flink/README.md) 的前提条件。导入 MySQL 不能代替这些组件 |
| 6 | API 和 Agent | 本机 Python 3.12.8，两个服务均由 `preparation/agent/.venv/Scripts/python.exe` 启动。依赖见[本机版本清单](../preparation/agent/requirements-local-lock.txt)，含 FastAPI、PyHive、PyMySQL、Kafka 客户端 |
| 7 | 前端 | 本机 Node.js 24.11.1、npm 11.6.2。新目录按 `package-lock.json` 安装。用 `npm test`、`npm run build` 检查，`npm run lint` 单独记录 |
| 8 | GPU | 本机独立 Python 3.9.25、PyTorch 2.7.1+cu118、NumPy 2.0.2、Polars 1.36.1。启动器在运行目录及其父目录查找 `.venv-cpw-model`。新机应另配兼容显卡驱动、CUDA 版 PyTorch、推理模块及 FastAPI 依赖，健康检查应返回正式发布号 |
| 9 | DeepSeek | 仅在运行目录 `preparation/agent/.env` 设置个人密钥和模型名。参见[配置示例](../preparation/agent/.env.example)和[保存后验证](../本机联调.md)。未配置时仅能使用可安全降级的路径 |
| 10 | 联调 | 先确认正式入口及 `/api/v1/runtime` 的 `source_root`，再开演示。演示首次准备会创建或复用专用账号、`demo.txt` 和演示资源。遇到已有演示账号但本地凭据缺失时，先校对部署目录 |

仅供新目录安装应用与前端依赖，先安装 Python 3.12 和 Node。下方命令会创建环境及安装包，不在正在服务的目录执行 `npm ci`。GPU 环境独立准备，不能将这里的依赖清单装入 GPU 环境。

~~~powershell
py -3.12 -m venv .\preparation\agent\.venv
& .\preparation\agent\.venv\Scripts\python.exe -m pip install -r .\preparation\agent\requirements-local-lock.txt
& .\preparation\agent\.venv\Scripts\python.exe -m pip check
Push-Location .\preparation\dashboard\web
npm ci
npm test
Pop-Location
~~~

## 3. 数据库校验和恢复

| 选择 | 备份 | 校验清单 | 数据截止 |
| --- | --- | --- | --- |
| 当前交付 | [cpw_app_20261230.sql.gz](results/cpw_app_20261230.sql.gz) | [results-20261230.json](results-20261230.json) | 9 月 7 日 18:15，slot73 |
| 复现旧阶段 | [cpw_app.sql.gz](results/cpw_app.sql.gz) | [results.json](results.json) | 9 月 7 日 18:00，slot72 |

**日常核对只需校验，已有库无需恢复。** 在工作树根目录可以离线校验新文件。SHA-256 应为 `d24e4fe36ab2138d0a0ef8f7dff5079eda4fcf29c4395a287283ab73d4f442a1`。

~~~powershell
$m = Get-Content -LiteralPath .\delivery\results-20261230.json -Raw | ConvertFrom-Json
$actual = (Get-FileHash -LiteralPath $m.file -Algorithm SHA256).Hash
if ($actual -ne $m.sha256) { throw '快照摘要不一致，请检查 Git LFS 和文件版本' }
$actual
~~~

已配置本地 Docker 和数据库时可运行 `python tools/restore_snapshot.py --latest`。它还会读取目标库对象数，不写入数据。省略 `--latest` 会选旧备份。

**仅限另行确认的空库导入。** [恢复脚本](../tools/restore_snapshot.py)固定访问当前 Docker 上下文的 `cpw-mysql` 容器及 `cpw_app` 库。仅切换 Git 目录无法隔离目标。应先备份现有数据库，在独立的目标环境核实容器身份和对象数为 0，再执行 `python tools/restore_snapshot.py --latest --import-empty`。这一步写入数据、执行 Flink 的 schema.sql 和 rules.sql，并核对清单中的 18 张表。若中途失败，先排查已导入对象，不要清空原库或盲目重跑。

核对结果应含 10 张历史 ADS、3 张预测 ADS 和 5 张实时表。`rt_window` 为 5 行，`rt_grid_15min` 为 25,000 行，`rt_alert` 为 5,173 行。最新窗口负荷为 170,906 kW。最后窗口页面的 911 条与全表历史记录数统计范围不同。该备份不包含 `cpw_demo`、Flink 检查点、Hive/HBase 数据、密钥或 GPU 环境。

## 4. 数据如何得到和复核

课程时间统一使用上海时间，日期为 2026-09-01 至 09-07，每天 96 个 15 分钟窗口。源资料含构造与异常注入。实时展示是对课程数据的确定性回放。

| 层或链路 | 加工与用途 | 检查依据 |
| --- | --- | --- |
| ODS / DIM | 车、桩、网共 21 个日分区，4 个原始维度文件。28,110 个中心点、16 区、226 街镇、11,401 站、56,708 桩 | [分层验收](../implementation/data-platform/warehouse/17.10-离线数仓分层重跑与一致性验收.md) |
| DWD | 车侧去重、过滤坏网格，桩宽表转 12 类，异常保留原值并标记。桩主键左连接，未匹配值留空。课程 CSV 已按 15 分钟汇总 | [质量差异与复算](../implementation/data-platform/warehouse/DWD核验报告.md) |
| DWS | `dws_panel` 补全 5,000 × 96 × 7 共 3,360,000 个键，模型来自 `dws_model_82`。独立上报侧与对齐后样本各有用途 | [DWS 核验](../implementation/data-platform/warehouse/DWS核验报告.md) |
| ADS | Hive 预聚合，Spark JDBC 幂等写入 MySQL，街道曲线和网格快照另导出 HBase。大屏主要由 `cpw_app` 提供结果 | [ADS 表粒度和公式](../implementation/data-platform/warehouse/ADS核验报告.md) |
| P2 问数 | 正式 MySQL 历史、Hive `cpw_agent_ads` 六表 ORC 快照、HBase REST 有界读取、8320 实时与预测。Hive 与 HBase 对应同一 MySQL 教学快照 | [数据来源与 110 项对账](智能问数数据来源核验.md) |
| P3 回放 | `cpw-power` / `cpw-vehicle` / `cpw-pile` → Flink 事件时间、30 秒水位线、15 分钟不重叠窗口 → MySQL。演示用独立 `cpw-demo-*` 主题和 `cpw_demo` | [循环演示与采样](Agent对齐与一键持续回放说明.md) |
| P4 回放 | 已训练的冻结权重在 DWS 上推理，结果写入预测 ADS。预警和四步查询还读取已校验归档 | [预测 ADS](../implementation/data-platform/warehouse/Forecast-ADS.md) |

**常用换算与差异。** 功率和容量单位为 kW，时段电量为平均功率乘 0.25 小时。全天日均功率按 96 段折算。负载率为比例，展示时乘 100%。全量容量 7,176,144 kW，正常容量 6,972,965 kW。网侧功率按采样均值聚合，车辆按数量求和，SOC 按有效车流加权。无桩网格的负荷按定义为零。NULL 表示缺测或不可用，dirty 用于异常标记，二者均不能自动当作实测零值。

故障窗口按起点 slot69–80 统计，最后一个起点为 19:45。网侧缺测 10,519 格次，分别除以 28,110×12 和 5,000×12，得到 3.12% 和 17.53%。三侧缺测并集另计。P1 的全市峰值 204,550.6 kW 取独立上报全市口径，P4 同样本实测曲线仅纳入可评分网格。

下列 SQL 可在已授权的只读 MySQL 客户端中核对日充电量和两项容量统计所依赖的日汇总。先选 `cpw_app`。

~~~sql
SELECT dt, energy_kwh, capacity_kw, normal_capacity_kw, peak_slot, peak_kw
FROM cpw_app.ads_kpi WHERE dt='20260907';
SELECT SUM(charge_load)*0.25 AS energy_kwh
FROM cpw_app.ads_grid_15min WHERE dt='20260907';
~~~

## 5. 模型和成绩怎样引用

正式服务使用 `cpw-swin-v5`，发布号 `cpw-dws-v5-20260907-63dc369943ed`。9 月 1 日预热，2–4 日训练，5–6 日验证，7 日历史回放。训练拟合标准化和格时均值基线。H1 提前 15 分钟，区间基于验证残差 P05/P95。H2–H4 使用同一起点向前递推，首步区间不能直接复用。历史实验多次查看过 9 月 7 日，成绩只支持这次课程回放的结论。

| 版本 | 输入、输出与用途 | 可引用结果 |
| --- | --- | --- |
| v5 | 单份 Swin-MoE 权重，原面板训练，正式 DWS 冻结复评。三域 3+49+30 输入，内部加入派生特征。输出三个业务目标，大屏展示负荷、车数相关风险和指标 | 全天 451,070 个有效实测，WAPE 39.9006%，MAE 8.3198 kW，RMSE 19.7602 kW。同样本训练集基线 WAPE 46.0838% |
| full82 | 三域完整 82 通道输出，独立实验回放。`model=full82` 只在支持该参数的 outlook 查询显式选用 | 相同 451,070 个样本的内部稠密预测 WAPE 39.8906%，MAE 8.3177 kW，RMSE 19.8045 kW。车数和排队召回不支持直接切换正式版 |
| course82 | 按课件超参数另训，Adam 0.001、batch 2、梯度累积 2。保存单独权重和验证结果 | 验证集 WAPE 45.1959%，优化版 full82 验证 WAPE 42.3691%。course82 未被选为本次全天测试回放版本 |

**选对样本。** v5 全天 480,000 个键均保留预测，其中 28,930 个无有效目标，实测留空并排除评分。严格切分排除午夜跨界首帧后为 446,268 对，v5 WAPE 39.8915%。旧面板 39.9566% 只用于旧实验追溯。full82 对外按输入可用性遮蔽输出，负荷有值 451,055 个。两版公开可用且实测有效的 436,371 对上，v5/full82 的 WAPE 分别是 39.9048% 和 39.8899%。全市合计曲线与网格逐点的 WAPE 也不能互换。

查阅[正式 v5 结果](../preparation/model/P4-DWS-v5.md)、[三域训练验收](../preparation/model/Swin-MoE-82通道对齐与验收.md)、[两版结果对比](v5-full82-comparison.md)和[四步样例](../implementation/history-api/17.8-四步预测与预警交接.md)。实验结果不混入正式 ADS。v4 集成保留为历史对照。

## 6. 如何使用接口

正式网关基础地址为 `http://127.0.0.1:8320/api/v1`。按 `meta.source_mode`、`status`、`trace_id`、`provenance` 检查数据来源，相关接口另查 `release_id`、`placeholder`。服务生成时间、模型评估时间、业务窗口和最近接收数据时间各自独立。

| 请求 | 用途和限制 |
| --- | --- |
| GET `/kpi`、`/quality`、`/rankings/districts`、`/rankings/streets` | 日期传 `dt=2026-09-07`。查询六 KPI、故障质量、区街排名 |
| GET `/heatmap`、`/grids/{grid_id}`、`/timeseries`、`/supply-demand/gaps` | 查询快照/分时地图、网格详情、96 点及供需榜单。地图 slot0 表全天，1–96 为窗口起点 |
| GET `/realtime/current`、`/rules`、`/alerts` | 查看最近窗口、离线对比、规则、告警。按窗口核对 `realtime`、`offline` 与 `delta`，等待和断流状态不补零 |
| GET `/forecast/metrics`、`/forecast/series`、`/forecast/grids/{grid_id}` | 9 月 7 日的网格评估、全市同样本 96 点、单格滚动首步序列 |
| GET `/forecast/grids/{grid_id}/outlook` | 传最后输入 slot。slot72 为 17:45–18:00，目标 73–76。slot0 指前一天最后一窗，超出回放日返回空。`points` 提供负荷、车数、风险和缺失原因 |
| GET `/forecast/alerts` | 过载为预测负荷严格大于容量×90%，排队为预测充电车辆严格大于桩数×80%。`mode=trial&queue=0.95` 只试算，不保存。slot72 既有验收为 934→571 条 |
| POST `/forecast/predict` | 调用 8014，消耗推理资源。输入 `data_date`、`slot`、`horizon=1`、`grid_ids`、`features`，可指定正式版本和 `dirty`。输入 time_idx 575–670，1–5,000 个唯一有桩格，每行严格 82 项。详见[请求结构](../preparation/model/dws_schema.py) |
| PATCH `/rules/{rule_id}`、`/alerts/{alert_id}/ack` | 写入所选实时库，分别调整 P3 的 p1 规则和确认告警。P3 单格过载阈值 5% 固定，与 P4 预测阈值分开。健康检查不调用这些写接口 |
| 8319 的 POST `/api/v1/chat/sessions` 和 `/api/v1/chat/sessions/{session_id}/ask` | 创建会话后提交 `question`。检查 `answer`、`rows`、`link`、`trace`，多源看 `source_results`。遇到 `clarify` 用问数页面的补充卡片回答 |

以下三个 GET 无需提交 82 维输入或重训。

~~~powershell
$base = 'http://127.0.0.1:8320/api/v1'
(Invoke-RestMethod "$base/kpi?dt=2026-09-07").data.energy_kwh
(Invoke-RestMethod "$base/forecast/metrics?dt=2026-09-07").data.metrics
$r = Invoke-RestMethod "$base/forecast/grids/100_119/outlook?dt=2026-09-07&slot=72"
$r.data.points | Select-Object horizon,slot,pred_kw,pred_veh,level,status
~~~

首步约 24.42 kW，等级 normal。`103_132`、`100_132` 可分别复核同一起点的首步过载、排队。上述接口已具备的字段仍需前端和问数分别接入。[接口样例与通道索引](API.md)保留历史响应，实时值以相应服务为准。

## 7. 版本演进、交接和已知限制

- 12 月 28 日前端快照使用 DuckDB 预览。12 月 29 日数据与模型交付使用旧静态备份。12 月 30 日 Agent 基线增加 slot73。12 月 31 日本机已联通正式问数和隔离回放，形成开发副本。早期阶段报告的服务状态只对应当时环境。
- 已有 [Python 回归](requirements-audit/python-tests.txt)、[前端测试](requirements-audit/frontend-tests.txt)、[浏览器](requirements-audit/browser-checks.json)及[补充检查](requirements-audit/browser-extra.json)。此前 208 项 Python 测试、292 个子测试、11 项前端测试和构建通过。[lint](requirements-audit/frontend-lint.txt)仍有 41 个文件格式问题。第 18.2 步仅核对文档，沿用上述运行证据。

| 负责人 | 已交付 | 下次交接需要确认 |
| --- | --- | --- |
| #1 模型 | v5、full82、course82，正式 ADS、四步 outlook 与误差带 | 提供阈值、缺失和日末样例。正式 P4 规则持久化及操作记录仍待实现 |
| #4 数据平台 | 分层数仓、Kafka/Flink、同窗对账、隔离演示 | 给 #2/#3 说明库、时间和 source_mode。演示生产者超时、整合版停流恢复和长期稳定性待复验 |
| #2 Agent | 正式 8319、多源规划与真实读取、澄清和多轮问数 | 用现有 outlook 补预警原因及充电车数，修复文字定位追问。Hive 目前由应用限制读取，未完成生产级存储权限隔离 |
| #3 前端 | 五路由、实时对比、预测页、问数交互 | 补 P1 摘要、网格四步详情、来源浮层和地图要求。与 #2/#4 统一模式提示并复测 |

开发计划中的统一入口尚未上线。正式数据库迁移、跨版本 Hive 发布、整合版停机验收、换机演练和 GitHub 发布均未在本步骤执行。详见[逐项核查与执行顺序](系统任务书逐项核查与执行顺序.md)。
