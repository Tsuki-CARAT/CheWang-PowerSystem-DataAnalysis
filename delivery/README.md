# 发布分支 · 数据、模型与前后端完整快照

分支 release/cpw-complete-20261229，基于前端完整项目提交 293a97e。该分支把同一课程项目的前端、数据平台、模型、接口、回放/验收产物和原始数据汇成一个可复核快照。没有改写 main。

## 获取

需要 Git LFS。克隆后先拉取 LFS 大文件：

    git lfs install
    git clone --branch release/cpw-complete-20261229 https://github.com/Tsuki-CARAT/CheWang-PowerSystem-DataAnalysis.git
    cd CheWang-PowerSystem-DataAnalysis
    git lfs pull

原始数据 29 个文件从分支共同的原始课程数据提交继承，逐文件摘要校验通过，合计 3,770,909,538 字节。分支额外纳入完整模型发布/回放和静态 MySQL 课设数据快照。LFS checkout 完成时总下载量约 6.8 GB。LFS 网页上的指针文本不是数据本体。

## 详细说明

- [最终交付指南](FINAL-DELIVERY.md)：环境、安装次序、首次部署/恢复区别、分层数据用途、指标单位、缺失值语义、模型边界、接口用法和负责人交接。
- [接口实测与 82 通道对照](API.md)：接口请求/响应样例及三域每个通道的确切索引。
- [快照校验清单](results.json)：18 张表行数与静态 dump 的 SHA-256。
- [只读发布验证](../tools/verify_release.py)：从完整工作树核验 DWS、模型、ADS/Hive ORC、full82 输出和四步回放摘要。
- [静态 ADS 快照恢复工具](../tools/restore_snapshot.py)：只校验；只有全新且为空的 cpw_app 才允许显式传 --import-empty。
- [隔离数仓验收](../implementation/data-platform/warehouse/17.10-离线数仓分层重跑与一致性验收.md)：分区重跑、一致性、异常和失败恢复。
- [P4 正式模型交接](../implementation/history-api/17.8-四步预测与预警交接.md)：当前默认正式 v5、实验 full82 的使用和阈值语义。

## 目录与职责

| 路径 | 内容 |
|---|---|
| 01-数据 | 29 个 DIM/ODS 源数据文件，已在项目历史分支中由 LFS 管理，本分支完整继承 |
| preparation/dashboard/web | Vue/Vite 前端源代码、测试、页面预览及基线截图 |
| implementation/data-platform | Docker Compose、Hive/HDFS、Spark、HBase、Kafka、Flink、ODS/DWD/DWS/ADS SQL 和对账程序 |
| implementation/history-api | 统一 FastAPI 网关、预测/实时接口、测试、负责人交接材料和证据 |
| preparation/model | 三域 82 通道契约、正式模型/实验模型代码、固定归一化、评分、运行产物和训练入口 |
| preparation/issues | 四位负责人边界及跨组件契约 |
| realtime | 十秒 ODS 确定性回放生成器和 SQL |
| delivery/results | 静态 MySQL 导出，含 10 张历史 ADS、3 张预测 ADS 和 5 张实时表，附行数和文件摘要 |
| tools | 只读模型/文件核验、空库保护式快照导入 |

## 当前正式口径

正式模型固定为 cpw-swin-v5，发布号 cpw-dws-v5-20260907-63dc369943ed。输入 82 个固定有序特征，输出对外首步预测；历史及四步接口、正式 ADS、大屏默认值均使用 v5。WAPE 39.9006%，MAE 8.3198 kW，RMSE 19.7602 kW 来自 2026-09-07 已验收课程回放。该指标是课程数据结果，不是生产泛化承诺。

full82 和 course82 权重、通道级指标、原始/评分掩码、Parquet 和递归四步归档均保留。它们用于任务书 82 通道三域完整输出、研究比较和课程演示。共同样本负荷略好不代表车辆和排队告警全面更优，因此不替换正式 v5。full82 不自动写 ADS。

