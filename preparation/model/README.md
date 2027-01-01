# 正式 DWS Swin-MoE v5 交付入口

> 第 18.2 步已整理[模型成绩与文件入口](../../delivery/README.md)。正式 v5、full82 内部稠密结果与公开可用集合须按[评分说明](../../delivery/FINAL-DELIVERY.md)分别引用。运行脚本从运行工作树或其父目录查找隔离 GPU 环境。

> [第 17.8 步四步预测与预警交接](../../implementation/history-api/17.8-四步预测与预警交接.md)已补齐单网格四步只读接口，默认正式 v5。full82 实验版仅显式查询，不替换正式 ADS。下文保留此前的阶段记录。

> 后续进展已记录在 [三域 82 通道训练与验收](Swin-MoE-82通道对齐与验收.md)。两版已训练，完成一版 09-07 离线回放与缺失值逐项验证。当前正式服务仍使用 v5。下文保留对应阶段的原始范围。

## 当前正式 DWS 入口

当前正式服务为 8320 网关及 8014 GPU 推理，release_id 为 cpw-dws-v5-20260907-63dc369943ed。接口路径为 /api/v1/forecast。网关 GET 读取已验收历史回放，POST 使用正式 DWS 历史上下文重新推理。

[第 17.6 步接口与负责人交接](../../implementation/history-api/17.6-统一预测接口与负责人交接.md) · [完成与待办](../../outputs/你负责部分的完成与待办-17.6.md) · [DWS 全天指标](P4-DWS-v5.md) · [当前 GPU OpenAPI](forecast_openapi.json) · [网关 OpenAPI](forecast_gateway_openapi.json)

业务回放 n=451070，WAPE 39.9006%，MAE 8.3198 kW，RMSE 19.7602 kW，基线 WAPE 46.0838%。训练权重来自原面板 v5，正式 DWS 为冻结权重复评。该模型实际输出三目标，与课件完整 82 通道输出存在差异，必须在验收时说明。

当前 8014 不再按 model_version 参数动态切换 v3/v4，旧实现和实验仍保留。下方内容属于历史说明，其旧端口与旧版本选择描述不作为正式接入方式。旧扁平响应结构见 forecast_openapi.legacy-panel-v5.json，当前响应为 data/meta。

# 车桩网 P4 负荷预测

**课程训练主模型为 [cpw-swin-v5](Swin-MoE-v5.md)**，P4 提前 15 分钟预测 WAPE 39.96%。[v4 集成实验](模型优化报告.md) 作为独立对照。本地接口默认使用 v5，显式指定版本可使用 v3 和 v4，详见 [联调说明](P4-v5.md)，下文是 v3 的使用说明。v5 权重和离线回放见 runs/swin-v5。

## 原版 cpw-spatial-v3

主流程为 aligned.py → train_spatial.py → verify_panel.py → score_spatial.py。所有命令均在项目根目录运行。脚本相对本文件定位数据，输出位于 runs/panel-v3 和 runs/spatial-v3。

[数据处理与核验](数据预处理核验.md) · [逐日统计](panel_audit.csv) · [模型卡](model_card.md) · [输入字段](feature_contract.json)

## 复现

本机 CSV 整理使用带 pandas 和 NumPy 的 Python。训练与评估使用项目隔离环境中的 PyTorch 2.7.1+cu118 和 NumPy 2.0.2，需要支持 BF16 的 CUDA 设备。隔离环境从 power_yolo 克隆，未向原环境安装包。其他机器可在干净环境中单独安装对应依赖。运行测试还需要 pytest。

```powershell
python preparation/model/aligned.py
.\.venv-cpw-model\python.exe -u preparation/model/train_spatial.py
.\.venv-cpw-model\python.exe preparation/model/verify_panel.py
.\.venv-cpw-model\python.exe preparation/model/score_spatial.py
python -m pytest preparation/model -q
```

