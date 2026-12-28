# 模型训练数据准备与接口契约

本目录把 `01-数据/` 的 ODS CSV 对齐为 P4 预测模型可直接使用的训练样本。脚本不依赖 Hive、MySQL 或 GPU，方便先在本地复算，再把相同契约接到 Spark/PyTorch 生产链路。

## 1. 目标与样本定义

- 预测对象是有桩网格下一时段的充电负荷 `charge_load`，单位 kW。
- 时间粒度为 15 分钟，`slot=1..96`。样本主键是 `(grid_id, data_date, slot)`。
- 输入 `X[t]` 是当前时段的 82 个通道，标签 `y[t]` 是同网格 `t+1` 时段的 `charge_load`，因此 `horizon=1`。
- 只建模 `grid_pile_profile` 中 `pile_cnt>0` 的网格。无桩网格的负荷按 0 处理，但不进入模型训练。
- 09-01 作为滞后特征的 warm-up 日保留为可选输入，不进入训练、验证、测试。正式切分遵循任务书，训练 09-02~09-04，验证 09-05~09-06，测试 09-07。

## 2. 82 通道契约

| 组 | 数量 | 字段 | 处理 |
|---|---:|---|---|
| 网侧 | 3 | `charge_load`, `pv_gen`, `station_load` | 非负，保留原始 kW 量纲，异常值通过质量统计追踪 |
| 桩侧 | 49 | 12 种桩型各 `_t/_o/_f/_p` 共 48 列，加 `swap_orders` | 负值转缺失，缺测行保留缺失率后以 0 填充 |
| 车侧 | 30 | 6 种车型各 `num_vehicle/num_vehicle_d/num_vehicle_p/num_vehicle_c/avg_soc` | 车辆数非负，SOC 限制在 0~100，SOC 按车辆数加权 |

完整顺序写入 `feature_contract.json` 和输出 `manifest.json`。任何训练脚本都必须按该顺序读取，禁止按 CSV 自然列序猜测。

## 3. 数据质量与防泄漏规则

1. 车侧按 `(start_time_15min, grid_id, vehicle_type)` 去重，坏网格按 `sh_grid_500m` 主键过滤。
2. 桩侧、网侧按 `(grid_id, slot)` 去重。负功率、负负荷和 SOC 越界标为缺失，不删除原始文件。
3. 缺测统计在填充前计算，模型输入再统一以 0 填充。`manifest.json` 记录总体和三组缺失率，训练时可把 `missing_row` 作为质量采样权重。
4. 标签来自下一时段的网侧 `charge_load`，末时段和缺失标签样本从 NPZ 中排除。任何标准化统计只在 train 拟合，写入 `normalization.json`。
5. 预测结果必须带 `model_version`、`trained_at`、`placeholder` 和数据窗口。占位预测只能用于页面联调，不能用于模型评估结论。

## 4. 运行

```powershell
python work/model/prepare_dataset.py `
  --data-root "E:\能源电力课设\电力&能源\电力系统数据分析综合实践\01-数据" `
  --out-dir work/model/artifacts
```

快速验收可加 `--dates 20260907 --max-grids 100`。正式运行会生成 `train.npz`、`val.npz`、`test.npz`、`manifest.json` 和 `normalization.json`。NPZ 中字段为 `X(float32)`, `y(float32)`, `grid_id`, `date`, `slot`, `missing_row`。

## 5. 训练与评估约定

训练器接收 `X [N,82]` 或按相同通道顺序堆叠的历史窗口 `X [N,T,82]`，输出 `pred [N]`。推荐损失为 MSE，优化器 Adam。评估必须报告 `WAPE = sum(abs(y-pred))/sum(abs(y))`、MAE、RMSE，并以训练集 `grid_id × slot` 均值做 `grid_slot_mean` 基线。误差带只允许使用验证残差的 `±1.96σ` 或 5/95 分位数，并在接口元数据标明方法。

## 6. FastAPI 模型接口

### `POST /api/forecast/predict`

请求体

```json
{
  "data_date": "2026-09-07",
  "slot": 72,
  "horizon": 1,
  "grid_ids": ["76_4", "100_119"],
  "features": [[0.0, 0.0, 33.35, "...82 values..."]],
  "model_version": "swin-moe-v1"
}
```

返回体

```json
{
  "data_date": "2026-09-07",
  "slot": 72,
  "horizon": 1,
  "model_version": "swin-moe-v1",
  "placeholder": false,
  "predictions": [
    {"grid_id":"76_4", "charge_load_kw":12.4, "lower_kw":0.0, "upper_kw":31.8, "risk_level":"normal"}
  ],
  "trace": {"source":"dws_panel", "feature_schema":"model-input-v1", "missing_rate":0.02}
}
```

### `GET /api/forecast/series`

参数 `date`, `grid_id`, `start_slot`, `end_slot`, `horizon`。返回 `pred`, `actual`, `lower`, `upper`, `slot`，并附 `metrics`（WAPE/MAE/RMSE/baseline_wape）与 `placeholder`。缺失预测必须返回 `data_unavailable=true`，不能静默沿用旧值。

## 7. 告警计算

- 过载风险：`pred_charge_load_kw > capacity_kw * 0.9`。
- 排队风险：`pred_charging_vehicle > pile_cnt * 0.8`。
- 未来窗口默认 `slot..slot+3`，返回 `risk_level`、`rule_id`、`threshold`、`observed`、`source`，前端与实时面板共用枚举。

评估示例（先用训练集拟合 `grid_slot_mean`，再评估测试集）

```powershell
python work/model/evaluate.py test_predictions.csv --fit-file train_predictions.csv --out metrics.json
```
