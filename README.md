# 上海车桩网充电服务运行监测大屏

**本机使用请从 `work/agent30` 启动。** 本目录 `work/final-integration` 是基于同一批文件建立的开发副本，尚未配置独立运行环境。它与运行版本的基线提交相同，本机新增的回放脚本和改动尚未发布。直接下载远端基线不会获得全部本机功能。

| 想做的事 | 已启动时打开 | 未启动时在运行目录双击 |
| --- | --- | --- |
| 展示持续变化的实时窗口 | [8198 实时监测](http://127.0.0.1:8198/realtime) | `启动5秒快速演示.cmd` |
| 展示每窗 90 个采样点的完整处理流程 | [8198 实时监测](http://127.0.0.1:8198/realtime) | `启动持续回放.cmd` |
| 看正式结果 | [总览](http://127.0.0.1:8197/) · [历史](http://127.0.0.1:8197/history) · [预测](http://127.0.0.1:8197/forecast?slot=72) · [问数](http://127.0.0.1:8197/chat) | `启动课设.cmd` |
| 核对最后保存的课程窗口 | [8197 正式回放](http://127.0.0.1:8197/realtime) | `启动课设.cmd` |

两种持续回放共用 8198，启动其中一种会替换当前演示。仅查看状态时直接打开页面。8197 显示 `stale` 时仍可查最后完成的窗口。8198 的智能问数目前同样查正式库，答案可能与循环演示不同步。统一入口和按模式同步问数属于后续计划。

## 验收时可复核的数字

课程资料覆盖上海 2026-09-01 至 09-07。历史数据来自清洗聚合后的 ADS。实时数据由课程 ODS 确定性展开，经过 Kafka、Flink 和 MySQL。预测来自已训练的 Swin-MoE。课程数据含人工构造与异常注入，演示不代表现场采集。

- 9 月 7 日全市日充电量为 2,465,487.45 kWh。问数可直接输入“2026-09-07 全市日充电量”。
- 最新正式快照为 slot69–73，共 5 个窗口、25,000 行网格、5,173 行告警。slot73 覆盖 18:00–18:15，负荷 170,906 kW。
- 正式 v5 全天回放有 451,070 个可评分样本，WAPE 39.9006%。full82 供完整三域输出对照，course82 保留课件参数实验。

## 查阅顺序

1. [本机联调](本机联调.md)说明启动、切换、暂停、断流排查和密钥配置。
2. [交付指南](delivery/FINAL-DELIVERY.md)说明环境、数据处理、恢复、模型、接口用途和负责人交接。
3. [资料索引](delivery/README.md)收录最新快照、模型文件、接口样例、验收证据及未完成项。

## 获取远端基线

在新目录使用已安装 Git LFS 的 Git。下列命令取得的是同学发布的 Agent 基线，提交 `26521fec6629bf5757910fff6aa08b66495934e3`。请核对实际提交，分支以后可能前移。

~~~powershell
git clone --single-branch --branch release/shanghai-cpw-agent-complete-20261230 https://github.com/Tsuki-CARAT/CheWang-PowerSystem-DataAnalysis.git
Set-Location CheWang-PowerSystem-DataAnalysis
git rev-parse HEAD
git lfs pull
git lfs fsck
python verify-data.py
python tools/verify_release.py
~~~

`verify_release.py` 检查旧 SQL 摘要。最新 slot73 备份要另外按交付指南核验。切换代码分支不会更新数据库。个人密钥、数据库口令、虚拟环境和容器数据卷由使用者在本机配置。
