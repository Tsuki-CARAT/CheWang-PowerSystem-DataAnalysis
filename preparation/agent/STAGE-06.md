# 阶段 6 · 图表、执行过程、来源追溯与大屏联动

阶段 6 完成问数结果的可解释展示。页面只渲染 API 返回的真实数据，不把缺测、断流或不可用改成正常值。

## 页面能力

- 多源回答保留聚合摘要，同时按 `source_results` 展示每个 Hive、HBase、MySQL、实时回放或预测来源的独立卡片。
- 每个来源卡片展示真实结论、表格或图表、来源状态、查询耗时、来源表、分区信息和定位按钮。
- `stale` 来源显示“断流回放”，空结果和不可用状态分别展示，不伪装成成功结果。
- 查询过程展示结构化计划、步骤依赖、执行事件、每个受控请求、只读 SQL 和 provenance。
- 每个来源的 `link` 可以单独定位到大屏。定位链接包含日期、行政区、街道、网格、时段和指标，进入大屏后复用现有状态恢复逻辑。
- 既有 SQL 展示、复制、追问卡片、历史会话和单源结果保持兼容。

## 验收

```powershell
cd preparation/dashboard/web
npm test
npm run build
npm run test:chat-stage6
npm run test:chat-followup
node tests/chat-sql.mjs
```

`tests/chat-stage6.mjs` 使用真实 8197 代理和 8319 Agent，验证四源结果卡片、来源追溯、执行事件和定位参数。最近一次验收通过。阶段 6 前端构建产物已生成在 `preparation/dashboard/web/dist`。

## 真实边界

- 多源图表是各来源真实返回值的分别展示。联合摘要只对后端允许的同口径 Hive/HBase 对账执行差值。
- Hive 与 HBase 来自同一 MySQL ADS 教学快照，来源卡片不会把它们描述为独立上游。
- 实时回放可能是 `stale`。页面保留该状态，Kafka/Flink 未启动时不会虚构“实时运行中”。
- 浏览器历史保存在当前浏览器，服务重启会清空内存会话和运行事件。所有定位操作仍通过大屏的现有 URL 参数入口完成。
