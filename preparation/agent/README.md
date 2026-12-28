# Agent 服务设计与联调契约

> 版本：0.1.0（准备阶段）  
> 目标：为模型推理、训练数据服务和可视化大屏提供统一的 Agent 编排层。

## 1. 设计目标

- 用一个会话上下文承接用户问题、模型推理和大屏联动。
- 由 Agent 负责意图识别、工具选择、参数校验、结果汇总和可解释性输出。
- 所有工具调用都经过白名单注册、超时和审计，避免模型直接访问数据库或文件系统。
- 以事件流同步大屏。前端只消费稳定事件，不依赖 Agent 内部实现。
- 模型、数据、Agent、可视化四层通过 JSON 契约解耦，便于并行开发和替换实现。

## 2. 运行时分层

```text
Browser / 大屏
       │ REST + SSE
Agent API（本目录）
       ├─ IntentRouter        意图与任务类型识别
       ├─ Planner             生成受约束的工具计划
       ├─ ToolExecutor        白名单、限时、重试、幂等
       ├─ MemoryStore         会话与短期状态
       ├─ ModelGateway        LLM / 预测模型适配器
       └─ EventBus             向大屏发送 run.started / tool.* / run.completed
          │
          ├─ Data API（训练数据、特征、指标）
          ├─ Inference API（预测、解释、置信度）
          └─ Dashboard API（聚合指标与图表快照）
```

## 3. Agent 能力

| 能力 | 工具名 | 用途 | 只读 |
|---|---|---|---|
| 指标查询 | `query_metrics` | 按时间、区域、类别查询聚合指标 | 是 |
| 样本检索 | `search_samples` | 检索与问题相关的样本/特征 | 是 |
| 模型预测 | `predict` | 调用已发布模型并返回预测、概率、版本 | 是 |
| 结果解释 | `explain_prediction` | 返回特征贡献、规则和证据 | 是 |
| 趋势分析 | `analyze_trend` | 比较时间窗口，识别异常或变化点 | 是 |
| 方案推荐 | `recommend_actions` | 基于预测和业务约束生成建议 | 是 |
| 大屏快照 | `get_dashboard_snapshot` | 为大屏提供同一查询下的卡片、序列、排名 | 是 |

默认策略是只读。任何写操作（重新训练、发布模型、修改阈值）都只能生成待审批动作，不能由 Agent 直接执行。

## 4. 工作流

1. `run.created`：校验用户输入、trace_id、权限和数据范围。
2. `intent.detected`：把问题归类为指标查询、预测、解释、趋势或推荐。
3. `plan.created`：Planner 输出最多 6 步的工具计划，每步带 JSON Schema 参数。
4. `tool.started` / `tool.completed`：Executor 调用白名单工具并记录耗时、版本、数据范围。
5. `answer.drafted`：模型只根据工具结果生成答案，禁止补造数字。
6. `run.completed`：返回答案、引用、结构化卡片和可视化事件。
7. 出错时进入 `run.failed`，响应包含可重试性和用户可见的原因。

## 5. 核心 API

### POST `/api/v1/agent/runs`

请求：

```json
{
  "session_id": "s_01H...",
  "message": "查看最近30天各区域的风险趋势，并解释本周上升原因",
  "scope": {"org_id": "demo", "region_ids": ["all"]},
  "options": {"stream": true, "locale": "zh-CN"}
}
```

响应：

```json
{
  "run_id": "run_01H...",
  "status": "queued",
  "created_at": "2026-12-28T00:00:00Z",
  "stream_url": "/api/v1/agent/runs/run_01H.../events"
}
```

### GET `/api/v1/agent/runs/{run_id}`

返回当前状态、结构化结果、引用和审计摘要。

### GET `/api/v1/agent/runs/{run_id}/events`

SSE 事件。事件体统一为：

```json
{
  "event_id": "evt_01H...",
  "run_id": "run_01H...",
  "type": "tool.completed",
  "ts": "2026-12-28T00:00:04Z",
  "data": {"tool": "analyze_trend", "result": {}}
}
```

### GET `/api/v1/agent/tools`

返回工具名、版本、参数 Schema、权限和超时，供前端调试页展示。

### POST `/api/v1/agent/feedback`

```json
{
  "run_id": "run_01H...",
  "rating": 1,
  "tags": ["accurate", "clear"],
  "comment": ""
}
```

## 6. 统一结果结构

Agent 最终结果必须同时包含自然语言与结构化内容：

```json
{
  "answer": "...",
  "confidence": 0.86,
  "citations": [
    {"source": "model", "model_version": "risk-v3", "dataset_version": "ds-20261228"}
  ],
  "cards": [
    {"id": "risk_rate", "type": "metric", "title": "风险率", "value": 0.127, "unit": "%", "delta": 0.018}
  ],
  "series": [
    {"id": "risk_trend", "type": "line", "x": ["2026-12-01"], "y": [0.11], "unit": "%"}
  ],
  "warnings": []
}
```

数值字段必须来自工具结果。缺失、超时或样本量不足时使用 `null`，并在 `warnings` 中说明。

## 7. 状态与安全

- 状态机：`queued → running → waiting_tool → synthesizing → completed|failed|cancelled`。
- 每个 run 绑定 `tenant_id`、`user_id`、`scope`，工具不得扩大 scope。
- 请求体大小、工具步数、单步超时、总耗时均有上限。
- 工具参数用 JSON Schema 校验，字符串做长度限制，禁止任意 SQL、shell、URL 抓取。
- 日志记录 `trace_id`、工具、版本、耗时、状态和错误码，不记录原始敏感字段。
- 模型输出经过事实校验。没有证据的结论必须降级为“不确定”。
- 写操作采用审批 token，审批前只能返回 `pending_approval`。

## 8. 与模型训练和大屏的联调约定

- 数据服务暴露 `/api/v1/data/datasets/{version}`、`/features/query`、`/metrics`。
- 推理服务暴露 `/api/v1/models/{model_id}/predict`，请求包含 `model_version` 和 `feature_schema_version`。
- 大屏订阅 Agent SSE，仅依赖 `cards`、`series`、`warnings` 和 `run.*` 事件。
- 时间统一 ISO-8601 UTC，指标值同时带 `unit` 和 `sample_size`。
- 所有响应带 `schema_version`，当前为 `agent.v1`。

## 9. 验收清单

- 能创建 run、查询 run、订阅 SSE，并在 mock 模式完成一条趋势分析链路。
- 工具白名单和参数校验生效，越权 scope、超长输入和未知工具返回 4xx。
- 结构化结果可直接映射到大屏卡片与折线图。
- 每次模型预测都能追溯模型版本、数据版本和特征版本。
- 失败场景返回稳定错误码，前端能区分可重试与不可重试。

## FastAPI 适配层
cpw_agent_api.py 暴露 /api/v1/chat/sessions/{session_id}/ask、/api/v1/chat/turn、会话状态和 SSE 事件接口。cpw_agent.py 是与本项目口径对齐的 SupervisorAgent 实现。agent_service.py 保留为通用事件总线示例，不作为 CPW 业务路径的默认实现。


