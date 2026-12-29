"""Cross-check reconciliation and publish the DWD summary after check_dwd.py."""
from load_dwd import HERE, DAYS, execute, preamble
import json

week=json.loads((HERE/'dwd_week.json').read_text())
pilot=json.loads((HERE/'dwd_pilot.json').read_text())
assert week['verified'] and pilot['verified']
day=DAYS[-1]
for k in ('metrics','signatures'):
    assert week[k][day]==pilot[k][day]
daily=week['metrics']
s={k:sum(r[k] for r in daily.values()) for k in daily[day]}
assert s['vehicle_rows']==s['vehicle_clean']+s['vehicle_duplicate']+s['bad_after_dedup']
assert s['long_rows']==12*s['pile_rows']==12*s['aligned']
query="""SELECT 'DELTA',dt,count(*),COUNT(delta_kw),SUM(IF(delta_kw>0.5,1,0)),
       percentile(CAST(ROUND(delta_kw*1000) AS BIGINT),0.5)/1000.0,
       max(delta_kw),sum(if(missing_vehicle=1 AND missing_power=1,1,0))
FROM cpw_dwd.tri_aligned GROUP BY dt ORDER BY dt;
SELECT 'ORPHAN',a.dt,count(*)
FROM cpw_dwd.tri_aligned a LEFT JOIN cpw_dim.dim_grid_capacity g ON a.grid_id=g.grid_id
WHERE g.grid_id IS NULL OR g.pile_cnt=0 GROUP BY a.dt;
"""
(HERE/'dwd_reconcile.sql').write_text(query,encoding='utf8')
out=execute(preamble()+query)
rows=[line.split('\t') for line in out.splitlines() if line.startswith('DELTA\t')]
print(s,rows,flush=True)
assert not any(l.startswith('ORPHAN\t') for l in out.splitlines())
assert [r[1] for r in rows]==DAYS
for _,dt,n,matched,mismatch,median,maximum,both in rows:
    r=daily[dt]
    assert [int(n),int(matched),int(mismatch)]==[r['aligned'],r['matched'],0]
    assert int(n)-r['missing_power']-r['missing_vehicle']+int(both)==r['three_sides']
    assert float(maximum)<=.5
summary="""# 第 7.3 步 DWD 数据质量核验

数据分区为 2026 年 9 月 1–7 日。Hive on Tez 读取 cpw_ods 和 cpw_dim，写入 /cpw/dwd/。表按 dt 分区，存储为 ORC，压缩为 ZSTD。课程源文件已汇总到 15 分钟，未再次求和。

## 每日匹配情况

| 日期 | 桩侧保留键 | 桩网匹配 | 三侧齐全 | 桩网差中位数 kW | 最大差 kW | 两侧都未匹配 |
|---|---:|---:|---:|---:|---:|---:|
"""
for _,dt,n,matched,mismatch,median,maximum,both in rows:
    summary+=f"| {dt} | {int(n):,} | {int(matched):,} | {daily[dt]['three_sides']:,} | {float(median):.3f} | {float(maximum):.6f} | {int(both):,} |\n"
summary+=f"""
桩网差取 12 类桩功率之和与网侧充电负荷之间的绝对差。中位数按 0.001 kW 四舍五入后计算。超过 0.5 kW 的记录为 0。缺测不计入差值。未发现无桩或非法网格混入对齐表。

任务书 §6.3 给出的 458,307 个匹配格点与 9 月 7 日的源键不一致。当天 458,400 个桩侧键中有 6,858 个缺网侧，所以有 451,542 个桩网匹配键，要求车侧也存在后为 444,725 个。缺车和缺网可能同时出现。

## 全周核验

- 车侧 {s['vehicle_rows']:,} 行，按时间戳、网格、车型去掉 {s['vehicle_duplicate']:,} 行重复记录，再过滤 {s['bad_after_dedup']:,} 个非法网格键，留下 {s['vehicle_clean']:,} 行。重复时按原始数值字段的字符串顺序稳定取一条。原始行保留在 ODS，vehicle_keyed 为可追溯中间表。
- 网侧 {s['power_rows']:,} 行，负负荷 {s['negative_power']:,} 行。桩侧 {s['pile_rows']:,} 行，每键展开 12 类得到 {s['long_rows']:,} 行。桩总数不等于占用加空闲的记录为 {s['imbalance']}。负功率 {s['negative_fields']:,} 个字段，涉及 {s['negative_pile']:,} 个桩侧网格时段。
- 以每种桩的额定功率上限乘占用数再加 0.5 kW 为筛查阈值。{s['over_fields']:,} 条超限桩型记录涉及 {s['over_rating']:,} 个网格时段。该规则只识别疑似异常，不能反推出注入比例。异常原值保留，桩型异常以 dwd_pile_long 的 dirty 和 over_rating 为准。
- tri_aligned 共 {s['aligned']:,} 行，桩网有效匹配 {s['matched']:,} 行，三侧齐全 {s['three_sides']:,} 行。车流量和充电车辆数按车型求和，SOC 按有有效 SOC 的车辆数加权。此层以桩为主，missing_15min 只描述已有桩键上的缺车或缺网，缺桩位置待 DWS 补齐。
- dwd_quality_audit 共 {s['audit_rows']:,} 条规则记录，一个键可对应多条规则。按 dt、grid_id、slot、source_side、item、reason 倒查。负值与疑似放大值均不改写。审计分批执行以避免 Tez 计数器超限。
- 9 月 7 日重跑后，各表行数、质量指标以及按行哈希的和、最小值、最大值均一致。此项检验为聚合比对。七天的清洗明细与对齐表主键异常为 0，每个桩键均有 12 个不同类型。完整结果见 dwd_audit.csv、dwd_week.json、dwd_pilot.json、dwd_runs.jsonl。

## 复算

先确保课程集群已启动且 ODS、DIM 已就绪。在项目根目录用 PowerShell 运行。第一条命令重建指定日期 DWD 分区，第二条命令先核验试验分区，再按日期覆盖全周 DWD 并比对，第三条命令只查询现有结果并更新报告。check_dwd.py 使用本地 preparation/model/panel_audit.csv 作为独立对照。已有完整结果时只需第三条。

    python -X utf8 -u implementation/data-platform/warehouse/load_dwd.py 20260907
    python -X utf8 -u implementation/data-platform/warehouse/check_dwd.py
    python -X utf8 -u implementation/data-platform/warehouse/report_dwd.py

查询 9 月 7 日负功率清单可在 Beeline 中执行以下 SQL。

    SELECT grid_id, slot, item, raw_value FROM cpw_dwd.dwd_quality_audit
    WHERE dt='20260907' AND reason='negative_power' ORDER BY grid_id,slot,item;
"""
(HERE/'DWD核验报告.md').write_text(summary,encoding='utf8')
print('report written')
