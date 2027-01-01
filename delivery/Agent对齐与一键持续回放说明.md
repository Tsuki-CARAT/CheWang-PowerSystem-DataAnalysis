# Agent 版本对齐与一键持续回放说明

## 1. 当前交付范围

### 新增 5 秒快速演示

按最新确认，新增 `启动5秒快速演示.cmd`。双击后会安全停止当前隔离演示，再以快速模式启动，继续使用 http://127.0.0.1:8198/realtime 。`启动持续回放.cmd` 保留完整 10 秒采样模式，两者会替换当前隔离演示作业。首次启动需要加载源文件和提交作业，可能等待数十秒。稳定运行后的窗口切换目标为 5 秒。

快速模式每个源 15 分钟窗口使用 1 次等值采样，减少重复展开的数据量。车辆数不再除以 90 后重复累加，直接发送该源窗口总量。均值指标使用该源窗口的值，缺测处理保持原样。每窗实际发送约 5.8 万条车、桩、网消息，仍经过 Kafka、Flink 聚合和 MySQL 事务落库。完整模式每窗仍为 90 次、每次相隔 10 秒的逻辑采样，用于演示课程的完整采样链路。

生产者等待真实 Flink 落库后才进入下一窗口，若处理耗时不足 5 秒则等待剩余节拍，若处理超时则如实延迟。没有将预先计算的值按计时器直接写入实时结果表。

页面新增实际消费进度，数据来自 Flink 接受业务消息后的计数。`demo_ingest` 只存储演示窗口的计划消息数、实际消费数、源时段、采样模式和时间。生产者提供计划数，实际消费数与完成时间由 Flink 更新。完成前会核对实际计数等于计划计数。该表不会更新正式实时表的新鲜度。

演示页面每秒读取一次实时接口，地图只在完整窗口变化时刷新。接口 `data.demo.ingest` 中包含 `expected_records`、`received_records`、`percent`、`sample_interval`、`target_seconds`、`phase` 等字段。`phase` 为 `complete` 代表对应窗口已经完成真实落库。

已实测连续 12 个窗口，落库间隔平均 5.003 秒，最短 4.947 秒，最长 5.075 秒。三项对账差值为 0，正式实时数据摘要一致。结果位于 `delivery/local-integration/fast-5s-acceptance.json`。这是本机短时测量结果，系统负载变化可能增加延迟。

### DeepSeek 配置位置

密钥由实际运行目录的 `preparation/agent/.env` 读取。本机运行目录为 `work/agent30`。新开发副本不带密钥文件，按[本机联调](../本机联调.md)使用示例配置。已有文件请勿覆盖，不要把密钥放进 README、截图、前端或聊天。

保存后无需重启，下一次问答会重新读取 `.env`。访问 http://127.0.0.1:8197/api/v1/agent/tools ，`deepseek_configured` 为 true 代表读取到格式有效的配置，还需用问答页面验证供应商鉴权、模型权限、余额和网络。单靠该字段不能证明实际模型调用成功。

最新配置检查已返回 `deepseek_configured=true`。随后已实际发起四源联合问答，执行轨迹中的 `trace.plan.method` 为 `deepseek-v4-flash`，四个数据源与汇总步骤均成功。本机密钥、模型权限和网络已完成过实际规划请求，没有输出密钥。该验收覆盖一次多源规划，不能代替所有问题的模型能力测试。正式智能问数页面为 http://127.0.0.1:8197/chat ，演示页面中的智能问数也连接该正式 Agent，查询正式数据。

本机以同学上传的 `release/shanghai-cpw-agent-complete-20261230` 为基线，提交为 `26521fec6629bf5757910fff6aa08b66495934e3`。

本机工作分支为 `local/cpw-agent30`，目录为 `work/agent30`。此次适配在该独立工作树内完成。主工作区、原有前端工作树、正式 GPU 环境均保留。新增改动尚未提交、尚未推送 GitHub。

