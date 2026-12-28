# 车桩网主子 Agent 设计（P2 智能问数）

## 1. 任务边界

扩展要求明确 P2 采用主子 Agent 架构，支持 Hive、HBase、实时统计和预测结果问答，并支持多轮对话与规划执行。任务书还要求中文问题真实执行、返回图表与结论、可展开 SQL、定位回 P1，且所有模型输出必须经过确定性约束。

本设计把大模型放在两个受控位置。主 Agent 负责意图、槽位、计划和多轮上下文，Hive/HBase/实时/预测子 Agent 负责各自数据源的受限查询。SQL、权限、行数、超时和事实性由代码闸门负责。

## 2. 主子 Agent 拓扑

```text
POST /api/v1/chat/turn
          │
  SupervisorAgent（唯一入口）
  ├─ SlotResolver      词典优先：16 区、226 街道、指标、日期、slot、阈值、TopN
  ├─ IntentClassifier  聚合 / 排名 / 筛选 / 时间 / 对比 / 跳转
  ├─ Planner           生成 1~6 步计划，支持串行依赖和并行无依赖步骤
  ├─ MemoryManager     读写多轮会话状态和引用
  └─ AnswerComposer    结果整形、自动选图、模板结论、定位链接
          │
          ├─ HiveQueryAgent      ADS/DWS/DWD，复杂聚合和跨表查询
          ├─ HBaseLookupAgent    street_15min / street_daily / grid_latest 点查
          ├─ RealtimeAgent       rt_grid_15min / rt_alert，窗口和断流语义
          └─ ForecastAgent       ads_forecast / metrics / series，预测与预警
```

主 Agent 不直接拥有数据库连接。每个子 Agent 注册自己的工具、白名单表、最大行数和超时，工具执行结果必须含 `source`, `table`, `data_version`, `query_ms`, `trace_id`。

## 3. 子 Agent 能力与路由

| 子 Agent | 允许访问 | 典型问题 | 约束 |
|---|---|---|---|
| HiveQueryAgent | `cpw_app.ads_*`, `cpw_dws.dws_panel`, `cpw_dwd.dwd_*`, `cpw_dim.dim_*` | 全市桩数、区排名、阈值筛选、日期对比 | 只读参数化 SQL，10 s，≤500 行 |
| HBaseLookupAgent | `cpw:street_15min`, `cpw:street_daily`, `cpw:grid_latest` | 某街道 96 点曲线、网格详情 | 仅点查/前缀扫描，禁止全表扫描 |
| RealtimeAgent | `cpw_app.rt_grid_15min`, `cpw_app.rt_alert` | 当前窗口负荷、实时状态、告警 | `last_update≤8s` 为 running，超时为 stale |
| ForecastAgent | `cpw_app.ads_forecast`, `ads_forecast_metrics`, `ads_forecast_series` | 下个 15 分钟预测、WAPE、预警网格 | 仅 horizon=1，缺测返回 null，不以 0 代替 |

主 Agent 先做实体路由。一个问题需要多源时生成依赖图，例如“浦东 18 点预测负荷和实时值差多少”可并行拉取实时与预测，再由 AnswerComposer 计算差值。

## 4. 规划执行协议

Planner 输出严格 JSON，不允许自然语言混入：

```json
{
  "plan_id": "plan_x",
  "steps": [
    {"id":"s1","agent":"hbase","tool":"grid_lookup","args":{"grid_id":":grid"},"depends_on":[]},
    {"id":"s2","agent":"forecast","tool":"forecast_next","args":{"grid_id":":grid","horizon":1},"depends_on":[]},
    {"id":"s3","agent":"answer","tool":"compare","args":{"left":"s1","right":"s2"},"depends_on":["s1","s2"]}
  ]
}
```

执行器校验如下。

- 总步骤数最多 6，每一步必须是注册的 `(agent, tool)`。
- `depends_on` 必须形成无环图，步骤参数只能引用已完成步骤。
- 无依赖步骤并发执行，有依赖步骤按拓扑序执行。
- 子 Agent 超时可重试一次，查询超时不重复执行写操作（本项目子 Agent 全部只读）。
- 每步写入审计事件 `plan.step.started/completed/failed`，前端可通过 SSE 展示进度。
- 失败步骤标记 `retryable`，主 Agent 可缩小时间范围或降级到模板，不可静默改口径。

