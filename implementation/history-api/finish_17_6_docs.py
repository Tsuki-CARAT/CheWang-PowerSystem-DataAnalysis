"""Refresh current entry points, retaining historical reports and legacy schema."""
from pathlib import Path
import hashlib
import json
import re
from datetime import datetime, timezone
import httpx

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[1]
MODEL = ROOT/"preparation/model"
E = BASE/"evidence"

def prepend(path, marker, text):
    content = path.read_text(encoding="utf-8")
    if marker not in content:
        path.write_text(text+"\n\n"+content,encoding="utf-8")

legacy=MODEL/"forecast_openapi.legacy-panel-v5.json"
current=MODEL/"forecast_openapi.json"
if not legacy.exists():
    old=json.loads(current.read_text(encoding="utf-8"))
    assert old["info"]["version"]=="5"
    legacy.write_bytes(current.read_bytes())
with httpx.Client(trust_env=False,timeout=25) as c:
    worker=c.get("http://127.0.0.1:8014/openapi.json").raise_for_status().json()
    gateway=c.get("http://127.0.0.1:8320/openapi.json").raise_for_status().json()
    assert worker["info"]["version"]=="17.6"
    current.write_text(json.dumps(worker,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    (MODEL/"forecast_gateway_openapi.json").write_text(json.dumps(gateway,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

marker="## 当前正式 DWS 入口"
prepend(MODEL/"README.md",marker, """# 正式 DWS Swin-MoE v5 交付入口

## 当前正式 DWS 入口

当前正式服务为 8320 网关及 8014 GPU 推理，release_id 为 cpw-dws-v5-20260907-63dc369943ed。接口路径为 /api/v1/forecast。网关 GET 读取已验收历史回放，POST 使用正式 DWS 历史上下文重新推理。

[第 17.6 步接口与负责人交接](../../implementation/history-api/17.6-统一预测接口与负责人交接.md) · [完成与待办](../../outputs/你负责部分的完成与待办-17.6.md) · [DWS 全天指标](P4-DWS-v5.md) · [当前 GPU OpenAPI](forecast_openapi.json) · [网关 OpenAPI](forecast_gateway_openapi.json)

业务回放 n=451070，WAPE 39.9006%，MAE 8.3198 kW，RMSE 19.7602 kW，基线 WAPE 46.0838%。训练权重来自原面板 v5，正式 DWS 为冻结权重复评。该模型实际输出三目标，与课件完整 82 通道输出存在差异，必须在验收时说明。

当前 8014 不再按 model_version 参数动态切换 v3/v4，旧实现和实验仍保留。下方内容属于历史说明，其旧端口与旧版本选择描述不作为正式接入方式。旧扁平响应结构见 forecast_openapi.legacy-panel-v5.json，当前响应为 data/meta。""")
prepend(MODEL/"model_card.md","## 正式 DWS 模型卡入口","""# 当前模型交付说明

## 正式 DWS 模型卡入口

正式交付为 Swin-MoE v5 的冻结权重及 DWS 复评。结构、训练和 seed 见 [v5](Swin-MoE-v5.md)，正式指标、区间、缺失和预警见 [P4 DWS](P4-DWS-v5.md)，接口和运行边界见 [第 17.6 步](../../implementation/history-api/17.6-统一预测接口与负责人交接.md)。

业务回放 WAPE 39.9006%，n=451070。当前输出三目标，缺真值保留预测但不评分，与课件 82 输出和缺测输出空值的描述有差异。测试仅一日且已经历史实验查看，不能当作新盲测。网格区间覆盖 88.75%，首步告警召回约 48%。v4 仍为独立对照。以下保留原 v3 模型卡以供追溯。""")
prepend(BASE/"README.md","## 第 17.6 步当前状态","""# 当前数据接口与 DWS 推理

## 第 17.6 步当前状态

[统一接口与负责人交接](17.6-统一预测接口与负责人交接.md) · [你负责部分的待办](../../outputs/你负责部分的完成与待办-17.6.md)

8014 已切换到隔离 GPU 的正式 DWS 服务，8320 /api/v1/forecast 提供统一入口，release_id=cpw-dws-v5-20260907-63dc369943ed。44 项接口测试、实际模型停服与恢复、三条预测追溯、生产构建、11 项前端测试以及生产构建 P4 浏览器测试均已通过。

独立前端 worktree 的 Forecast.vue 已有本地修改，补丁在 evidence/frontend-17.6.patch，尚未提交推送。GPU 环境新增接口依赖，未改训练库和权重。当前 chat 仍为预览，真实四源 Agent 尚未完成。下文为 17.2–17.4 的阶段记录，其中未修改前端源码和 GPU 环境的描述仅限当时。""")
platform=ROOT/"implementation/data-platform/README.md"
original=platform.read_text(encoding="utf-8")
archive=platform.with_name("README-initial-plan.md")
if not archive.exists():
    archive.write_text(original,encoding="utf-8")
platform.write_text("""# 本机数据平台当前入口

Compose 项目为 cpw-data-platform，使用 cpw-network。历史初始规划已保留为 [原始计划](README-initial-plan.md)，其中服务为空与规划端口仅代表初始阶段。

当前已搭建单节点 Hadoop/Hive、Spark、MySQL、HBase、Kafka、Flink，历史 ODS/DWD/DWS/ADS 七日已加工，MySQL/HBase 已交付并有专项验收。本机教学部署不具备高可用保障。

## 数据与验收

- [DWD 七日](warehouse/DWD核验报告.md)、[DWS 七日](warehouse/DWS核验报告.md)、[ADS](warehouse/ADS核验报告.md)
- [MySQL 交付](spark/MySQL-delivery.md)、[HBase 访问与 RowKey](hbase/README.md)
- [Kafka/Flink](flink/README.md)、[P3 联调](../history-api/P3-integration.md)
- [正式预测 ADS](warehouse/Forecast-ADS.md)、[统一接口与负责人交接](../history-api/17.6-统一预测接口与负责人交接.md)
- [完成和待办](../../outputs/你负责部分的完成与待办-17.6.md)

## 本机入口

| 组件 | 宿主机入口 | 用途 |
|---|---|---|
| MySQL | 127.0.0.1:13306 | cpw_app，使用受控凭据 |
| HiveServer2 | 127.0.0.1:11000 → 容器10000 | Hive 客户端，不能连接本机其他软件占用的10000 |
| HBase 管理页 | 127.0.0.1:16010、16030 | 管理页，业务使用 Docker 内 HBase 客户端，未提供外部 Thrift/REST |
| Kafka | 127.0.0.1:19092 | ODS 10秒确定性回放 |
| Flink 控制台 | 127.0.0.1:18081 | 作业监测 |
| 数据 API | 127.0.0.1:8320/docs | 历史、实时、预测统一文档 |
| 独立联调前端 | 127.0.0.1:8197 | 三类数据页面，问数仍为预览 |

查询账户权限和跨机访问需要单独落实，不交付写入账户或 secrets 文件。当前不支持其他电脑直接使用本机回环地址。各子目录说明若写未接前端，属于其初次交付记录，后续接口状态以上方 17.6 交接为准。

## 尚需收尾

预测不同版本的受控更新、分层重跑覆盖、Agent 四源真实联合验收和最终交付发布仍待完成。现有原始源数据容量/画像差异已记录，不能把 DIM 的 SOURCE_DIFFERENCES 写成无差异。恢复和重跑前先确认分区、版本和对下游的影响，本轮未自动重跑或重置任何平台。模型训练环境保持独立。
""",encoding="utf-8")

def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))

result=dict(checked_at=datetime.now(timezone.utc).isoformat(),
    scope="17.6 local acceptance, no commit/push/messages or database rewrite",
    release_id="cpw-dws-v5-20260907-63dc369943ed",api_tests=44,frontend_tests=11,
    build_passed=True,production_browser=read_json(E/"prod-dws-ui-verified.json"),
    worker_outage=read_json(E/"dws-worker-outage.json"),
    prediction_trace=read_json(E/"dws-traces.json"),inference=read_json(E/"dws-inference-verified.json"),
    forecast_archive=read_json(BASE/"forecast_verified.json"),handoff_sent=False,
    remaining=["course full82 output and missing-policy discrepancy",
        "cross-version forecast publishing and update acceptance",
        "per-layer partition rerun coverage",
        "complete four-lead archive GET if needed by Agent",
        "real four-source Agent joint acceptance and frontend final merge/deployment",
        "recovery package and authorized GitHub delivery"])
result["evidence_sha256"]={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in E.iterdir()
    if p.is_file() and p.suffix in [".json",".log",".patch"] }
(BASE/"release_17_6_verified.json").write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str)+"\n",encoding="utf-8")
# Validate local Markdown references we introduced, excluding URL and fragment links.
documents=[BASE/"17.6-统一预测接口与负责人交接.md",
    ROOT/"outputs/你负责部分的完成与待办-17.6.md",platform]
count=0
for doc in documents:
    for raw in re.findall(r"\]\(([^)]+)\)",doc.read_text(encoding="utf-8")):
        if "://" not in raw and not raw.startswith("#"):
            path=doc.parent/raw.split("#")[0]
            assert path.exists(),(doc,raw)
            count+=1
print("Verified local document references",count)
print("Saved final acceptance and current OpenAPI, preserved old schema",legacy.name)