此次工作包括版本和 LFS 完整性核验、Agent 与四数据源联调、正式大屏启动、隔离持续回放、启动和暂停恢复脚本、实际运行验收与交接说明。

## 2. 现在从哪里打开

| 入口 | 地址 | 数据含义 |
| --- | --- | --- |
| 正式大屏 | http://127.0.0.1:8197/ | 本机正式 ADS、v5 预测和 Agent |
| 正式实时监测 | http://127.0.0.1:8197/realtime | 正式 `cpw_app` 的最后完整回放窗口，保留真实断流状态 |
| 智能问数 | http://127.0.0.1:8197/chat | 新分支 Agent，经只读账号和受控工具查询正式数据 |
| 持续演示 | http://127.0.0.1:8198/realtime | 隔离 `cpw_demo`，循环展示 slot69～slot73 |
| Flink 管理 | http://127.0.0.1:18081/ | 同时查看正式和演示作业 |

演示页面的历史、预测及智能问数仍查询正式数据。因此，演示实时窗口可能正在 slot69，而智能问数回答正式库的 slot73。按用户最新要求，已移除底部固定提示横条，保留实时面板内的来源标识和采样进度。需要讲解循环实时变化时使用 8198，需要讲解正式归档与 Agent 时使用 8197。

智能问数数据来源、实际 SQL、六类问数及独立对账结果详见同目录 `智能问数数据来源核验.md`。课程数据资料明确包含人工构造和异常注入，应说明为课程数据回放，不能宣称接入上海现场当前采集数据。

## 3. 日常操作

先打开 Docker Desktop，等待引擎就绪。进入 `work/agent30` 目录。

1. 双击 `启动课设.cmd`，启动正式大屏和 Agent。
2. 快速演示选 `启动5秒快速演示.cmd`，完整采样选 `启动持续回放.cmd`。两者都检查正式服务并替换当前隔离演示，然后打开 8198。只查看时直接访问页面。
3. 双击 `暂停持续回放.cmd`，暂停隔离生产者并取消隔离消费者，保留最后完整窗口与演示页面。
4. 双击 `恢复持续回放.cmd`，重新提交隔离作业，从新的逻辑周期恢复。未完成的采样窗口会跳过，避免产出部分窗口。
5. 双击 `停止持续回放.cmd`，停止生产者、取消演示作业，并核对正式实时表是否变化。页面保留，可以展示真实断流。

暂停或停止后，最后更新超过 8 秒，页面应显示“断流”。完整窗口与告警会保留。该行为用于演示断流检测。恢复需要重新读取课程 ODS，再完成窗口聚合，期间旧完整窗口可能暂时仍显示断流。

彻底关闭演示 API 和演示前端可以在当前目录运行下面的命令。它保留演示库与日志，便于后续重新启动。

```powershell
& .\preparation\agent\.venv\Scripts\python.exe .\tools\realtime_demo.py shutdown
```

管理命令支持重复检查，遇到其他程序占用演示端口会停止并提示。不要结束整个 Docker Desktop，也不要停止名称以 `lightning-` 开头的其他项目容器。

## 4. 数据流与隔离边界

```text
课程 ODS CSV
  → 三条 cpw-demo-* Kafka 输入主题
  → CPW-DEMO-15min Flink 作业
  → cpw_demo 的实时表和告警表
  → 8322 API
  → 8198 Vue 大屏
```

正式作业继续使用 `CPW-P3-15min`、原来的 `cpw-power`、`cpw-vehicle`、`cpw-pile` 输入主题及 `cpw_app` 业务表。

| 资源 | 正式链路 | 演示链路 |
| --- | --- | --- |
| 数据库 | `cpw_app` | `cpw_demo` |
| MySQL 实时账号 | `cpw_app_user` | `cpw_demo_user` |
| Flink 作业 | `CPW-P3-15min` | `CPW-DEMO-15min` |
| Kafka 输入 | `cpw-power`、`cpw-vehicle`、`cpw-pile` | 对应的 `cpw-demo-*` 三主题 |
| Kafka 输出 | `cpw-window-agg`、`cpw-alert` | `cpw-demo-window-agg`、`cpw-demo-alert` |
| 检查点目录 | `/checkpoints/cpw` | `/checkpoints/cpw-demo` |
| 网关端口 | 8320 | 8322 |
| 前端端口 | 8197 | 8198 |

