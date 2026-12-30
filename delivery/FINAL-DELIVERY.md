# 车桩网数据与模型交付指南

**版本 2026-12-29 · 本机教学部署 · 数据/模型负责人交付**

## 1. 阅读与使用顺序

1. 先阅读本指南及《接口数据字典与调用示例.md》。
2. 原电脑已有环境时，只检查服务状态。不要重建数据库。
3. 新电脑按第 4 节准备 Docker Desktop、Java 17、Node.js、主机数据路径和安全迁移的密钥。
4. 前端或 Agent 联调先调用 GET。PATCH 会写库，POST 推理会占用 GPU，分别按负责人职责验证。
5. 01 文档与工具包包含源码、Compose、API 契约、只读工具和正式模型文件。02 模型包包括权重和发布/评估存档。03 数据包包含 29 个 DIM/ODS 原始文件，未压缩约 3.71 GB。每包旁有 SHA-256 清单。

本 GitHub 分支直接保存可检出的源码、模型产物、数据和结果。文中 01/02/03 ZIP 名称对应本机 outputs/最终交付-数据与模型 下的可选压缩包，仓库不重复提交这些 ZIP。

本包不是跨机器一键安装包。Docker 还依赖镜像、named volume、主机数据盘和安全凭据。本包排除密码、secret、虚拟环境、数据库物理文件和临时缓存。

## 2. 本机核验结果

交付制作时，14 个 cpw Docker 容器状态为 healthy，统一 API 8320 可读。对 19 个只读 GET 路径实测均返回 HTTP 200，包括历史、实时、v5 预测、full82 outlook。未触发 GPU POST 批量计算。

- 历史数据日期范围 2026-09-01 至 09-07。
- 正式模型为 cpw-swin-v5，release 为 cpw-dws-v5-20260907-63dc369943ed。
- full82 保留为课件三域输出、研究和实验对照，没有替换默认 v5。
- Kafka/Flink 使用课程 ODS 派生确定性回放，不是现场采集。最后窗口超过超时显示 stale 属于预期。
- 数仓隔离重跑已验收。Hive/Spark 正式跨版本切换未执行。
- API 有两个实时 PATCH 写接口，联调时健康检查只使用 GET。
- 8197 联调 UI 连接 8320。智能问数仍连接预览服务 8318，#2 和 #3 还需各自完成交接事项。

## 3. 交付内容

| 包 | 内容 |
|---|---|
| 01-文档与工具.zip | 说明、项目源码/配置、API、验收工具、契约和正式模型权重 |
| 02-models.zip | v5 运行依赖、82 通道实验权重、指标、v4 对照、预测 ADS 和四步回放 |
| 03-data.zip | 原始 DIM/ODS 输入数据 |
| ZIP 旁 .sha256 | 包内文件逐一 SHA-256 |

full82 的高容量可重建训练缓存没有打入模型包。保留了正式和 course82 权重、评估及四步回放存档，因此归档结果可检查。要从头重训 full82，需用数据和归档代码重新生成对应缓存。正式 v5 所需 dws-h1/panel 输入快照已放入模型包。

## 4. 环境配置与启动

### 4.1 原机器现有环境

Windows 10/11、Docker Desktop Linux 容器模式。Compose 使用 E:/CPW-Docker-Data 持久路径。先检查 Docker Desktop 和原有数据目录、secret 是否存在，再进入 implementation/data-platform。现有容器健康时不需重复执行。需要恢复服务时执行：

    docker compose --project-name cpw-data-platform --profile spark --profile hbase --profile kafka --profile flink up -d
    docker ps --format "table {{.Names}}	{{.Status}}"

不要对已有 NameNode 数据运行格式化，不要删除 Docker volume，不要执行 down -v。不要把另一个空目录当作恢复数据。

