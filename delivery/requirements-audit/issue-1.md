TSUKI-MODEL-001 · 完成 P4 预测模型、推理 API 与预警闭环
https://github.com/Tsuki-CARAT/CheWang-PowerSystem-DataAnalysis/issues/1
状态 OPEN
# TSUKI-MODEL-001

## 目标与范围
完成 P4 预测与预警链路，并与 P1/P4、预测大屏和智能问数共享同一预测口径。任务目标是预测 5,000 个有桩网格下一 15 分钟的充电负荷，horizon=1。页面必须显示预测/实际、误差带、WAPE/MAE/RMSE、grid_slot_mean 基线及未来四时段告警。模型不可用时显示“数据不可用”，不得复用旧值。

## 现有资产
- preparation/model/prepare_dataset.py 和 preparation/model/feature_contract.json
- preparation/model/artifacts/train.npz 1,403,495 条、preparation/model/artifacts/val.npz 935,749 条、preparation/model/artifacts/test.npz 458,273 条，均 82 通道
- preparation/model/artifacts/manifest.json 和 preparation/model/artifacts/normalization.json
- preparation/model/evaluate.py、preparation/model/forecast_openapi.json、preparation/model/README.md、preparation/model/model_card.md

## 实现要求
1. **训练/评估** 使用 82 通道契约，标签为同网格下一时段 power.charge_load（kW）。只用有桩网格。日期切分固定为 09-02~09-04 train、09-05~09-06 validation、09-07 test，09-01 warm-up。归一化参数只由 train 拟合。记录 seed、模型版本、代码版本和数据窗口。报告 WAPE、MAE、RMSE，与只用 train 拟合的 grid_slot_mean 基线比较。误差带用验证残差 ±1.96σ 或 5/95 分位数并标注算法。
2. **数据质量/数仓** ODS 原样留存，DWD 去重、过滤坏 grid_id、桩宽转长，DWS 产出特征和标签，ADS 存预测/指标/序列。连接键 grid_id+data_date+slot，slot 1=00:00、96=23:45，跨天用 time_idx。车侧键 start_time_15min+grid_id+vehicle_type 去重，桩/网按 grid_id+slot 去重。桩侧 t=o+f，网侧 charge_load 与桩侧_p总和对账。缺测先计数，缺失标签不训练，缺失不能冒充零。无桩网格 charge_load=0 是定义。故障窗口 slot 69–80 (17:00–19:45) 保留并展示，不平滑隐藏。
3. **推理 API** POST /api/forecast/predict 请求包含 data_date、slot、horizon、grid_ids、features、model_version。features 每行严格 82 项，批量≤5000。响应含 predictions、上下界、risk_level、placeholder、model_version、trained_at、missing_rate、trace。GET /api/forecast/series 返回 96 点预测/实际/区间、评估指标、基线和状态。非法维数/slot/horizon 返回结构化 4xx。模型不可用返回 unavailable，不能回旧值。
4. **ADS 回写** ads_forecast 主键 grid_id+data_date+slot+horizon，包含 charge_load_kw、lower/upper、model_version、trained_at、placeholder、source、missing_rate、updated_at。实现幂等 upsert。ads_forecast_series 和 ads_forecast_metrics 保存聚合及评估口径。所有预测值可追到模型、源表、分区和公式。
5. **告警** 过载为预测负荷>容量×0.9；排队为预测充电车>桩数×0.8。阈值可配置，p0 固定、p1 可调且记录操作，调阈值必须改变命中结果。风险枚举统一 normal/watch/warning/critical。未来窗口 4 个 slot。
6. **前端联调** 对接预测大屏及 P1/P4，显示预测与实际双线、误差带、WAPE/MAE/RMSE、基线、未来四时段告警、模型版本、更新时间和 placeholder/unavailable 状态。缺测不当零，旧数据不得冒充新值。

## DoD
- 无时间泄漏，训练/推理/ADS/前端 82 通道顺序和目标定义一致。
- 真实模型 checkpoint、训练配置、模型卡和评估报告可复现。
- predict 与 series API、健康/错误状态、trace/freshness 可用。
- ADS upsert 幂等，预测序列可查询。
- 过载和排队规则、可调阈值、缺失和不可用语义都有自动化测试。
- placeholder 显著标识且不计入正式模型质量结论。

## 验收标准
- 运行 prepare_dataset 后 manifest 为 5000 grids/82 features。每个 NPZ 的 X 为 [N,82]，y/grid_id/date/slot 数量一致。split 日期完全符合本 issue。
- 断言 feature_contract 的 3+49+30=82，horizon=1，实际通道顺序逐项一致。
- 对桩侧守恒和网-桩对账跑 SQL，违规为 0 或全部有 dirty 定位记录。
- train-only normalization：任一统计值不得由 val/test 参与拟合。
- 同一分区重复 upsert 不增加主键重复数，更新后值和模型版本正确。
- API 正例返回完整元数据和非负预测；features 81/83 项、slot 越界、horizon!=1 均返回 422。
- 关闭模型服务后 API/UI 显示 unavailable；placeholder=true 时明确显示联调占位且排除正式指标。
- 构造 pred_load>capacity×0.9 fixture 必触发过载，pred_veh>pile_cnt×0.8 必触发排队。调整 p1 阈值后结果改变。
- 页面显示双线、误差带、三项指标、基线和未来四时段状态。
- 随机抽三条预测能追溯 model_version、feature_schema、source table 和 date partition。

## 明确限制
任务书参考指标 WAPE 51.77%、MAE 10.32 kW、RMSE 30.41 kW 不是本次训练结果。当前没有课程包真实权重，旧 ads_forecast 属 placeholder，不能宣称模型达标。当前剩余工作包括训练器/checkpoint、线上 DWS 特征适配、ADS migration/upsert、真实推理服务及真实模型评估。




## 数据链路依赖
离线数据加工和 P3 Kafka/Flink 实时聚合由同一负责人另行跟踪在 Issue #4。本 Issue 负责模型训练样本、82 通道契约、P4 预测、预测 ADS 与预测告警规则；输入特征依赖 #4 提供的可复算 ODS/DWD/DWS 数据。


## 与仪表盘并行开发约定
仪表盘开发可与模型训练并行。请优先保持 `preparation/model/forecast_openapi.json` 的请求/响应字段稳定，并尽早同步 schema 变更。模型训练未完成期间，允许 dashboard 使用标记为 `placeholder=true`/`source_mode=fixture` 的契约一致模拟响应做布局联调。训练完成后提供同 schema 的真实推理 API，dashboard 应能通过 adapter 配置切换，不要求模型任务等待前端，也不允许把 placeholder 指标宣称为真实模型指标。