演示账号只拥有 `cpw_demo` 内的读写和过程调用权限，以及正式库两个 ADS 表的 SELECT 权限。维度和离线对账通过只读访问正式 ADS 完成。演示账号没有正式库 INSERT、UPDATE 或 DELETE 权限。

演示数据库只保留最新完整窗口、5000 条网格结果及该窗口告警。窗口写入在单个事务中替换，防止循环数据无限累积。停止不会删除正式数据，也不会删除模型或课程 ODS。

演示主题设定 1 小时保留期和每主题约 128 MiB 的保留目标，分段约 32 MiB。Kafka 分段清理存在延迟，实际瞬时占用可以更高。默认发送目标上限为每秒 30000 条，Flink 和 MySQL 与正式链路共享现有容器，演示会增加 CPU、内存和磁盘负载。

## 5. 循环时间和指标的含义

循环源固定为课程 `20260907` 的 slot69～slot73，即 17:00～18:15，范围为 5000 个有桩网格。

每条消息都带有递增的逻辑 `event_ts`，同时保留 `source_event_ts`、`source_slot` 和 `demo_cycle`。逻辑时间用于 Flink 的事件时间计算，业务页面显示原始课程窗口。因此 slot73 后可以回到 slot69，Flink 的逻辑事件时间继续向前。

每次恢复使用新的消费组，从当前最新偏移开始，逻辑时间推进到新的完整循环。消费者不回读此前的部分采样窗口。

默认采样间隔为 10 秒，每个 15 分钟源窗口展开为 90 个采样点。为缩短演示等待，发送按每秒约 30000 条加速执行，并非现实墙钟中的 15 分钟。实际完成时间取决于机器负载，通常需要数分钟完成一个窗口。

测试还使用过 90 秒采样间隔，即每窗 10 个采样点。该参数只用于加速集成验收。展示课程 10 秒采样要求时使用默认参数。

充电负荷按样本均值聚合，车辆数按源时段总量均分后累加，SOC 按车辆权重计算，桩侧沿用现有聚合规则。缺测仍保留 NULL，不以 0 填充。每个窗口与同范围正式 ADS 的负荷、车辆、充电车辆进行对账。

`last_update` 由 Flink 实际接受业务事件及完成窗口时更新。控制水位线消息不会伪造新鲜度，HTTP 轮询也不会更新数据库时间。持续回放不保证组件故障时页面永远显示运行中，真实故障仍应显示断流。

## 6. 数据库版本对齐结果

本机正式数据库已具有同学新备份中的 slot73，因此没有导入 SQL，也没有覆盖现有数据库。18 张表的计数与 `delivery/results-20261230.json` 一致。

| 核心结果 | 本机核对值 |
| --- | --- |
| 最新正式窗口 | 2026-09-07 18:00～18:15，slot73 |
| 正式实时窗口 | 5 |
| 正式实时网格记录 | 25000 |
| 正式告警记录 | 5173 |
| 最新全市充电负荷 | 170906 kW |
| 正式预测网格记录 | 480000 |
| 正式历史网格记录 | 3360000 |

LFS 校验、30 个课程数据文件校验和交付模型结果校验均通过。最新数据库备份 SHA-256 与同学清单一致。

```text
d24e4fe36ab2138d0a0ef8f7dff5079eda4fcf29c4395a287283ab73d4f442a1
```

如后续在其他机器恢复数据，应先备份或使用独立空库，使用带有 `20261230` 后缀的备份。切换 Git 分支本身不会更新 MySQL。

## 7. 环境与密钥