统一 API 进入 implementation/history-api，确认现存 .venv、同级前端 worktree 及 Node 依赖。API 未启动时查看 README 和 start.ps1，再运行：

    powershell.exe -NoProfile -File .\start.ps1

GPU worker 由 preparation/model/start-dws-api.ps1 启动。仅在 8014 空闲，且 GPU venv 和 release 文件完整时启动。8320 报告正式 release 就绪时不要再启动第二份。

### 4.2 新环境依赖

Docker Desktop 使用 Linux containers。自定义 HBase 镜像构建需 Java 17/JDK。Spark、Flink、Hive 的 Java 17 在容器中。Node/Vite 仅供前端源码联调。Python API、GPU 训练、Kafka 客户端用互相隔离的环境。

| 环境 | 用途 | 现项目配置 |
|---|---|---|
| API | 8320 历史/实时/预测网关 | implementation/history-api/.venv，Python 3.12 |
| GPU | 8014 Swin-MoE 推理与训练 | 项目根 .venv-cpw-model，Python 3.9、PyTorch 2.7.1+cu118、NumPy 2.0.2 |
| Kafka CLI | 回放和消息验收 | implementation/data-platform/kafka/.venv |
| Java | Hive/Hadoop/HBase/Flink | JDK 17 |

API 需要新建 venv 时：

    cd implementation/history-api
    uv venv --python 3.12 .venv
    uv pip install --python .venv/Scripts/python.exe -r requirements.txt

首次联网安装需有软件源和下载授权。不要把 API 依赖装进 GPU 环境。

首次部署和恢复已有数据必须分开。初次部署前备份源数据，按项目配置准备 E 盘数据目录和三个 secret 文件。应用/Hive 初始化脚本要求 48 位小写十六进制随机口令。数据库 init 脚本只会在空 MySQL 数据目录执行。绝不能对已有库执行重置/删除。密钥由管理员安全注入，不能写进 Git、交付包、聊天、命令行历史或截图。本包不携带密钥。

### 4.3 本机端口

| 端口 | 服务 | 用途 |
|---:|---|---|
| 8320 | FastAPI | 统一 API、/docs |
| 8014 | GPU worker | 网关内部调用 |
| 8197 | Vite UI | 前端联调 |
| 8318 | Agent 预览 | 当前仍是预览 |
| 13306 | MySQL | 本机客户端 |
| 11000 | HiveServer2 | 映射容器 10000 |
| 19092 | Kafka | 本机客户端 |
| 18081 | Flink UI | 作业状态 |
| 16010/16030 | HBase UI | 管理页 |
| 19870/18088 | HDFS/YARN UI | 状态页 |

服务绑定本机回环地址，不等于可被其他电脑访问。HBase 当前没有宿主机业务 Thrift/REST 接口。

## 5. 数据流和数据怎么用

### 5.1 离线层

原始 DIM/ODS 数据覆盖 2026-09-01 至 09-07，上海本地时间，每天 96 个 15 分钟槽。ODS 含 vehicle、pile、power 三侧事实流；DIM 提供网格、行政区、街道、容量、站点和桩型画像。

- ODS 原样落地、核文件摘要、分区、行数。
- DIM 对齐标识和静态画像。当前源站点/单桩容量资料存在差异，保留差异记录。
- DWD 完成多源按网格和时间对齐，保留质量及缺报线索。
- DWS 固定模型输入三域 82 通道，网侧 3、桩侧 49、车侧 30。
- ADS 为大屏预聚合，包括网格事实、热图、街道/区排名、供需缺口、质量和 KPI。
- Hive 保存离线数仓，Spark 执行加工，MySQL ADS 是历史和预测 API 的主要读取源。

总体规模约 28,110 个全量网格、5,000 个有桩网格、56,708 根桩、11,401 个站和 226 条街道。有桩网格日明细 480,000 行，七日 3,360,000 行。精确原列和每个通道顺序参见数据字典与 feature_contract.json。

### 5.2 单位、时间和缺失

