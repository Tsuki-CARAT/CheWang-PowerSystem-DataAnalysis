# 车桩网问数服务

在已配置的运行目录 `work/agent30` 启动 `启动课设.cmd`。正式问数位于 [8197/chat](http://127.0.0.1:8197/chat)，服务端为 8319，`--no-model` 仍可查询历史预测归档。开发副本 `work/final-integration` 尚未配置独立凭据和依赖，详见[操作说明](../../本机联调.md)。

8197 与 8198 上的问数均读正式库，演示实时画面会独立循环。正式 slot73 的最后负荷是 170,906 kW。问数回答的 `stale` 只描述正式回放来源。预测负荷可以按网格查四步，预警原因、预测车数和文字定位追问仍待补齐。已验证范围见[问数实证](../../delivery/智能问数数据来源核验.md)。

## 阶段 2 入口

[真实 SQL 开发与验收说明](STAGE-02.md) 包含只读账号、新机配置、时限、SQL 复跑与答辩步骤。当前电脑已配置独立只读账户，历史问数直接连接本机 MySQL。新机须先完成只读授权。旧对话不补写 SQL，请新建对话查看新版查询过程。

## DeepSeek

在本目录的 `.env` 第一行等号后填写自己的 API Key。新机器可自行创建 UTF-8 文件，内容如下。

```dotenv
DEEPSEEK_API_KEY=
DEEPSEEK_MODEL=deepseek-v4-flash
```

保存后下次请求生效。密钥只应出现在服务端本地文件中，禁止提交或随项目打包。[服务状态](http://127.0.0.1:8319/api/v1/agent/tools) 中 deepseek_configured 只表明本地存在可读取的配置，不能证明余额、权限或连通性。

高频问题优先使用参数化 SQL 模板。未识别指标或请求充电负荷日内最大值、最小值及有效时段均值时，可将当前问题及必要的元数据发往 DeepSeek，可能产生费用。请勿输入敏感信息。日内统计补充 SQL 需要同时通过 AST、表列、参数、结果形状与业务范围检查。模型不可用时可降级到有明确口径的模板。数值和结论以实际查询为准。

## 阶段 0 与阶段 1

[基线、数据口径与验收说明](STAGE-01.md) 收录数据表、支持范围、联动参数、已知限制与本地回退边界。运行时需要保留仓库内的 `implementation/data-platform/hbase/street_dim.csv`，服务只取其中的区名、街道全名与五位代码。历史业务数值现由独立 MySQL 只读查询提供，实时与预测沿用 8320。

## 阶段 3 主子智能体

阶段 3 已接入 DeepSeek 主管规划和受控子 Agent 执行。`planning.py` 先锁定本地词典中的日期、地域、指标和时段，再让模型选择已注册工具。`orchestrator.py` 对计划做 Pydantic、工具、依赖、范围和口径校验，按依赖执行并记录逐步事件。模型失败时仅使用可证明口径的规则降级，不能安全拆分的问题会要求澄清。

多步结果从真实工具返回值确定性合并。预测与实测差值使用同目标时段的可评分样本，实时对账使用同回放窗口离线值。`trace.plan`、`trace.events` 和 `trace.sqls` 用于审计，`/api/v1/chat/runs/{run_id}/events` 提供 SSE 事件，Chat 页面显示结构化计划摘要。详见 [阶段 3 说明](STAGE-03.md)。

## 当前功能

大屏将 /api/v1/chat 和 /api/v1/agent 转发给 8319，历史查询通过只读 SQL 执行，回放通过 8320 的固定 GET 接口读取。旧版预览仅供隔离测试。可在“查询过程”查看真实请求、来源与状态。

## 阶段 4 集群接入

阶段 4 的 Docker Desktop 设置为 10 GB。HBase 通过 `cpw-hbase-rest` 的 18080 读取，支持登记的 RowKey Get 和单街道、单日有界扫描。管理端口不用于业务数据查询。

Hive 问数读取 `cpw_agent_ads` 的六张 ORC 快照表。注册的 Hive 和 HBase 快照源于同一份正式 MySQL ADS。独立数仓的 `cpw_ads` 与问数库用途不同，问数快照验证不能替代全量数仓重跑。

| 问题示例 | 来源 |
|---|---|
| 充电桩数量最多的5个区 | 按登记桩数降序取前五，静态档案允许直接查询 |
| 9月1日到5日各天充电桩数量最多的5个区 | 校验每天的行政区集合后分日取前五，可切换日期 |
| 哪一天的电量最高 → 课程7天 → 嘉定区 | 给出极值日、第二高日期及差额，有并列时说明并列 |
| 杨浦区9月6日18点充电负荷 → 浦东新区呢 | MySQL 分区曲线，支持简单追问 |
| 桃浦镇的桩数 | 区内街道日统计，按所属区与街道全名匹配 |
| 杨浦区长海路街道全天充电负荷曲线 | 街道 96 点分时曲线 |
| 负载率不超过百分之一的网格有几个 | MySQL 对快照表直接计数，排除缺测及无定义值 |
| 浦东新区和杨浦区的桩数对比 | 区日汇总，按查询结果计算差值 |
| 实时负荷 | 课程 ODS 回放保存的最后窗口，断流时明确标记 |
| 2026-09-07 正式模型v5 网格100_119 slot72未来四个时段预测负荷 | 读取 v5 四步预测归档，输出 slot73–76 |

课程口径的“18点”取截至 18 点的第 72 时段，大屏 HH:MM 表示时段起点，17:45 同样取第 72 时段。缺测值保留为空。

### 登记桩数与逐日查询

课程数据的 `01-数据/dim/pile_info.csv` 按桩编号登记，只有建设年份。由网格编号关联 `sh_grid_500m.csv` 可核对所属行政区。历史汇总表每天使用同一份设备档案，`pile_cnt` 统计全部登记桩，`normal_pile_cnt` 只统计档案中状态正常的桩。不能据此推断每天新增、退役或实时在线的桩数，也不能把多天的桩数相加当作设备总数。

逐日行政区排名支持登记桩数、正常桩数和日充电量。多日排名未说明是否逐日时，先追问。一条只读 SQL 按日期、指标降序及区名升序读取全部候选行，服务端校验每一天的行政区集合后，逐日取前 N 行。`trace.daily_rank` 记录实际读取和返回的行数，`trace.partitions` 记录所查分区。没有唯一日期时不自动定位到某一天。

聊天和分析面板共用 `answer`、`answer_parts` 和 `insights`。比较基于未舍入的实际读数，日充电量最多显示四位小数。缺少比较依据时不从图表形状推测结论。

在问数目录运行 `.venv\Scripts\python.exe check_daily_rank.py` 可直接核对档案、区日汇总、单日查询与极值日下钻。在 `preparation/dashboard/web` 下运行 `node tests/chat-grounded-answers.mjs` 可验证真实问答、两栏文字和分日切换。

历史回答可展开并复制实际执行 SQL，实时和预测展示网关请求，HBase 展示 REST 来源。会话和运行状态保存在内存中，服务重启后清空。浏览器仍会保留旧对话，验收时请新建对话。

## 阶段 5 Hive、HBase 与联合问答

阶段 5 已将 HiveServer2 真实 ORC 快照接入正式问数，并把 Hive、HBase、MySQL 历史、实时回放和预测归档统一纳入受控多源计划。计划、执行事件、SQL 与各源真实行保存在 `trace.plan`、`trace.events`、`trace.sqls` 和 `source_results`。阶段 5 的结构、限制和复跑方式见 [STAGE-05.md](STAGE-05.md)。真实集成验收脚本是 `check_stage05.py`。

## 阶段 6 展示与联动

阶段 6 在 Chat 页面分别展示多源子结果，保留真实图表、表格、来源状态、来源表、分区、耗时和定位链接。查询过程面板增加执行事件列表，四源联合回答不会把各源压缩成无法追溯的一张摘要表。阶段 6 说明与浏览器验收命令见 [STAGE-06.md](STAGE-06.md)，测试脚本为 `preparation/dashboard/web/tests/chat-stage6.mjs`。

## 阶段 7 全系统验收

阶段 7 已真实启动 Kafka 与 Flink，处理两个相邻真实 ODS 窗口并完成 MySQL 逐网格对账。Docker 保持 10GB，有限回放结束后 realtime API 如实显示 stale。详细运行记录、告警计数和资源边界见 [STAGE-07.md](STAGE-07.md)。

### 追问卡片协议

当问数无法安全确定指标、行政区、街道、网格、日期或时段时，`/api/v1/chat/sessions/{session_id}/ask` 会继续返回 `status=clarify`，并附带结构化的 `clarification` 对象。对象包含 `question`、`detail`、`hint`、`missing` 和受控 `options`。选项只来自登记的业务指标、真实行政区/街道维表或课程日期范围，不携带查询结果。

大屏会在主输入框上方显示追问卡片。选项点击和卡片内的自定义回复都会把原问题与补充条件合并后再次提交，以保持会话上下文。追问编辑时主输入框只读，支持发送、收起、跳过、取消和 Esc 操作。草稿和取消/跳过状态保存在当前浏览器历史中。

前端真实联调可运行 `npm run test:chat-followup`，它会验证卡片展示、卡片内输入、原问题上下文保留和取消操作。

## 分阶段验收与当前复核

在已配置的问数目录运行 `.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider` 检查问数单测。整合版九类问题、历史恢复和连续问答见[专项结果](../../delivery/requirements-audit/agent-requirement-cases-v3.log)及[浏览器证据](../../delivery/requirements-audit/browser-extra.json)。

下列命令仅用于追溯早期阶段，部分脚本仍预期 Hive/HBase 不可用。不要把这些预期用作当前联调验收条件。涉及真实模型的联调可能产生费用。

```powershell
.\.venv\Scripts\python.exe -B -X utf8 check_stage01.py
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider test_resolver.py test_sql_guard.py
.\.venv\Scripts\python.exe -B -X utf8 check_stage02.py
.\.venv\Scripts\python.exe -B -X utf8 check_gateway.py
.\.venv\Scripts\python.exe -B -X utf8 check_stage03.py
.\.venv\Scripts\python.exe -B -X utf8 check_stage04.py
node ..\dashboard\web\tests\chat-sql.mjs
```

[接口文档](http://127.0.0.1:8319/docs) 由 FastAPI 生成。