本次新增隔离环境位于 `preparation/agent/.venv`，Python 3.12。Agent、历史 API、演示管理程序共用该新环境。原有 `.venv-cpw-model` GPU 环境保持原样，8014 健康检查实际返回 `cuda`。

本机 Node 为 24.11.1，Java 编译目标为 17，Flink 为 1.20.2，Kafka 为 3.9.1。Node 依赖使用前端 `package-lock.json`。本机 Python 环境锁定位于 `preparation/agent/requirements-local-lock.txt`，其中包含 API 所需的 NumPy、orjson 和 Kafka 客户端。

需要重建新 Python 环境时，先进入当前工作树，再执行下面的命令。它们不会修改 GPU 环境。

```powershell
uv venv --python 3.12 preparation/agent/.venv
uv pip install --python preparation/agent/.venv/Scripts/python.exe -r preparation/agent/requirements-local-lock.txt
Set-Location preparation/dashboard/web
npm.cmd ci
```

启动器只启动本机已经配置好的 `cpw-*` 容器，不会自动创建缺失数据库或覆盖 Docker 存储。现有 Flink TaskManager 有两个槽位，正式与演示作业各使用一个。换机部署还需按 `implementation/data-platform/README.md` 准备 Docker 平台、Java 17、Git LFS 和模型环境。

凭据保存在 Git 忽略的 `implementation/data-platform/secrets`，MySQL CA 位于 API 的 `.runtime`。不要把这些文件发到群里或提交 Git。

首次联调时尚未配置 DeepSeek 密钥，随后已识别到 `.env` 配置，并实际验证 DeepSeek 四源规划成功。规则规划、只读 SQL、Hive/HBase 查询和多源展示均可用。本工作树 `preparation/agent/.env` 为本机配置文件，换机时可将 `.env.example` 复制为 `.env` 后自行填写密钥。无需把密钥发到聊天中。

```dotenv
DEEPSEEK_API_KEY=在本机填写自己的密钥
DEEPSEEK_MODEL=deepseek-v4-flash
```

保存后下次问答请求会重新读取配置。是否成功调用还需检查供应商模型可用性、余额和网络。缺密钥或供应商不可用时，系统会采用规则降级。

## 8. 接口与结果文件

| 接口 | 用途 |
| --- | --- |
| `8197/api/v1/runtime` | 核对正式网关源码工作树，避免端口通了但仍运行旧版本 |
| `8197/api/v1/agent/tools` | 查看 SQL、Hive、HBase 和 DeepSeek 配置状态 |
| `8197/api/v1/chat/sessions` | 创建正式 Agent 会话 |
| `8197/api/v1/chat/sessions/{id}/ask` | 提交问题并得到结果、来源、执行过程 |
| `8198/api/v1/realtime/current` | 获取隔离演示的最新完整窗口、对账差值、告警和实际新鲜度 |
| `8198/api/v1/heatmap?...&source=realtime` | 获取隔离演示网格或行政区热力图 |
| `8198/api/v1/rules` | 获取演示库告警阈值 |
| `8198/api/v1/rules/{id}` | PATCH 演示库可调整的 p1 阈值，保留本机来源校验 |
| `8198/api/v1/alerts/{id}/ack` | PATCH 确认演示窗口告警 |

演示 `realtime/current` 的 `meta.source_mode` 为 `continuous_demo`，`meta.demo` 为 true。`data.demo` 包含逻辑窗口、源窗口、循环轮次和完成序号。`data.slot` 是源业务时段，`data.event_ts` 是逻辑事件时间。`meta.provenance` 会区分正式 ADS 与演示实时表。

正式接口继续使用 `ods_replay`，未改成演示来源。Agent 的正式实时问数也继续识别正式来源。