已有训练结果时无需再跑。若训练中断，在训练命令后添加 --resume，从 last.pt 恢复到下一轮。best.pt 只在综合验证损失改善超过 1e-6 时更新。训练和评分均有覆盖保护。复现实验应使用新的工作副本。正式测试需等 finished.json 出现，脚本拒绝覆盖已有 metrics.json。

## 训练数据和结果

外部字段为网侧 3、桩侧 49、车侧 30，固定按 feature_contract.json 读取。模型另计算 14 个历史、时间与质量特征。空间输入按网格坐标聚合，局部支路保留单格特征。模型预测下一时段，跨午夜按目标日归组。配置与源文件摘要见 runs/spatial-v3/config.json。所有结果均可追溯至 01-数据/ods 下按日期划分的车、桩、网文件。

- progress.jsonl 逐轮记录训练损失、验证损失、验证 WAPE 和早停状态。WAPE 以比值存储，显示百分数时乘 100。
- metrics.json 给出测试集网格级指标、训练集同格同时段均值基线、窗口内外指标、覆盖量和验证集校准值。
- forecast.npz 按目标时段 × 网格存放预测、实测、区间、基线、质量标记和充电车数估计。grid_id 为列索引。series.csv 是同一批可评分网格按时段配对求和的 96 点曲线，样本数量随时段变化。
- 历史 prepare_dataset.py、artifacts/*.npz、train.py 和 evaluate.py 只用于单行实验。旧版计数、同分区跨日约定以及通道注意力网络均不适用于正式模型。早期 smoke 输出不能用作质量结论。

## 本地接口和结果入库

```powershell
.\.venv-cpw-model\python.exe preparation/model/export_samples.py
.\.venv-cpw-model\python.exe preparation/model/export_ads.py
python -m uvicorn forecast_api:app --app-dir preparation/model --host 127.0.0.1 --port 8014
```

服务使用独立的 FastAPI 应用，需 Python 3.10+、PyTorch 2.7+、NumPy、FastAPI、Pydantic 2 和 Uvicorn。当前机器可用已有的 Python CPU 环境做本地联调，训练继续使用隔离 CUDA 环境。API 支持通过 CPW_DEVICE 切换到已配好依赖的 CUDA 设备。

- GET /health 检查训练产物。GET /api/forecast/series 使用目标日期、grid_id、start_slot、end_slot 和 horizon=1。仅提供 2026-09-07 实测回放。曲线缺测返回 null，scored 表明是否计入指标。
- POST /api/forecast/predict 的 data_date、slot 是输入时段，horizon=1。grid_ids 与 features 等长、最多 5,000 个不同有桩格。每行为 82 个已通过质量检查的原始数值，顺序见 feature_contract.json。提交的网格覆盖本地当前帧，周围网格及前 95 个时段来自本地 v3 面板。有效输入范围是 9 月 1 日 slot 96 到 9 月 7 日 slot 96。模型版本为 cpw-spatial-v3。
- alerts 的四步预警仅用推理起点可用的信息递推，时间为 t+1 至 t+4。按预测负荷超过额定容量 90% 或充电车数超过桩数 80% 触发。后者可通过 query 参数 queue 试算，取值 (0,1]。只有第一步负荷做过正式测试和区间校准。试算不修改系统配置。
- export_samples.py 输出 samples 下三个 NPZ 及归一化与字段清单。date 和 slot 对应目标，input_time_idx 指向上一时段。X 保留 NaN，建模时按 windows.py 处理。完整时序训练仍需 panel-v3，不能把剔除无标签行后的 NPZ 直接拼成连续时间序列。
- export_ads.py 默认写本地 ads.sqlite，单独保存 480,000 个键、96 个汇总点和评估记录，缺测为 SQL NULL。可选 --mysql 使用 PyMySQL 和 CPW_MYSQL_HOST、CPW_MYSQL_USER、CPW_MYSQL_PASSWORD、CPW_MYSQL_STAGE，限独立测试库。未验证远端库表结构或真实集群连通性。旧业务库需先核对 schema，不应直接在生产库执行。
