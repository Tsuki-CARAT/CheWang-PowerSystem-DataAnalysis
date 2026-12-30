# 阶段 4：真实 Hive/HBase 集群接入与验收

## 资源边界

Docker Desktop 只按用户批准的上限运行 **10GB**。阶段 4 没有提高该上限，也没有启动 YARN、Flink、Kafka 或 Spark。当前运行的核心服务是 MySQL、HDFS、HBase、HBase REST、Hive Metastore 和 HiveServer2。

## HBase 正式链路

Compose 新增 `cpw-hbase-rest`，宿主机映射 `127.0.0.1:18080`。Agent 的 `HBaseAdapter` 只使用 REST JSON，不使用 Shell，也不把 Master `16010` 或 RegionServer `16030` 当作业务查询端口。

- RowKey Get 只允许 `cpw:street_dim`、`cpw:street_daily`、`cpw:grid_latest`
- 街道曲线只允许一条五位街道代码和 `2026-09-01` 至 `2026-09-07` 的一天
- Scanner 使用 Base64 RowKey 起止范围和列投影，最多返回 96 行
- 适配器拒绝非法 RowKey、写入语句、超范围扫描、空结果和服务断开
- 每次成功回答携带 `source=hbase`、表名、RowKey 或前缀、传输方式、耗时和 `placeholder=false`

已用真实服务验收。

| 操作 | 结果 |
|---|---|
| `cpw:street_dim` Get `06004` | 成功，返回桃浦镇维度记录 |
| `cpw:street_15min` 前缀 `06004|20260907|` | 成功，96 个时段 |
| `cpw:grid_latest` Get `92_131` | 成功，返回网格快照 |
| 非法 RowKey | 在客户端校验阶段拒绝 |
| HBase 服务不可用 | 返回 `unavailable`，不返回缓存或虚构值 |

HBase 四张交付表由现有 TLS 只读账号读取 `cpw_app` MySQL ADS 后导入空的 `cpw:` 命名空间。这个数据来源差异已在 provenance 和交付说明中披露，MySQL 未被写入、删除或覆盖。

## Hive 正式链路

Hive Metastore schema 已用 Hive 官方 `schematool -dbType mysql -initSchema` 初始化。HiveServer2 已通过 `127.0.0.1:11000` 健康检查，并实际完成 `SHOW DATABASES`。为满足 Hive 启动权限，HDFS 仅新增并授权 `/tmp/hive`、`/user/hive/warehouse`、`/user/hive/external` 目录。

当前真实目录只有 `default`，没有 `cpw_ads` 数据库或可核验 ORC 表。`/api/v1/agent/tools` 因此把 Hive 列为不可用，Agent 对明确目录探测返回 `empty`，对普通 Hive 业务问数返回 `unavailable`，并明确说明“已连通但没有 cpw_ads”，不会把镜像存在或管理端口误报成业务数据成功。Hive 适配器只接受本地登记的 `SELECT ... FROM cpw_ads.<table> ... LIMIT n` 模板，拒绝注释、写入、多个语句和其他库表。

## Supervisor 与 API

- `/api/v1/agent/tools` 报告 `hive`、`hbase` 及各自端点的真实 ready 状态
- 显式包含 `HBase` 或 `Hive` 的问题进入集群分支，不经过自由 SQL
- HBase 支持街道曲线、街道日汇总和网格最新快照
- Hive 在没有 `cpw_ads` 时返回可追溯空结果
- 正常问数、预测、实时回放和 SQL 安全边界保持不变

## 验收命令

```powershell
.\.venv\Scripts\python.exe -B -X utf8 check_stage04.py
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider test_resolver.py test_sql_guard.py
```

端到端示例。

```powershell
$body = @{ question = 'HBase 查询桃浦镇 2026-09-07 街道曲线' } | ConvertTo-Json
Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8319/api/v1/chat/sessions/demo/ask `
  -ContentType 'application/json' -Body $body
```