| 文件 | 内容 |
| --- | --- |
| `delivery/local-integration/alignment.json` | 实际源码身份、18 表计数、最新窗口、Agent 可用性、GPU 健康信息 |
| `delivery/local-integration/` | 本次复制保留的测试结果、浏览器截图与回放验收文件 |
| `implementation/history-api/.runtime/demo/state.json` | 演示 PID、进程创建时间、作业 ID、前后正式表摘要 |
| `implementation/history-api/.runtime/demo/producer.log` | ODS 加载、发送速率、循环与源时段日志 |
| `implementation/history-api/.runtime/demo/api.log` | 演示网关日志 |
| `implementation/history-api/.runtime/demo/web.log` | 演示前端日志 |
| `implementation/history-api/.runtime/demo/acceptance-interval-*.json` | 采样参数对应的窗口对账验收 |
| `work/stage5-acceptance.json` | Hive/HBase/实时/预测联合查询验收 |
| `work/demo-build/` | 从现有 P3 聚合与 ODS 生成器派生的隔离源码和编译产物 |

`tools/prepare_demo_sources.py` 只读取原正式聚合器和 ODS 生成器，输出单独的隔离版本。关键替换匹配异常时会停止，避免上游代码变化后错误编译。原正式 Java 与原生成器源码没有被改写。

## 9. 已完成的验收与边界

Python 综合回归共 208 项通过，另有 292 项子测试通过。前端 11 项基础测试通过，生产构建通过，四数据源卡片、来源、过程展示与跳转的浏览器验收通过。

加速循环验收观察了连续 7 个完整窗口，包含 slot73 到 slot69 的衔接。已观察窗口的三项对账差值均为 0，迟到事件为 0，热力图为 5000 个网格并保留缺测。暂停、恢复、安全停止和停止后断流页面均做过实际操作验证。默认 10 秒采样的复验明细见验收 JSON。

正式实时表的前后核验覆盖窗口、网格、告警、进度和规则。结果摘要一致。核验用于检测本次操作期间的变化，不能代替完整数据库备份。

本次保留一项第三方警告，Starlette 测试客户端提示其 httpx 接口未来迁移。当前测试通过，未为消除警告修改现有依赖体系。

Hive 的 `cpw_agent_ads` 是经 MySQL TLS 只读账号导出的 ORC 课程 ADS 快照。Hive 与 HBase 对账验证的是同一课程快照的不同查询通路，不能表述为重新完成了全量 ODS/DWD/DWS 数仓计算。

最新已完成一次真实 DeepSeek 多源规划与查询展示验收。另经 8198 代理完成六类实际问数，并通过 110 项来源与数值检查。当前未执行长期稳定性压测或系统重启后的全流程实测。

## 10. 负责人交接

### Agent 负责人

需要合并 `source_execution.py` 中保留 v5 模型名的修复，以及 `source_agents.py` 中静态桩档案内部选择有效快照分区的修复。新增回归位于 `test_source_version.py`。测试问句已补充必要的地域、时间和模型信息。

`cpw_agent_api.py` 还增加了源码工作树标识，配合启动器识别旧服务。DeepSeek 密钥由使用者自行配置，不能随代码交付。

### 前端负责人

需要合并 `src/Realtime.vue` 的隔离模式、快速采样与轮次进度显示。`src/App.vue` 中临时添加的底部演示横条已按用户要求移除，不要重新加回。`tests/chat-stage6.mjs` 的联合查询问句也已修正。核心实时接口的既有字段保留，新增 `meta.demo`、`data.demo` 为演示说明字段。

这些改动位于独立工作树，尚未替其他负责人提交或推送。正式联调端口为 8197，演示端口为 8198。不要将演示数据标注成当前真实业务采集结果。

### 数据与平台负责人

新建了独立 `cpw_demo` 库与演示账号，新增五个演示 Kafka 主题及独立 Flink 作业，并启动 HBase REST 容器。正式库没有恢复或追加窗口。Hive 新发布了 `cpw_agent_ads` 独立快照。

本机适配启动器会复用原 GPU 服务。持续回放是本机演示能力，后续发给同学时还需在对方机器按其路径、已有容器、凭据和环境进行部署验收。不要复制自己的密码、`.env` 或整个虚拟环境给他人。