## 5. 多轮记忆

会话状态至少包含：

```json
{
  "session_id":"s_1",
  "scope":{"tenant_id":"demo","user_id":"u_1"},
  "slots":{"region":"杨浦区","street":null,"date":"2026-09-07","slot":72,"metric":"charge_load","topn":10},
  "last_intent":"time",
  "last_result_ref":"run_1",
  "last_entities":["杨浦区"],
  "turns":[{"role":"user","content":"18点杨浦区负荷"},{"role":"assistant","result_ref":"run_1"}],
  "provenance":[{"table":"cpw_app.ads_region_rank","version":"2026-09-07"}]
}
```

词典先解析当前轮，空槽位从上一轮继承。指代词“这里/该区/刚才的街道/再看前五名”只能继承同类型实体。日期、slot、指标和 TopN 的新值覆盖旧值。跨会话不继承敏感 scope。历史只保留最近 20 轮，落盘可用 Redis/数据库，前端 localStorage 仅作展示缓存。

## 6. SQL 生成与六道闸门

1. 解析为单条 AST，拒绝空 SQL、围栏外文本和多语句。
2. 根节点必须是 `SELECT` 或只读 `WITH ... SELECT`。
3. 表名来自各子 Agent 白名单，列名来自对应 schema 白名单。
4. 禁止系统库、`LOAD_FILE`、`SLEEP`、`BENCHMARK`、写入语句、无连接条件的多表查询。
5. 非聚合查询缺少 LIMIT 时 AST 注入 `LIMIT 500`，结果强制截断 500 行。
6. 所有用户值使用命名参数 `:p0` / `%s`，禁止拼接。MySQL 只读账号、10 s 超时和并发信号量是最后一道运行时保护。

部署必须安装 `sqlglot` 并走 AST 校验。准备阶段代码在没有依赖时采用拒绝式轻量检查，绝不把正则检查当作完整安全边界。

## 7. 统一输出与前端联动

```json
{
  "schema_version":"chat.v1",
  "run_id":"run_1",
  "answer":"杨浦区 18:00 充电负荷为 ...",
  "sql":"SELECT ... WHERE xzq_name=:region AND slot=:slot LIMIT 500",
  "rows":[{"p96":"18:00","charge_load":123.4}],
  "chart_type":"line",
  "conclusion":"...",
  "link":{"focus":"杨浦区","street":null,"slot":72,"grid":null},
  "trace":{"path":"template→hbase","tables":["cpw:street_15min"],"query_ms":12,"row_count":1},
  "warnings":[]
}
```

自动选图只依赖结果形状。单值使用 `single`，类目 + 数值（≤15）使用 `bar_horizontal`，时间列 + 数值使用 `line`，其余使用 `table`。结论先用模板生成，最多允许模型润色。润色后必须检查所有数字都能在 `rows` 或确定性派生值中找到，否则退回模板。

## 8. 失败分级

- 生成失败：`AGENT_PLAN_FAILED`，提示更换问法，不展示堆栈。
- 校验拒绝：`SQL_POLICY_REJECTED`，返回具体中文原因，不执行 SQL。
- 数据源超时：`DATA_TIMEOUT`，提示缩小范围并保留重试按钮。
- 断流：`REALTIME_STALE`，保留最近值并标记时间戳，不伪造新值。
- 空结果：`EMPTY_RESULT`，如实返回“没有找到相关数据”。
- 预测不可用：`FORECAST_UNAVAILABLE`，返回 null 和数据时间，不沿用旧预测。

## 9. 安全与验收

- 用户 scope 绑定到每一步，子 Agent 不能扩展行政区、日期和表权限。
- 输入长度 8,000 字、计划 6 步、结果 500 行、SQL 10 s 均硬限制。
- 审计记录 trace_id、agent、tool、表、版本、耗时、状态和错误码，不记录敏感原文。
- 用 `OR 1=1`、`; DROP TABLE`、系统库、未知表、超大 LIMIT、跨表无连接条件做回归测试。
- 用“18 点杨浦区负荷 → 这里再看预测 → 再看前五名”验收多轮槽位继承。
- 用“浦东 18 点预测与实时差值”验收并行计划与确定性差值。
