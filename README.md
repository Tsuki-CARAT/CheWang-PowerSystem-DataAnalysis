# 上海车桩网 · 智能问数完整版本

**给项目同伴的更新**　2026 年 9 月 7 日的实时回放已补齐第 73 时段（18:00–18:15，上海时间）。请使用本分支的 [最新 MySQL 快照](delivery/results/cpw_app_20261230.sql.gz) 和 [校验清单](delivery/results-20261230.json)。原版 `cpw_app.sql.gz` 仅到 18:00，保留用于历史版本复现。

| 数据 | 本次快照 |
| --- | --- |
| 课程历史数据 | 2026-09-01 至 2026-09-07 |
| 实时回放 | 9 月 7 日 17:00–18:15，共 5 个窗口、25,000 条网格记录 |
| 最新窗口 | 5,000 个网格，全市充电负荷 170,906 kW |
| 数据库 | 18 张业务表，5,173 条告警记录 |

回放结束后实时页可能显示 `stale`。这是有限回放的正常状态。第 73 时段的恢复过程见 [运行记录](preparation/agent/STAGE-07.md)，对应的 [分区清单](work/cpw-repair-20260907-73-e8da31b65e.json) 已一并保留。

## 获取项目

先安装 Git 和 Git LFS。为取得原始数据、模型权重、数据库快照与部署依赖，请用 Git 克隆。

```powershell
git lfs install
git clone --single-branch --branch release/shanghai-cpw-agent-complete-20261230 https://github.com/Tsuki-CARAT/CheWang-PowerSystem-DataAnalysis.git
Set-Location CheWang-PowerSystem-DataAnalysis
git lfs pull
git lfs fsck
python verify-data.py
python tools/verify_release.py
```

## 使用最新数据

在新机器上按 [数据平台说明](implementation/data-platform/README.md) 配置本地路径、数据库凭据和 Docker 服务。以下命令使用现有的恢复脚本，先验证新备份，导入时只允许目标为新建的空 `cpw_app`。已有数据的同伴请保留原库，在独立的空库环境恢复。切换代码分支不会自动更新本机数据库。

```powershell
python tools/restore_snapshot.py --latest
# 确认指向新建的空库后执行
python tools/restore_snapshot.py --latest --import-empty
```

默认不带 `--latest` 时仍然使用原版备份。Hive 与 HBase 的问数数据分别在 [Hive 快照](work/stage5-hive-snapshot/manifest.json) 和 [HBase 导出](work/stage4-hbase-export/manifest.json) 下。

## 运行与问数

- 按 [本机联调说明](本机联调.md) 和 [问数模块说明](preparation/agent/README.md) 配置环境和只读账号。前端依赖按 [大屏说明](preparation/dashboard/web/README.md) 安装。
- DeepSeek 密钥需在本机 `preparation/agent/.env` 中自行设置。数据库密码、证书、个人环境、运行日志和 Docker 原始数据卷均不随仓库分发。
- 环境就绪后启动 `启动课设.cmd`，访问 [大屏](http://127.0.0.1:8197/) 或 [问数页面](http://127.0.0.1:8197/chat)。可用“2026 年 9 月 7 日全市充电电量是多少”核对结果，预期为 2,465,487.45 kWh。