| 字段 | 含义 |
|---|---|
| charge_load、station_load、pv_gen、capacity_kw | kW 功率/容量 |
| energy_kwh | kWh 时段电量 |
| load_ratio | 无量纲比例，0.9 是 90% |
| veh、chg_veh | 车辆流量和充电车辆数 |
| slot | 业务 1–96；历史聚合接口 slot=0 常代表全天 |
| time_idx | 连续 15 分钟索引，不等于 slot |

0 表示真实零，NULL 表示缺测，dirty 表示异常整行遮蔽。不能将缺报填成零。无桩网格负荷按业务定义为零。H1 首步有验证误差区间，后续步和跨日缺测没有区间时按无区间展示。公开推理将输入缺失映射到对应输出 NULL；dirty=true 将整个网格遮蔽。

### 5.3 实时和 HBase

Kafka 主题接收课程 ODS 的 10 秒节拍回放。Flink 去重、窗口聚合并做阈值预警，结果落 MySQL 实时表和 Kafka 输出主题。单节点教学配置，没有高可用、生产采集器或跨系统原子事务。回放结束后 stale 是有限数据源的准确状态。

HBase 用导出的稀疏历史数据按 RowKey Get 或有限前缀 Scan。当前 FastAPI 主历史路径读取 MySQL ADS。HBase 管理页可以看状态，业务读写需 Docker 网络内客户端。

## 6. 模型版本的用途

正式 v5 release 是 cpw-dws-v5-20260907-63dc369943ed，输入 82 通道，worker 8014，网关 8320。正式 ADS 和默认大屏使用 v5。冻结回放 480,000 个键中有 451,070 个可评分负荷样本，WAPE 39.9006%、MAE 8.3198 kW、RMSE 19.7602 kW；格时均值基线 WAPE 46.0838%。这是课程回放指标，不承诺生产泛化。

新 full82/course82 用于课程要求的三域完整输出、通道追溯、多任务实验、后续优化和四步递归演示。共同样本负荷 WAPE 只略好于 v5，车辆输出缺失与排队预警并未全面胜出。因此 default 仍为 v5。归档实验须显式 outlook 参数 model=full82，不写正式 ADS。升正式版需完整重评缺失、车数和预警表现并走独立发布审批。

## 7. API 使用

基础 URL 是 http://127.0.0.1:8320/api/v1。Swagger UI 是 http://127.0.0.1:8320/docs。用 GET 检查 HTTP 状态、meta.status 和 source，不能把不可用响应换成 0 或预览值。日期推荐 YYYY-MM-DD。

Python 只读例子：

    import requests
    base = "http://127.0.0.1:8320/api/v1"
    r = requests.get(base + "/kpi", params={"dt": "2026-09-07"}, timeout=10)
    r.raise_for_status()
    payload = r.json()
    print(payload["data"], payload["meta"]["source"])

绝大多数响应以 data/meta 封装。历史和预测 ADS 的 source 为 mysql；预测归档接口会标明 archive。实时页面还要检查窗口时刻和 source_mode/stale。逐端点用途、参数、字段解释和响应样例参见接口数据字典。

两个 PATCH 分别调整有限 P1 实时规则和确认活动告警，会写 MySQL。必须由负责人确认，不是健康测试。POST /forecast/predict 会调用 GPU worker。先用 OpenAPI 和随包样例熟悉契约。输入包含日期、最后输入 slot、grid_ids 和逐格 82 个按固定顺序排列的 features，最多 5,000 个唯一有桩网格。JSON null 保留缺失，dirty=true 遮蔽整格。仅支持已验收的历史上下文，不能称为当前生产预测。

## 8. 故障和验收

API pytest、17.6/17.8/17.9/17.10 对账文件都在包内。只读接口检查脚本也随包提供。Hive/Spark 17.10 为隔离重跑，不能说成已更换正式分区。正式 Hive/Spark 跨版本切换仍未执行。重新回放、导入或切分区会写数据，按各目录 README 先看幂等界限与影响。不要在既有消费组上随手运行带 earliest 的命令。

