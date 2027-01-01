# 本机联调验收证据

完整操作、配置和交接说明见 [Agent 对齐与一键持续回放说明](../Agent对齐与一键持续回放说明.md)。

| 文件 | 核验内容 |
| --- | --- |
| `alignment.json` | Agent 基线提交、18 张业务表计数、正式 slot73、只读来源与 CUDA 服务 |
| `python-tests.txt` | 208 项测试与 292 项子测试通过，保留第三方兼容性警告 |
| `frontend-tests.txt` | 11 项前端基础测试通过 |
| `frontend-build.txt` | 实际生产构建输出 |
| `agent-browser.txt` | 真实浏览器四数据源来源卡片、过程和跳转验证 |
| `agent-sources.json` | Hive/HBase 96 点对账及四源联合查询验证 |
| `acceptance-interval-90.json` | 7 个连续窗口，含 slot73→slot69，三项差值均为 0 |
| `acceptance-interval-10.json` | 默认 10 秒采样的两个新完整窗口，三项差值均为 0 |
| `final-smoke.json` | 最后一次恢复默认配置后的新窗口验证 |
| `browser-running.png`、`browser-running.json` | 实际演示页面的运行状态 |
| `browser-stale.png`、`browser-stale.json` | 停止演示后，实际页面的断流状态与保留数据 |
| `runtime-final.json` | 交付检查时的端口、Flink 作业、演示参数与正式表摘要 |
| `fast-5s-acceptance.json` | 连续 12 个快速窗口，平均落库间隔 5.003 秒 |
| `browser-fast.png`、`browser-fast.json` | 快速模式下页面连续变化及真实消费进度 |
| `fast-python-tests.txt` | 增加快速模式后的综合回归 |

早期问答验收使用规则与受控数据查询。随后完成了一次真实 DeepSeek 四源规划及 110 项独立对账，详见[来源核验](../智能问数数据来源核验.md)和[核查摘要](agent-data-audit/summary.json)。记录只代表当次运行，不能证明后续供应商始终可用或长期运行稳定。

快速模式每个源窗口使用 1 次等值采样，目标约 5 秒切换，发送目标上限为每秒 30,000 条。`启动持续回放.cmd` 保留 10 秒逻辑采样模式，完整操作见[本机联调](../../本机联调.md)。
