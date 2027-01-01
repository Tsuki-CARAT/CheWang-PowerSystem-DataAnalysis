# 接口实测与 82 通道对照

先读[交付指南第 6 节](FINAL-DELIVERY.md)了解每组接口用途。正式 8197 的网关为 8320，问数使用 8319。8198 的实时、实时规则和告警走 8322 演示库，预测及问数保留正式来源。

| 服务 | 运行中查看 | 本地存档 |
| --- | --- | --- |
| 正式统一网关 | [8320/docs](http://127.0.0.1:8320/docs) | [网关 OpenAPI](requirements-audit/openapi-8320.json) |
| 问数 | [8319/docs](http://127.0.0.1:8319/docs) | [Agent OpenAPI](requirements-audit/openapi-8319.json) |
| 模型推理 | [8014/docs](http://127.0.0.1:8014/docs) | [模型 OpenAPI](requirements-audit/openapi-8014.json) |

下文 20 次 GET 是早期实测样例，覆盖 19 个查询端点，数组仅展示第一项。历史响应原样保留。以当前服务的 OpenAPI 和实际响应为准。第 18.2 步没有更改接口结构。

## 本机阶段 5 Agent 增量

`http://127.0.0.1:8319` 的问数 API 当前为 0.5.0。阶段 5 支持 Hive、HBase、MySQL 历史、实时回放和预测归档的单源与联合问答。联合响应在 `trace.plan` 中保留模型或规则规划方式，在 `trace.events` 中保留每个受控读取步骤，在 `trace.sqls` 中保留实际 SQL，在 `source_results` 中保留每个来源的真实结果、图表类型、来源表和 provenance。

Hive 只接受登记的六张 `cpw_agent_ads` 表、单日分区和最多 500 行。HBase 只接受登记 RowKey 格式和单街道 96 行 Scanner。Hive/HBase 对账仅对同日、同地域、同指标、同时段的精确键计算差值，缺测状态单独返回。两者使用同一 MySQL ADS 教学快照，不能据此宣称独立上游验证。

阶段 5 验收命令为 `preparation/agent/.venv/Scripts/python.exe -B -X utf8 preparation/agent/check_stage05.py`，会生成验收记录。阶段 5 当时尚未启动流处理。后续已接入 Kafka/Flink。

阶段 6 前端会读取联合响应中的 `source_results`。每个元素分别渲染 `source`、`rows`、`chart_type`、`answer`、`link` 和 `meta.provenance`。查询过程读取 `trace.plan`、`trace.events`、`trace.requests` 与 `trace.sqls`。来源卡片的定位按钮把对应 `link` 交给大屏 URL 状态恢复，不会自行发起第二套数据查询。浏览器验收命令为 `cd preparation/dashboard/web; npm run test:chat-stage6`。

[阶段 7 记录](../preparation/agent/STAGE-07.md)覆盖 slot71 和 slot72。其后补齐 slot73。查看[正式窗口响应](requirements-audit/get-realtime_official.json)和[循环响应](requirements-audit/get-realtime_demo.json)可比较 `meta.source_mode`、`data.slot`、`data.last_update`、`data.delta`。最新快照为 2026-09-07 18:00–18:15、170,906 kW。回放结束后超过 8 秒无新数据会返回 `stale`。

## GET /health

~~~powershell
Invoke-RestMethod 'http://127.0.0.1:8320/api/v1/health' | ConvertTo-Json -Depth 10
~~~

~~~json
{
  "status": "ok",
  "source": "mysql",
  "read_only": true,
  "read_only_scope": "GET",
  "realtime_writes": [
    "p1"
  ],
  "days": 7
}
~~~

## GET /meta/overview?dt=2026-09-07

~~~powershell
Invoke-RestMethod 'http://127.0.0.1:8320/api/v1/meta/overview?dt=2026-09-07' | ConvertTo-Json -Depth 10
~~~

~~~json
{
  "data": {
    "grid_cnt": 28110,
    "piled_grid_cnt": 5000,
    "station_cnt": 11401,
    "pile_cnt": 56708,
    "normal_pile_cnt": 54987,
    "capacity_kw": 7176144,
    "normal_capacity_kw": 6972965,
    "energy_kwh": 2465487.4500000007,
    "avg_load_kw": 102728.64375000003,
    "load_ratio": 0.014315298543340273,
    "peak_kw": 204550.60000000006,
    "peak_load_ratio": 0.02850424963601623,
    "peak_slot": 72,
    "capacity_diff_ratio": 0.028313116347721004,
    "fault_slots": 12,
    "fault_missing": 10519,
    "fault_rate_all": 0.031184038894817977,
    "fault_rate_piled": 0.17531666666666668,
    "missing_power": 16791,
    "missing_pile": 21600,
    "missing_vehicle": 7163,
    "missing_15min": 35275,
    "dirty": 481,
    "dt": "20260907",
    "grid_count": 28110,
    "grid_with_pile_count": 5000,
    "pile_count": 56708,
    "normal_pile_count": 54987,
    "peak_load_kw": 204550.60000000006,
    "slot": 0,
    "mode": "history",
    "week": [
      {
        "dt": "2026-09-01",
        "kwh": 2566769.0749999993
      }
    ],
    "structure": [
      {
        "pile_group": "dc",
        "n": 29141,
        "kw": 6348930,
        "kind": "直流"
      }
    ],
    "missing": 10519
  },
  "meta": {
    "source": "mysql",
    "source_mode": "historical_ads",
    "status": "ok",
    "placeholder": false,
    "generated_at": "2026-12-29T05:11:59.815589+00:00",
    "trace_id": "b81067086b954a439f49db3ef320f8ef",
    "row_count": 1,
    "freshness_seconds": null,
    "provenance": [
      {
        "table": "cpw_app.ads_kpi",
        "partition": "20260907",
        "formula": "日充电量=各时段负荷之和×0.25；missing=时段69–80网侧缺测数"
      }
    ]
  }
}
~~~

## GET /kpi?dt=2026-09-07

~~~powershell
Invoke-RestMethod 'http://127.0.0.1:8320/api/v1/kpi?dt=2026-09-07' | ConvertTo-Json -Depth 10
~~~

~~~json
{
  "data": {
    "grid_cnt": 28110,
    "piled_grid_cnt": 5000,
    "station_cnt": 11401,
    "pile_cnt": 56708,
    "normal_pile_cnt": 54987,
    "capacity_kw": 7176144,
    "normal_capacity_kw": 6972965,
    "energy_kwh": 2465487.4500000007,
    "avg_load_kw": 102728.64375000003,
    "load_ratio": 0.014315298543340273,
    "peak_kw": 204550.60000000006,
    "peak_load_ratio": 0.02850424963601623,
    "peak_slot": 72,
    "capacity_diff_ratio": 0.028313116347721004,
    "fault_slots": 12,
    "fault_missing": 10519,
    "fault_rate_all": 0.031184038894817977,
    "fault_rate_piled": 0.17531666666666668,
    "missing_power": 16791,
    "missing_pile": 21600,
    "missing_vehicle": 7163,
    "missing_15min": 35275,
    "dirty": 481,
    "dt": "20260907",
    "grid_count": 28110,
    "grid_with_pile_count": 5000,
    "pile_count": 56708,
    "normal_pile_count": 54987,
    "peak_load_kw": 204550.60000000006,
    "slot": 0,
    "mode": "history",
    "week": [
      {
        "dt": "2026-09-01",
        "kwh": 2566769.0749999993
      }
    ],
    "structure": [
      {
        "pile_group": "dc",
        "n": 29141,
        "kw": 6348930,
        "kind": "直流"
      }
    ],
    "missing": 10519
  },
  "meta": {
    "source": "mysql",
    "source_mode": "historical_ads",
    "status": "ok",
    "placeholder": false,
    "generated_at": "2026-12-29T05:11:59.875739+00:00",
    "trace_id": "6546483778e941c292644494bf298bae",
    "row_count": 1,
    "freshness_seconds": null,
    "provenance": [
      {
        "table": "cpw_app.ads_kpi",
        "partition": "20260907",
        "formula": "日充电量=各时段负荷之和×0.25；missing=时段69–80网侧缺测数"
      }
    ]
  }
}
~~~

## GET /quality?dt=2026-09-07

~~~powershell
Invoke-RestMethod 'http://127.0.0.1:8320/api/v1/quality?dt=2026-09-07' | ConvertTo-Json -Depth 10
~~~

~~~json
{
  "data": {
    "points": [
      {
        "slot": 1,
        "p96": "00:00",
        "missing_power": 87,
        "missing_pile": 107,
        "missing_vehicle": 107,
        "missing_15min": 286,
        "dirty": 9,
        "fault_window": 0,
        "missing_rate_all": 0.0030949839914621133,
        "missing_rate_piled": 0.0174,
        "dt": "20260907"
      }
    ]
  },
  "meta": {
    "source": "mysql",
    "source_mode": "historical_ads",
    "status": "ok",
    "placeholder": false,
    "generated_at": "2026-12-29T05:11:59.919983+00:00",
    "trace_id": "31d6ddb46ca34cf7a56870835ff9f6f2",
    "row_count": 96,
    "freshness_seconds": null,
    "provenance": [
      {
        "table": "cpw_app.ads_quality",
        "partition": "20260907",
        "formula": null
      }
    ]
  }
}
~~~

## GET /heatmap?dt=2026-09-07

~~~powershell
Invoke-RestMethod 'http://127.0.0.1:8320/api/v1/heatmap?dt=2026-09-07' | ConvertTo-Json -Depth 10
~~~

~~~json
{
  "data": {
    "points": [
      {
        "id": "0_168",
        "xzq_name": "青浦区",
        "jd_name": "金泽镇",
        "lon": 120.859428,
        "lat": 31.107428,
        "value": 0.0,
        "missing": false
      }
    ],
    "slot": 0,
    "mode": "grid",
    "metric": "energy_kwh",
    "source": "history"
  },
  "meta": {
    "source": "mysql",
    "source_mode": "historical_ads",
    "status": "ok",
    "placeholder": false,
    "generated_at": "2026-12-29T05:12:00.088477+00:00",
    "trace_id": "d3c0d18f2e8347519b8a54f2988c3049",
    "row_count": 28110,
    "freshness_seconds": null,
    "provenance": [
      {
        "table": "cpw_app.ads_grid_heatmap",
        "partition": "20260907",
        "formula": "energy_kwh"
      }
    ]
  }
}
~~~

## GET /grids/100_119?dt=2026-09-07

~~~powershell
Invoke-RestMethod 'http://127.0.0.1:8320/api/v1/grids/100_119?dt=2026-09-07' | ConvertTo-Json -Depth 10
~~~

~~~json
{
  "data": {
    "grid_id": "100_119",
    "xzq_name": "宝山区",
    "jd_name": "大场镇",
    "lon": 121.384945,
    "lat": 31.328999,
    "station_cnt": 3,
    "pile_cnt": 9,
    "normal_pile_cnt": 9,
    "capacity_kw": 1461,
    "normal_capacity_kw": 1461,
    "charge_load": 1050.3000000000002,
    "energy_kwh": 262.57500000000005,
    "avg_load_kw": 10.940625000000002,
    "load_ratio": 0.007488449691991788,
    "veh_avg": 23.791666666666668,
    "chg_avg": 1.03125,
    "veh_pile_ratio": 2.6435185185185186,
    "avg_free": 6.989583333333333,
    "vehicle_slots": 96,
    "missing_power": 1,
    "missing_pile": 0,
    "missing_vehicle": 0,
    "missing_15min": 1,
    "dirty": 0,
    "dt": "20260907",
    "slot": 0,
    "missing": false
  },
  "meta": {
    "source": "mysql",
    "source_mode": "historical_ads",
    "status": "ok",
    "placeholder": false,
    "generated_at": "2026-12-29T05:12:00.206544+00:00",
    "trace_id": "db947bad22d04a388dfde6ff335657fa",
    "row_count": 1,
    "freshness_seconds": null,
    "provenance": [
      {
        "table": "cpw_app.ads_grid_heatmap",
        "partition": "20260907",
        "formula": null
      }
    ]
  }
}
~~~

## GET /timeseries?dt=2026-09-07

~~~powershell
Invoke-RestMethod 'http://127.0.0.1:8320/api/v1/timeseries?dt=2026-09-07' | ConvertTo-Json -Depth 10
~~~

~~~json
{
  "data": {
    "points": [
      {
        "slot": 1,
        "p96": "00:00",
        "charge_load": 27999.600000000017,
        "veh": 271454.0,
        "chg_veh": 10340.0,
        "load_ratio": 0.003901761168672203,
        "missing_count": 87,
        "missing_15min": 286,
        "dirty": 9,
        "fault_window": 0
      }
    ],
    "scope": "city",
    "id": "",
    "metrics": "charge_load,veh"
  },
  "meta": {
    "source": "mysql",
    "source_mode": "historical_ads",
    "status": "ok",
    "placeholder": false,
    "generated_at": "2026-12-29T05:12:00.278934+00:00",
    "trace_id": "0e797d564b60460cb921d6483656260d",
    "row_count": 96,
    "freshness_seconds": null,
    "provenance": [
      {
        "table": "cpw_app.ads_region_series",
        "partition": "20260907",
        "formula": null
      }
    ]
  }
}
~~~

## GET /rankings/districts?dt=2026-09-07

~~~powershell
Invoke-RestMethod 'http://127.0.0.1:8320/api/v1/rankings/districts?dt=2026-09-07' | ConvertTo-Json -Depth 10
~~~

~~~json
{
  "data": {
    "items": [
      {
        "xzq_name": "杨浦区",
        "value": 392410.67500000016
      }
    ],
    "metric": "energy_kwh"
  },
  "meta": {
    "source": "mysql",
    "source_mode": "historical_ads",
    "status": "ok",
    "placeholder": false,
    "generated_at": "2026-12-29T05:12:00.339795+00:00",
    "trace_id": "2c95043608f94863837377af78092c31",
    "row_count": 16,
    "freshness_seconds": null,
    "provenance": [
      {
        "table": "cpw_app.ads_district_supply",
        "partition": "20260907",
        "formula": null
      }
    ]
  }
}
~~~

## GET /rankings/streets?dt=2026-09-07

~~~powershell
Invoke-RestMethod 'http://127.0.0.1:8320/api/v1/rankings/streets?dt=2026-09-07' | ConvertTo-Json -Depth 10
~~~

~~~json
{
  "data": {
    "items": [
      {
        "xzq_name": "普陀区",
        "jd_name": "桃浦镇",
        "value": 70192.02500000002
      }
    ],
    "metric": "energy_kwh"
  },
  "meta": {
    "source": "mysql",
    "source_mode": "historical_ads",
    "status": "ok",
    "placeholder": false,
    "generated_at": "2026-12-29T05:12:00.380798+00:00",
    "trace_id": "0c1a6e77553c40b1af5e09570c3e1600",
    "row_count": 10,
    "freshness_seconds": null,
    "provenance": [
      {
        "table": "cpw_app.ads_street_daily",
        "partition": "20260907",
        "formula": null
      }
    ]
  }
}
~~~

## GET /supply-demand/gaps?dt=2026-09-07

~~~powershell
Invoke-RestMethod 'http://127.0.0.1:8320/api/v1/supply-demand/gaps?dt=2026-09-07' | ConvertTo-Json -Depth 10
~~~

~~~json
{
  "data": {
    "items": [
      {
        "grid_id": "92_131",
        "xzq_name": "普陀区",
        "jd_name": "桃浦镇",
        "pile_cnt": 4,
        "veh_avg": 90.75,
        "chg_avg": 4.5625,
        "load_ratio": 0.4905505952380952,
        "avg_free": 1.1204819277108433,
        "veh_p99": 127.6541666666667,
        "pile_p50": 9.0,
        "demand_score": 71.09051147305544,
        "supply_score": 44.44444444444444,
        "pressure_score": 49.05505952380952,
        "gap_score": 60.59613690890669,
        "gap_rank": 1,
        "idle_rank": null,
        "dt": "20260907"
      }
    ],
    "idle": [
      {
        "grid_id": "116_139",
        "xzq_name": "黄浦区",
        "jd_name": "南京东路街道",
        "pile_cnt": 46,
        "veh_avg": 126.47916666666667,
        "chg_avg": 6.041666666666667,
        "load_ratio": 0.008603746159530199,
        "avg_free": 37.329787234042556,
        "veh_p99": 127.6541666666667,
        "pile_p50": 9.0,
        "demand_score": 99.0795443418089,
        "supply_score": 100.0,
        "pressure_score": 0.8603746159530199,
        "gap_score": 44.843907338599905,
        "gap_rank": 418,
        "idle_rank": 1,
        "dt": "20260907"
      }
    ]
  },
  "meta": {
    "source": "mysql",
    "source_mode": "historical_ads",
    "status": "ok",
    "placeholder": false,
    "generated_at": "2026-12-29T05:12:00.427440+00:00",
    "trace_id": "7d62d04b9ea2408791a368074cd6f299",
    "row_count": 100,
    "freshness_seconds": null,
    "provenance": [
      {
        "table": "cpw_app.ads_grid_gap",
        "partition": "20260907",
        "formula": "Hive gap_rank / idle_rank"
      }
    ]
  }
}
~~~

## GET /realtime/current

> 以下为旧窗口样例。要读当前正式或演示窗口，分别通过 8197、8198 访问相同路径。演示另有 `data.demo.ingest` 消费进度。网关健康接口返回的写能力以[近期响应](requirements-audit/get-health.json)为准，P3 的调规则与确认告警都会写库。

~~~powershell
Invoke-RestMethod 'http://127.0.0.1:8320/api/v1/realtime/current' | ConvertTo-Json -Depth 10
~~~

~~~json
{
  "data": {
    "slot": 72,
    "window_start": "2026-09-07T17:45:00.000+08:00",
    "window_end": "2026-09-07T18:00:00.000+08:00",
    "last_update": "2026-12-29T00:56:02.356+08:00",
    "window_updated_at": "2026-12-29T00:56:01.155+08:00",
    "event_ts": 1788775180000,
    "late_events": 2,
    "source_mode": "ods_replay",
    "realtime": {
      "charge_load": 204550.6,
      "veh": 412834.0,
      "chg_veh": 17030.0,
      "online_piles": 45716.0,
      "missing_grids": 880,
      "missing_ratio": 0.176,
      "alert_count": 1123
    },
    "offline": {
      "grids": 5000,
      "charge_load": 204550.6,
      "veh": 412834.0,
      "chg_veh": 17030.0
    },
    "delta": {
      "charge_load": 0.0,
      "veh": 0.0,
      "chg_veh": 0.0
    },
    "alerts": [
      {
        "alert_id": "R-MISSING|202609071745|CITY",
        "rule_id": "R-MISSING",
        "level": "p1",
        "grid_id": null,
        "metric_value": 0.176,
        "threshold": 0.05,
        "ack_at": null,
        "slot": 72,
        "status": "active"
      }
    ]
  },
  "meta": {
    "source": "mysql",
    "source_mode": "ods_replay",
    "placeholder": false,
    "status": "stale",
    "trace_id": "86ce630fba2c4de884e011b0ebd321a2",
    "row_count": 1,
    "generated_at": "2026-12-29T13:12:00.494656+08:00",
    "provenance": [
      {
        "table": "cpw_app.rt_status"
      }
    ]
  }
}
~~~

## GET /rules

~~~powershell
Invoke-RestMethod 'http://127.0.0.1:8320/api/v1/rules' | ConvertTo-Json -Depth 10
~~~

~~~json
{
  "data": {
    "rules": [
      {
        "id": "R-OVERLOAD",
        "priority": "p0",
        "threshold": 0.05,
        "adjustable": false
      }
    ]
  },
  "meta": {
    "source": "mysql",
    "source_mode": "ods_replay",
    "placeholder": false,
    "status": "ok",
    "trace_id": "718b5b7eedc841959585d00ee6b54245",
    "row_count": 3,
    "generated_at": "2026-12-29T13:12:00.526506+08:00",
    "provenance": [
      {
        "table": "cpw_app.rt_rule_config"
      }
    ]
  }
}
~~~

## GET /alerts

~~~powershell
Invoke-RestMethod 'http://127.0.0.1:8320/api/v1/alerts' | ConvertTo-Json -Depth 10
~~~

~~~json
{
  "data": {
    "items": [
      {
        "alert_id": "R-MISSING|202609071745|CITY",
        "rule_id": "R-MISSING",
        "level": "p1",
        "grid_id": null,
        "metric_value": 0.176,
        "threshold": 0.05,
        "ack_at": null,
        "slot": 72,
        "status": "active"
      }
    ]
  },
  "meta": {
    "source": "mysql",
    "source_mode": "ods_replay",
    "placeholder": false,
    "status": "ok",
    "trace_id": "638195dd9df8436ab8666f7931b48906",
    "row_count": 1123,
    "generated_at": "2026-12-29T13:12:00.591405+08:00",
    "provenance": [
      {
        "table": "cpw_app.rt_active_alert"
      }
    ]
  }
}
~~~

## GET /forecast/metrics?dt=2026-09-07

~~~powershell
Invoke-RestMethod 'http://127.0.0.1:8320/api/v1/forecast/metrics?dt=2026-09-07' | ConvertTo-Json -Depth 10
~~~

~~~json
{
  "data": {
    "date": "2026-09-07",
    "model_version": "cpw-swin-v5",
    "placeholder": false,
    "horizon": 1,
    "metrics": {
      "wape": 0.39900566208631955,
      "mae_kw": 8.319816934560855,
      "rmse_kw": 19.760244233096007,
      "city_wape": 0.018540052211059588,
      "n": 451070
    },
    "baseline": {
      "wape": 0.460837978330371,
      "mae_kw": 9.609105786003495,
      "rmse_kw": 22.151232973029217,
      "city_wape": 0.020980152826470096,
      "n": 451070
    },
    "baseline_name": "grid_slot_mean",
    "coverage": 0.8874830957501053,
    "city_coverage": 0.96875,
    "relative_gain": 0.13417365571316775,
    "wape": 0.39900566208631955,
    "mae_kw": 8.319816934560855,
    "rmse_kw": 19.760244233096007,
    "city_wape": 0.018540052211059588,
    "n": 451070
  },
  "meta": {
    "source": "mysql",
    "source_mode": "historical_replay",
    "status": "ok",
    "model": "Swin-MoE v5",
    "row_count": 1,
    "generated_at": "2026-12-28T14:02:16.540445+00:00",
    "served_at": "2026-12-29T05:12:00.618075+00:00",
    "trace_id": "b781ecce900248b6975b6f6e4c6854db",
    "provenance": [
      {
        "table": "cpw_app.ads_forecast_metrics",
        "partition": "20260907"
      }
    ],
    "interval_method": "验证残差 P05–P95 · 曲线按有效网格合计，指标按网格计算",
    "release_id": "cpw-dws-v5-20260907-63dc369943ed",
    "dataset_id": "cpw-dws-82-e89ecdfc746a",
    "dataset_sha256": "e89ecdfc746a838a2cbfeda47face943305427aa10cb8984a35d11da9496f048",
    "release_manifest_sha256": "63dc369943ed2ba5e04f98a44f6cefbd212656c2242d3271fe9fc9c0e8263cad",
    "weight_sha256": "9a4d05f17139429e7f86bf4934c2e89dcebaaed76d779c61a4094af28028501d",
    "model_version": "cpw-swin-v5",
    "input_schema": "cpw-dws-inference-v1",
    "placeholder": false,
    "trained_at": "2026-12-28T07:06:46.640438+00:00",
    "evaluated_at": "2026-12-28T14:02:16.540445+00:00"
  }
}
~~~

## GET /forecast/series?dt=2026-09-07

~~~powershell
Invoke-RestMethod 'http://127.0.0.1:8320/api/v1/forecast/series?dt=2026-09-07' | ConvertTo-Json -Depth 10
~~~

~~~json
{
  "data": {
    "date": "2026-09-07",
    "model_version": "cpw-swin-v5",
    "placeholder": false,
    "horizon": 1,
    "metrics": {
      "wape": 0.39900566208631955,
      "mae_kw": 8.319816934560855,
      "rmse_kw": 19.760244233096007,
      "city_wape": 0.018540052211059588,
      "n": 451070
    },
    "baseline": {
      "wape": 0.460837978330371,
      "mae_kw": 9.609105786003495,
      "rmse_kw": 22.151232973029217,
      "city_wape": 0.020980152826470096,
      "n": 451070
    },
    "baseline_name": "grid_slot_mean",
    "coverage": 0.8874830957501053,
    "city_coverage": 0.96875,
    "relative_gain": 0.13417365571316775,
    "points": [
      {
        "slot": 1,
        "pred_kw": 25948.10028505465,
        "actual_kw": 25996.999970436096,
        "lower_kw": 19330.34816349973,
        "upper_kw": 31808.63895165082,
        "n_scored": 4802,
        "n_predicted": 5000,
        "fault": false
      }
    ]
  },
  "meta": {
    "source": "mysql",
    "source_mode": "historical_replay",
    "status": "ok",
    "model": "Swin-MoE v5",
    "row_count": 96,
    "generated_at": "2026-12-28T14:02:16.540445+00:00",
    "served_at": "2026-12-29T05:12:00.647695+00:00",
    "trace_id": "1c6f2a340d6c4db1b27272c1562fdc69",
    "provenance": [
      {
        "table": "cpw_app.ads_forecast_series",
        "partition": "20260907"
      }
    ],
    "interval_method": "验证残差 P05–P95 · 曲线按有效网格合计，指标按网格计算",
    "release_id": "cpw-dws-v5-20260907-63dc369943ed",
    "dataset_id": "cpw-dws-82-e89ecdfc746a",
    "dataset_sha256": "e89ecdfc746a838a2cbfeda47face943305427aa10cb8984a35d11da9496f048",
    "release_manifest_sha256": "63dc369943ed2ba5e04f98a44f6cefbd212656c2242d3271fe9fc9c0e8263cad",
    "weight_sha256": "9a4d05f17139429e7f86bf4934c2e89dcebaaed76d779c61a4094af28028501d",
    "model_version": "cpw-swin-v5",
    "input_schema": "cpw-dws-inference-v1",
    "placeholder": false,
    "trained_at": "2026-12-28T07:06:46.640438+00:00",
    "evaluated_at": "2026-12-28T14:02:16.540445+00:00"
  }
}
~~~

## GET /forecast/grids/100_119?dt=2026-09-07

~~~powershell
Invoke-RestMethod 'http://127.0.0.1:8320/api/v1/forecast/grids/100_119?dt=2026-09-07' | ConvertTo-Json -Depth 10
~~~

~~~json
{
  "data": {
    "grid_id": "100_119",
    "points": [
      {
        "slot": 1,
        "p96": "00:00",
        "time_idx": 576,
        "pred_kw": 4.574300765991211,
        "actual_kw": 10.300000190734863,
        "lower_kw": 0.0,
        "upper_kw": 24.642629051208463,
        "pred_veh": 0.8963941931724548,
        "missing_rate": 0.18292683362960815,
        "dirty": 0,
        "scored": 1
      }
    ],
    "date": "2026-09-07",
    "horizon": 1
  },
  "meta": {
    "source": "mysql",
    "source_mode": "historical_replay",
    "status": "ok",
    "model": "Swin-MoE v5",
    "row_count": 96,
    "generated_at": "2026-12-28T14:02:16.540445+00:00",
    "served_at": "2026-12-29T05:12:00.683054+00:00",
    "trace_id": "23d6e37b8c7e4ad2a378d83e5ff55e5f",
    "provenance": [
      {
        "table": "cpw_app.ads_forecast",
        "partition": "20260907"
      }
    ],
    "interval_method": "验证残差 P05–P95 · 曲线按有效网格合计，指标按网格计算",
    "release_id": "cpw-dws-v5-20260907-63dc369943ed",
    "dataset_id": "cpw-dws-82-e89ecdfc746a",
    "dataset_sha256": "e89ecdfc746a838a2cbfeda47face943305427aa10cb8984a35d11da9496f048",
    "release_manifest_sha256": "63dc369943ed2ba5e04f98a44f6cefbd212656c2242d3271fe9fc9c0e8263cad",
    "weight_sha256": "9a4d05f17139429e7f86bf4934c2e89dcebaaed76d779c61a4094af28028501d",
    "model_version": "cpw-swin-v5",
    "input_schema": "cpw-dws-inference-v1",
    "placeholder": false,
    "trained_at": "2026-12-28T07:06:46.640438+00:00",
    "evaluated_at": "2026-12-28T14:02:16.540445+00:00"
  }
}
~~~

## GET /forecast/alerts?dt=2026-09-07

~~~powershell
Invoke-RestMethod 'http://127.0.0.1:8320/api/v1/forecast/alerts?dt=2026-09-07' | ConvertTo-Json -Depth 10
~~~

~~~json
{
  "data": {
    "date": "2026-09-07",
    "slot": 0,
    "horizon": 4,
    "items": [
      {
        "grid_id": "102_156",
        "jd_name": "虹梅路街道",
        "xzq_name": "徐汇区",
        "input_time_idx": 575,
        "target_time_idx": 576,
        "slot": 1,
        "horizon": 1,
        "pred_kw": 24.29755401611328,
        "pred_veh": 9.124265670776367,
        "capacity_kw": 655,
        "pile_cnt": 8,
        "overload": false,
        "queue": true,
        "level": "queue",
        "risk_level": "warning",
        "status": "ok"
      }
    ],
    "windows": [
      {
        "slot": 1,
        "horizon": 1,
        "level": "queue",
        "count": 34,
        "overload": 0,
        "queue": 34,
        "both": 0,
        "risk_level": "warning",
        "status": "ok"
      }
    ],
    "thresholds": {
      "overload": 0.9,
      "queue": 0.8,
      "trial": false,
      "mode": "official",
      "official_overload": 0.9,
      "official_queue": 0.8
    },
    "total": 151,
    "placeholder": false
  },
  "meta": {
    "source": "mysql",
    "source_mode": "historical_replay",
    "status": "ok",
    "model": "Swin-MoE v5",
    "row_count": 151,
    "generated_at": "2026-12-28T14:02:16.540445+00:00",
    "served_at": "2026-12-29T05:12:00.704572+00:00",
    "trace_id": "0e1f257e24f444f9a8d4abc829ae6677",
    "provenance": [
      {
        "table": "cpw_app.ads_forecast_metrics",
        "partition": "20260907"
      }
    ],
    "interval_method": "验证残差 P05–P95 · 曲线按有效网格合计，指标按网格计算",
    "release_id": "cpw-dws-v5-20260907-63dc369943ed",
    "dataset_id": "cpw-dws-82-e89ecdfc746a",
    "dataset_sha256": "e89ecdfc746a838a2cbfeda47face943305427aa10cb8984a35d11da9496f048",
    "release_manifest_sha256": "63dc369943ed2ba5e04f98a44f6cefbd212656c2242d3271fe9fc9c0e8263cad",
    "weight_sha256": "9a4d05f17139429e7f86bf4934c2e89dcebaaed76d779c61a4094af28028501d",
    "model_version": "cpw-swin-v5",
    "input_schema": "cpw-dws-inference-v1",
    "placeholder": false,
    "trained_at": "2026-12-28T07:06:46.640438+00:00",
    "evaluated_at": "2026-12-28T14:02:16.540445+00:00"
  }
}
~~~

## GET /forecast/release

~~~powershell
Invoke-RestMethod 'http://127.0.0.1:8320/api/v1/forecast/release' | ConvertTo-Json -Depth 10
~~~

~~~json
{
  "data": {
    "release_id": "cpw-dws-v5-20260907-63dc369943ed",
    "dataset_id": "cpw-dws-82-e89ecdfc746a",
    "dataset_sha256": "e89ecdfc746a838a2cbfeda47face943305427aa10cb8984a35d11da9496f048",
    "release_manifest_sha256": "63dc369943ed2ba5e04f98a44f6cefbd212656c2242d3271fe9fc9c0e8263cad",
    "weight_sha256": "9a4d05f17139429e7f86bf4934c2e89dcebaaed76d779c61a4094af28028501d",
    "model_version": "cpw-swin-v5",
    "input_schema": "cpw-dws-inference-v1",
    "placeholder": false,
    "trained_at": "2026-12-28T07:06:46.640438+00:00",
    "evaluated_at": "2026-12-28T14:02:16.540445+00:00",
    "source": "cpw_dws.dws_model_82/20260901-20260907",
    "channels": [
      "power__charge_load"
    ],
    "feature_count": 82,
    "input_time_idx": [
      575
    ],
    "target_time_idx": [
      576
    ],
    "replay_date": "2026-09-07",
    "slot_semantics": "slot 1 starts at 00:00; inference slot is the last completed input; alerts slot is input slot on replay date, 0 is previous-day slot96",
    "horizon": 1,
    "warning_leads": [
      1
    ],
    "overload_threshold": 0.9,
    "queue_default": 0.8,
    "risk_mapping": {
      "overload": "critical",
      "queue": "warning",
      "normal": "normal",
      "missing": null
    },
    "watch": "reserved, never fabricated",
    "interval": {
      "method": "DWS validation actual minus forecast P05/P95, H1; city sums on paired grids",
      "grid": [
        -20.192577362060543
      ],
      "city": [
        -6617.75212155492
      ]
    },
    "missing_policy": "JSON null preserves missing channels; dirty=true masks the complete grid row; observed zero remains zero",
    "context_policy": "unsubmitted grids use same-time frozen DWS input; prior-day statistics and Sep4 recursive covariates are frozen; only the course replay range is supported"
  },
  "meta": {
    "source": "mysql",
    "source_mode": "historical_replay",
    "status": "ok",
    "model": "Swin-MoE v5",
    "row_count": 1,
    "generated_at": "2026-12-28T14:02:16.540445+00:00",
    "served_at": "2026-12-29T05:12:00.739115+00:00",
    "trace_id": "c81ce339ea244d38ad18998a15eb0f12",
    "provenance": [
      {
        "table": "cpw_app.ads_forecast_metrics",
        "partition": "20260907"
      }
    ],
    "interval_method": "验证残差 P05–P95 · 曲线按有效网格合计，指标按网格计算",
    "release_id": "cpw-dws-v5-20260907-63dc369943ed",
    "dataset_id": "cpw-dws-82-e89ecdfc746a",
    "dataset_sha256": "e89ecdfc746a838a2cbfeda47face943305427aa10cb8984a35d11da9496f048",
    "release_manifest_sha256": "63dc369943ed2ba5e04f98a44f6cefbd212656c2242d3271fe9fc9c0e8263cad",
    "weight_sha256": "9a4d05f17139429e7f86bf4934c2e89dcebaaed76d779c61a4094af28028501d",
    "model_version": "cpw-swin-v5",
    "input_schema": "cpw-dws-inference-v1",
    "placeholder": false,
    "trained_at": "2026-12-28T07:06:46.640438+00:00",
    "evaluated_at": "2026-12-28T14:02:16.540445+00:00"
  }
}
~~~

## GET /forecast/grids/100_119/outlook?slot=72

~~~powershell
Invoke-RestMethod 'http://127.0.0.1:8320/api/v1/forecast/grids/100_119/outlook?slot=72' | ConvertTo-Json -Depth 10
~~~

~~~json
{
  "data": {
    "grid_id": "100_119",
    "date": "2026-09-07",
    "slot": 72,
    "input_at": "2026-09-07T17:45:00+08:00",
    "issued_at": "2026-09-07T18:00:00+08:00",
    "input_time_idx": 647,
    "capacity_kw": 1461.0,
    "pile_cnt": 9,
    "thresholds": {
      "overload": 0.9,
      "queue": 0.8,
      "mode": "official",
      "trial": false,
      "operator": ">",
      "overload_kw": 1314.9,
      "queue_vehicles": 7.2
    },
    "points": [
      {
        "horizon": 1,
        "minutes": 15,
        "slot": 73,
        "target_time_idx": 648,
        "target_at": "2026-09-07T18:00:00+08:00",
        "pred_kw": 24.424406051635742,
        "pred_veh": 1.77227783203125,
        "reported_types": null,
        "lower_kw": 4.231828689575199,
        "upper_kw": 44.49273433685299,
        "overload": false,
        "queue": false,
        "level": "normal",
        "risk_level": "normal",
        "status": "ok",
        "missing_reason": null
      }
    ]
  },
  "meta": {
    "release_id": "cpw-dws-v5-20260907-63dc369943ed",
    "dataset_id": "cpw-dws-82-e89ecdfc746a",
    "dataset_sha256": "e89ecdfc746a838a2cbfeda47face943305427aa10cb8984a35d11da9496f048",
    "release_manifest_sha256": "63dc369943ed2ba5e04f98a44f6cefbd212656c2242d3271fe9fc9c0e8263cad",
    "weight_sha256": "9a4d05f17139429e7f86bf4934c2e89dcebaaed76d779c61a4094af28028501d",
    "model_version": "cpw-swin-v5",
    "input_schema": "cpw-dws-inference-v1",
    "placeholder": false,
    "trained_at": "2026-12-28T07:06:46.640438+00:00",
    "evaluated_at": "2026-12-28T14:02:16.540445+00:00",
    "source_mode": "historical_replay",
    "scenario": false,
    "generated_at": "2026-12-28T14:02:16.540445+00:00",
    "method": "v5 H1 plus recursive load and Sep 4 covariates",
    "vehicle_method": "v5 charging vehicle output",
    "provenance": [
      {
        "table": "cpw_app.ads_forecast_metrics",
        "partition": "20260907"
      }
    ],
    "trace_id": "94d4797bee1e4746a891e97e5549b029",
    "source": "forecast_archive",
    "status": "ok",
    "row_count": 4,
    "interval_horizon": 1,
    "interval_method": "validation residual P05/P95",
    "served_at": "2026-12-29T05:12:00.790397+00:00"
  }
}
~~~

## GET /forecast/grids/100_119/outlook?slot=72&model=full82

~~~powershell
Invoke-RestMethod 'http://127.0.0.1:8320/api/v1/forecast/grids/100_119/outlook?slot=72&model=full82' | ConvertTo-Json -Depth 10
~~~

~~~json
{
  "data": {
    "grid_id": "100_119",
    "date": "2026-09-07",
    "slot": 72,
    "input_at": "2026-09-07T17:45:00+08:00",
    "issued_at": "2026-09-07T18:00:00+08:00",
    "input_time_idx": 647,
    "capacity_kw": 1461.0,
    "pile_cnt": 9,
    "thresholds": {
      "overload": 0.9,
      "queue": 0.8,
      "mode": "official",
      "trial": false,
      "operator": ">",
      "overload_kw": 1314.9,
      "queue_vehicles": 7.2
    },
    "points": [
      {
        "horizon": 1,
        "minutes": 15,
        "slot": 73,
        "target_time_idx": 648,
        "target_at": "2026-09-07T18:00:00+08:00",
        "pred_kw": 22.642240524291992,
        "pred_veh": 2.0520846843719482,
        "reported_types": 5,
        "lower_kw": 2.6515274047851562,
        "upper_kw": 43.077457427978516,
        "overload": false,
        "queue": false,
        "level": "normal",
        "risk_level": "normal",
        "status": "ok",
        "missing_reason": null
      }
    ]
  },
  "meta": {
    "model_version": "cpw-swin-full82-v1",
    "release_id": "full82-20260907-acbc10f102c153c4",
    "dataset_id": "cpw-dws-82-e89ecdfc746a",
    "dataset_sha256": "e89ecdfc746a838a2cbfeda47face943305427aa10cb8984a35d11da9496f048",
    "input_schema": "cpw-dws-inference-v1",
    "weight_sha256": "f7e2bb9b5c85215e4a6c38b29589241ba3419671d52ab7ab6d705a269dc6480d",
    "generated_at": "2026-12-29T02:58:16.023750+00:00",
    "trained_at": "2026-12-29T02:36:45.517935+00:00",
    "method": "H1 frozen masked full82; H2-H4 recursive 82 channels with original input mask and prior days only",
    "source_mode": "experimental_replay",
    "scenario": true,
    "release_manifest_sha256": "0a22b07433bf1d61660bdaa91d3adb9668215396d0591431ca3b7b215d3d6575",
    "provenance": [
      {
        "file": "rollout-17.8/four_steps.npz",
        "sha256": "acbc10f102c153c437e1d26ac5e264a94f57142fd7d4de7101c47ad1269f264e"
      }
    ],
    "vehicle_method": "sum of available predicted charging counts across six types; all absent means unavailable",
    "trace_id": "d6bc92d195084765ad6ed82d50495f8d",
    "source": "forecast_archive",
    "placeholder": false,
    "status": "ok",
    "row_count": 4,
    "interval_horizon": 1,
    "interval_method": "validation residual P05/P95",
    "served_at": "2026-12-29T05:12:00.807391+00:00"
  }
}
~~~

## 82 通道顺序

JSON 数组索引从 0 开始。网侧前三项为 kW。桩侧 t/o/f/p 分别为总数、占用、空闲、功率，换电订单单列。车辆分六类，各含总数、行驶、停放、充电、平均 SOC。具体口径参照[原始数据字典](../01-数据/数据字典.md)。

|索引|通道|Hive 别名|
|---:|---|---|
|0|power__charge_load|power__charge_load|
|1|power__pv_gen|power__pv_gen|
|2|power__station_load|power__station_load|
|3|pile__v2g_30_t|pile__v2g_30_t|
|4|pile__v2g_30_o|pile__v2g_30_o|
|5|pile__v2g_30_f|pile__v2g_30_f|
|6|pile__v2g_30_p|pile__v2g_30_p|
|7|pile__v2g_60_t|pile__v2g_60_t|
|8|pile__v2g_60_o|pile__v2g_60_o|
|9|pile__v2g_60_f|pile__v2g_60_f|
|10|pile__v2g_60_p|pile__v2g_60_p|
|11|pile__v2g_120_t|pile__v2g_120_t|
|12|pile__v2g_120_o|pile__v2g_120_o|
|13|pile__v2g_120_f|pile__v2g_120_f|
|14|pile__v2g_120_p|pile__v2g_120_p|
|15|pile__v2g_inf_t|pile__v2g_inf_t|
|16|pile__v2g_inf_o|pile__v2g_inf_o|
|17|pile__v2g_inf_f|pile__v2g_inf_f|
|18|pile__v2g_inf_p|pile__v2g_inf_p|
|19|pile__ac_t|pile__ac_t|
|20|pile__ac_o|pile__ac_o|
|21|pile__ac_f|pile__ac_f|
|22|pile__ac_p|pile__ac_p|
|23|pile__dc_30_t|pile__dc_30_t|
|24|pile__dc_30_o|pile__dc_30_o|
|25|pile__dc_30_f|pile__dc_30_f|
|26|pile__dc_30_p|pile__dc_30_p|
|27|pile__dc_60_t|pile__dc_60_t|
|28|pile__dc_60_o|pile__dc_60_o|
|29|pile__dc_60_f|pile__dc_60_f|
|30|pile__dc_60_p|pile__dc_60_p|
|31|pile__dc_120_t|pile__dc_120_t|
|32|pile__dc_120_o|pile__dc_120_o|
|33|pile__dc_120_f|pile__dc_120_f|
|34|pile__dc_120_p|pile__dc_120_p|
|35|pile__dc_250_t|pile__dc_250_t|
|36|pile__dc_250_o|pile__dc_250_o|
|37|pile__dc_250_f|pile__dc_250_f|
|38|pile__dc_250_p|pile__dc_250_p|
|39|pile__dc_480_t|pile__dc_480_t|
|40|pile__dc_480_o|pile__dc_480_o|
|41|pile__dc_480_f|pile__dc_480_f|
|42|pile__dc_480_p|pile__dc_480_p|
|43|pile__dc_1k_t|pile__dc_1k_t|
|44|pile__dc_1k_o|pile__dc_1k_o|
|45|pile__dc_1k_f|pile__dc_1k_f|
|46|pile__dc_1k_p|pile__dc_1k_p|
|47|pile__dc_inf_t|pile__dc_inf_t|
|48|pile__dc_inf_o|pile__dc_inf_o|
|49|pile__dc_inf_f|pile__dc_inf_f|
|50|pile__dc_inf_p|pile__dc_inf_p|
|51|pile__swap_orders|pile__swap_orders|
|52|vehicle__出租车__num_vehicle|vehicle__taxi__num_vehicle|
|53|vehicle__出租车__num_vehicle_d|vehicle__taxi__num_vehicle_d|
|54|vehicle__出租车__num_vehicle_p|vehicle__taxi__num_vehicle_p|
|55|vehicle__出租车__num_vehicle_c|vehicle__taxi__num_vehicle_c|
|56|vehicle__出租车__avg_soc|vehicle__taxi__avg_soc|
|57|vehicle__网约车__num_vehicle|vehicle__ride_hailing__num_vehicle|
|58|vehicle__网约车__num_vehicle_d|vehicle__ride_hailing__num_vehicle_d|
|59|vehicle__网约车__num_vehicle_p|vehicle__ride_hailing__num_vehicle_p|
|60|vehicle__网约车__num_vehicle_c|vehicle__ride_hailing__num_vehicle_c|
|61|vehicle__网约车__avg_soc|vehicle__ride_hailing__avg_soc|
|62|vehicle__私家车__num_vehicle|vehicle__private_car__num_vehicle|
|63|vehicle__私家车__num_vehicle_d|vehicle__private_car__num_vehicle_d|
|64|vehicle__私家车__num_vehicle_p|vehicle__private_car__num_vehicle_p|
|65|vehicle__私家车__num_vehicle_c|vehicle__private_car__num_vehicle_c|
|66|vehicle__私家车__avg_soc|vehicle__private_car__avg_soc|
|67|vehicle__重型卡车__num_vehicle|vehicle__heavy_truck__num_vehicle|
|68|vehicle__重型卡车__num_vehicle_d|vehicle__heavy_truck__num_vehicle_d|
|69|vehicle__重型卡车__num_vehicle_p|vehicle__heavy_truck__num_vehicle_p|
|70|vehicle__重型卡车__num_vehicle_c|vehicle__heavy_truck__num_vehicle_c|
|71|vehicle__重型卡车__avg_soc|vehicle__heavy_truck__avg_soc|
|72|vehicle__轻重型卡车__num_vehicle|vehicle__light_medium_truck__num_vehicle|
|73|vehicle__轻重型卡车__num_vehicle_d|vehicle__light_medium_truck__num_vehicle_d|
|74|vehicle__轻重型卡车__num_vehicle_p|vehicle__light_medium_truck__num_vehicle_p|
|75|vehicle__轻重型卡车__num_vehicle_c|vehicle__light_medium_truck__num_vehicle_c|
|76|vehicle__轻重型卡车__avg_soc|vehicle__light_medium_truck__avg_soc|
|77|vehicle__公交车__num_vehicle|vehicle__bus__num_vehicle|
|78|vehicle__公交车__num_vehicle_d|vehicle__bus__num_vehicle_d|
|79|vehicle__公交车__num_vehicle_p|vehicle__bus__num_vehicle_p|
|80|vehicle__公交车__num_vehicle_c|vehicle__bus__num_vehicle_c|
|81|vehicle__公交车__avg_soc|vehicle__bus__avg_soc|