| 现象 | 检查 |
|---|---|
| Docker 不健康 | Desktop、容器日志、磁盘空间、依赖启动顺序 |
| 8320 不通 | implementation/history-api/.runtime 日志、端口占用、MySQL 与 CA |
| 8014 不可用 | GPU 环境、显卡驱动和固定 release SHA |
| 预测日期 404 | 当前只支持验收日期 2026-09-07 |
| Kafka/Flink stale | 回放结束超过约 8 秒是预期状态 |
| null | 真实缺测或无预测区间时保留空值 |
| heatmap 体积大 | 一次约 5,000 格，避免高频全量轮询 |

## 9. 跨负责人交接

- **数据/模型负责人**：本包说明数据加工、82 通道、正式 v5 与 full82、接口、隔离验收。正式数仓跨版本发布、Agent 四源接入和前端合并没有由此完成。
- **#2 Agent**：接入 8320 正式只读 API，保留 source/meta/trace，完成历史、实时、预测四源和多轮会话、来源追溯。8318 仍是预览，不能宣称正式接入。
- **#3 前端**：Forecast.vue 的适配补丁随包保留。由前端负责人审核和应用，完成四步详情、生产代理、构建和浏览器复测，再提交/推送/合并目标分支。8197 是联调 UI，原预览 8196/8318 仍存在。
- **版本边界**：默认预测/正式 ADS 继续用 v5。full82 是实验/课件模型。Hive/Spark 正式跨版本发布、远端生产化均未完成。

## 10. 本机阶段 5 增量

本机当前 Agent 版本为 0.5.0，已完成真实 Hive/HBase 业务读取和多源问答验收。Hive 使用 `cpw_agent_ads` 隔离 ORC 快照，HBase 使用有界 REST 读取，二者均来自同一份 MySQL ADS 教学快照。阶段 5 代码、支持矩阵、资源边界和验收命令见 [preparation/agent/STAGE-05.md](../preparation/agent/STAGE-05.md)。这项增量不改变本指南中原机器的历史交付记录。

本机 Docker Desktop 内存保持 10GB。Kafka/Flink 未在本机启动，实时问答读取保存的课程 ODS 回放末帧并在断流时标记 stale。没有完成生产级 Hive RBAC、ODS/DWD/DWS 全量重建或跨独立上游一致性证明。API Key 仅由本机服务端配置读取，没有进入代码、报告或交付文档。

阶段 6 已完成问数页面的多源分别展示、计划和执行事件、来源表与分区追溯、真实状态徽章及独立大屏定位。实现和验收见 [preparation/agent/STAGE-06.md](../preparation/agent/STAGE-06.md)，浏览器脚本为 `preparation/dashboard/web/tests/chat-stage6.mjs`。该阶段保持 `stale`、空结果和不可用状态的真实表达，没有为了视觉效果修改业务状态。

阶段 7 已启动 Kafka/Flink，并用真实课程 ODS 连续回放slot71和slot72。两个窗口全部消费和落表，5,000格逐行核心字段对账均在1e-6容差内零差异。完整结果、告警统计、资源和边界见 [preparation/agent/STAGE-07.md](../preparation/agent/STAGE-07.md)。Kafka/Flink为单节点教学配置，有限回放完成后实时状态按真实数据年龄显示 stale。

## 11. 参考文件

接口数据字典与调用示例.md；implementation/data-platform/README.md；implementation/data-platform/warehouse/17.10-离线数仓分层重跑与一致性验收.md；implementation/history-api/17.6、17.8、17.9；preparation/model/Swin-MoE-v5.md；preparation/model/Swin-MoE-82通道对齐与验收.md；preparation/model/feature_contract.json；任务书、扩展要求、P1-P4 PPT。