## 数据与接口基线

- ODS 源覆盖 2026-09-01 至 09-07、每日本地时区 96 个 15 分钟槽。模型热图/模型评估覆盖 5,000 个有桩网格。
- 全量 DIM 约 28,110 网格、11,401 站、56,708 桩、226 街道。H1 明细每 480,000 行，七日 3,360,000 行。
- DB 快照各表记录行数见 results.json。ADS/KPI/forecast 依赖于现存授权数据环境。DB 快照是展示/恢复用静态数据，不代替 Kafka/Flink 进程。
- 统一 API 基础地址为 http://127.0.0.1:8320/api/v1。OpenAPI 和全部路径用法见 API.md、implementation/history-api/evidence/。
- 历史负荷/容量单位 kW，能量 kWh，load_ratio 为比例。0 是观测零，NULL 是缺报，dirty 是异常掩码。不可互换。
- 预测只有已验收历史回放。四步示例以 slot 72 为输入，向前生成 73–76。不应称为当前生产实时预测。
- 实时 Kafka/Flink 数据是课程 ODS 确定性回放，非现场采集。8 秒后 stale 符合预期。

## 安装与启动入口

本机部署前先核 Docker Desktop、磁盘和密钥，不要格式化现存 NameNode 或清理 Docker volumes。部署组合示例在 implementation/data-platform/README.md；Compose 绑定 E:/CPW-Docker-Data/mysql、hadoop/namenode、hadoop/datanode，另外依赖三个本机 secret 文件。密钥不提交到仓库。

Python 环境隔离，API 用 Python 3.12 的 implementation/history-api/.venv，模型 GPU worker 用项目根 .venv-cpw-model（Python 3.9、PyTorch 2.7.1+cu118、NumPy 2.0.2）。Node 前端在 preparation/dashboard/web 执行 npm ci。JDK 17 用于容器/HBase构建。服务详细端口、环境恢复和从零创建的差异请读 FINAL-DELIVERY.md。

只查询可用 GET。PATCH 会改写实时规则/告警，POST /forecast/predict 会触发 GPU 推理。不得把 GET 健康检查升级成写请求或将缺数据自动换成预览/0 值。

## 检查记录

- 20 次本机只读 GET，覆盖 19 个 GET path（outlook 分别测 v5 和 full82），均 HTTP 200。
- 网关测试 67 项通过。
- 前端测试 11 项通过，Vite production build 成功。
- DWS 核验 43 个 manifest 产物，release 指纹、model hash 和 panel 文件摘要一致。
- full82 和 course82 checkpoint 指纹、同日 82 通道评分、480,000 行 replay parquet 与递归四步归档摘要通过。
- MySQL 静态快照 18 张表逐表行数对账，恢复脚本默认只校验，不会向已有库导入。
- 17.10 原始文件检查为 21 个 ODS 日分区加 4 个 DIM 文件。DWD/DWS/ADS 生产隔离重跑已验收，正式 Hive/Spark 跨版本切换未做。

## 限制与责任边界

单节点教学部署不提供 HA 或跨电脑生产访问。PATCH 只在本机受控使用。POST 与 DWS 复训仅支持审核后的历史输入范围。主机 Docker volumes、镜像、CA/secret、虚拟环境以及在线 GPU 不在 Git 版本内容里。

智能问数的四源真实联合 Agent/多轮会话仍由 #2 负责验收。前端正式发布默认到 8318 预览，生产代理需由前端负责人按任务书切到 8320。该分支含 293a97e 的完整前端页面和已提交的 Forecast.vue 补丁，测试及生产构建通过；本轮没有执行完整浏览器与 Agent 联合验收。正式 Hive/Spark 跨版本上线也未执行。

项目原始输入、最终运行产物、代码、接口参数和负责人界限都在分支中，密钥/环境文件与可重建训练缓存排除。