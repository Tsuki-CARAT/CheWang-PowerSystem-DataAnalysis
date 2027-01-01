# 交付文件索引

本目录按第 18.2 步整理。日常操作从[本机联调](../本机联调.md)开始，跨机准备和职责分工以[交付指南](FINAL-DELIVERY.md)为准。运行目录是 `work/agent30`，本地优化副本是 `work/final-integration`。旧分支 `release/cpw-complete-20261229` 仅作为早期版本追溯。

## 常用文件

| 要查什么 | 打开什么 | 如何使用 |
| --- | --- | --- |
| 接口与字段 | [使用指南](FINAL-DELIVERY.md) · [逐接口样例与 82 通道索引](API.md) | 查询前先确认服务、来源、时间和模型版本，历史样例里的窗口不会随服务更新 |
| 最新正式库 | [slot73 快照](results/cpw_app_20261230.sql.gz) · [对应 18 表清单](results-20261230.json) | `--latest` 选择最新备份。导入仅用于已经确认的独立空库 |
| 课程源和预览库 | [文件清单](../data-integrity.json) · [校验脚本](../verify-data.py) | 29 个课程文件和 1 个预览数据库合计 30 项，数仓原始输入另按 21 个 ODS 分区与 4 个 DIM 文件核对 |
| 数据处理 | [平台入口](../implementation/data-platform/README.md) · [分层重跑验收](../implementation/data-platform/warehouse/17.10-离线数仓分层重跑与一致性验收.md) | 核查缺测、异常、网桩对账、幂等和复算 |
| 问数与实时 | [真实问数来源](智能问数数据来源核验.md) · [持续回放原理](Agent对齐与一键持续回放说明.md) | 区分正式有限回放和演示循环。DeepSeek 规划轨迹见来源核验第 4 节 |
| 进度及证据 | [任务逐项核查](系统任务书逐项核查与执行顺序.md) · [联调记录](local-integration/README.md) · [浏览器补充](requirements-audit/browser-extra.json) | 核查报告为实施前基线。第 18.2 步只更新说明，不关闭后续功能项 |

## 答辩时查模型结果

| 用途 | 报告和文件 |
| --- | --- |
| 解释大屏成绩 | [正式 v5 报告](../preparation/model/P4-DWS-v5.md) · [权重](../preparation/model/runs/swin-v5/best.pt) · [业务回放指标](../preparation/model/runs/p4-dws-v5/validated/metrics.json) · [96 点曲线](../preparation/model/runs/p4-dws-v5/validated/series.csv) |
| 比较 v5 与 full82 | [同样本比较](v5-full82-comparison.md) · [三域实验报告](../preparation/model/Swin-MoE-82通道对齐与验收.md) · [选型记录](../preparation/model/runs/swin-full82-v1/evaluation/selection.json) |
| 查看 full82 的全部输出 | [权重](../preparation/model/runs/swin-full82-v1/best.pt) · [逐通道指标](../preparation/model/runs/swin-full82-v1/evaluation/channel_metrics.csv) · [回放表](../preparation/model/runs/swin-full82-v1/evaluation/replay_82.parquet) |
| 查看课件训练配置 | [course82 配置](../preparation/model/runs/swin-full82-v1/course/config.json) · [权重](../preparation/model/runs/swin-full82-v1/course/best.pt) · [入选轮次与验证成绩](../preparation/model/runs/swin-full82-v1/course/selected.json) |
| 讲解未来四时段 | [四步接口交接](../implementation/history-api/17.8-四步预测与预警交接.md) · [v5 示例](requirements-audit/get-outlook_v5.json) · [full82 示例](requirements-audit/get-outlook_full82.json) |

若下载后文件只有几行指针文本，先检查 Git LFS。`tools/verify_release.py` 核对冻结模型、DWS、回放和旧版 SQL，最新 SQL 另按指南第 3 节校验。
