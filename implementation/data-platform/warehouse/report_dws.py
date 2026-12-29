"""Trace 9/7 loads to DWD, compare pilot and repeat, render the local DWS report."""
import csv, json
from load_dws import HERE, DAYS, execute, preamble, log

def trace():
    sql=preamble()+"""
SELECT 'DWS:dim',count(*),sum(if(pile_cnt>0,1,0)) FROM cpw_dim.dim_grid_capacity;
SELECT 'DWS:power',slot,count(*),cast(round(sum(charge_load)*1000) as bigint)
FROM cpw_dwd.dwd_power_15min WHERE dt='20260907' GROUP BY slot;
SELECT 'DWS:source',slot,count(source_charge_load),cast(round(sum(source_charge_load)*1000) as bigint)
FROM cpw_dws.dws_source WHERE dt='20260907' GROUP BY slot;
SELECT 'DWS:panel',slot,count(charge_load),cast(round(sum(charge_load)*1000) as bigint),
 sum(missing_power),sum(missing_pile),sum(missing_vehicle),sum(missing_15min),sum(fault_window)
FROM cpw_dws.dws_panel WHERE dt='20260907' GROUP BY slot;
"""
    (HERE/'dws_trace.sql').write_text(sql,encoding='utf8')
    parts={'power':{},'source':{},'panel':{}}
    totals=None
    for line in execute(sql).splitlines():
        if line.startswith('DWS:'):
            kind,*vals=line[4:].split('\t')
            numbers=list(map(int,vals))
            if kind=='dim':
                totals=numbers
            else:
                parts[kind][numbers[0]]=numbers[1:]
    if totals!=[28110,5000] or any(set(p)!=set(range(1,97)) for p in parts.values()):
        raise ValueError((totals,[len(p) for p in parts.values()]))
    rows=[]
    for s in range(1,97):
        n,w=parts['power'][s]
        k,y=parts['source'][s]
        b,z,mp,ml,mv,ma,f=parts['panel'][s]
        if w!=y or k+mp!=totals[1] or f!=5000*int(69<=s<=80):
            raise ValueError(('slot discrepancy',s,n,w,k,y,mp,f))
        rows.append(dict(slot=s,p96=f'{(s-1)//4:02}:{(s-1)%4*15:02}',dwd_power_rows=n,
                    dwd_power_kw=w/1000,source_power_rows=k,source_kw=y/1000,aligned_rows=b,
                    aligned_kw=z/1000,unreported_all_grid=totals[0]-n,missing_power=mp,missing_pile=ml,
                    missing_vehicle=mv,missing_15min=ma,fault_rows=f))
    with (HERE/'dws_trace_20260907.csv').open('w',encoding='utf-8-sig',newline='') as out:
        writer=csv.DictWriter(out,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return totals,rows

def render():
    first,week=[json.loads((HERE/f'dws_{label}.json').read_text(encoding='utf8')) for label in ('pilot','week')]
    d=DAYS[-1]
    if not first['verified'] or not week['verified'] or any(
            first[k][d]!=week[k][d] for k in ('signatures','metrics')):
        raise ValueError('Require successful pilot, full week and matching repeat')
    history=[json.loads(line) for line in (HERE/'dws_runs.jsonl').read_text(encoding='utf8').splitlines()]
    times=[r['when'] for r in history if r['phase']=='written' and r['dt']==d]
    if not any(t<first['evaluated_at'] for t in times) or not any(first['evaluated_at']<t<week['evaluated_at'] for t in times):
        raise ValueError('Missing reload evidence')
    m=week['metrics']
    last=m[d]
    total=lambda k:sum(r[k] for r in m.values())
    (grids,piles),rows=trace()
    peak=max(rows,key=lambda r:r['source_kw'])
    unreported=sum(r['unreported_all_grid'] for r in rows if r['fault_rows'])
    missing=sum(r['missing_power'] for r in rows if r['fault_rows'])
    energy=sum(r['source_kw'] for r in rows)/4
    if abs(energy-last['source_wh']/1000)>0.001 or missing!=last['fault_power'] or unreported<missing:
        raise ValueError('Trace totals differ from week')
    daily='\n'.join(f"| {dt} | "+' | '.join(f"{r[k]:,}" for k in
        ['panel_rows','missing_pile','missing_power','missing_vehicle','missing_15min','three_sides','dirty','valid_targets'])+' |'
        for dt,r in m.items())
    body=f"""# DWS 核验报告 · 2026 年 9 月 1 日至 7 日

## 面板完整性

Hive 的 @@cpw_dws.dws_panel@@ 共 **{total('panel_rows'):,} 行**。每天 {piles:,} 个有桩网格，每格 96 个不同的 15 分钟时段。按桩侧已有的 {total('pile_rows'):,} 条记录补出 {total('missing_pile'):,} 个缺桩位置。三侧齐全 {total('three_sides'):,} 行，至少一侧缺测 {total('missing_15min'):,} 行（{total('missing_15min')/total('panel_rows'):.2%}）。三侧齐全仅表示有上报，仍可能含异常。

| 日期 | 行数 | 缺桩 | 缺网 | 缺车 | 任一缺 | 三侧齐全 | 异常 | 可用目标值 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
{daily}

- 逐日检查键、时间、故障标记、缺值、负载率、车辆与充电车辆分车型求和、桩占用与空闲平衡，以及目标时刻。各项错误计数均为 0。详见 [每日核验](dws_audit.csv) 和 [全周 SQL](dws_checks_week.sql)。
- @@missing_pile@@、@@missing_power@@、@@missing_vehicle@@ 反映各自来源是否上报，可能重叠。@@missing_15min@@ 取三者的并集。未上报保留 NULL，实测零值保留 0。@@dirty@@ 单独记录异常，全周 {total('dirty'):,} 条，其中 {total('independent_dirty'):,} 条位于缺桩位置。9 月 7 日桩侧已有记录中 {last['dirty_aligned']:,} 条异常，保留其他来源标记后共 {last['dirty']:,} 条。
- @@load_ratio@@ 为网格对齐负荷除以逐桩额定容量，@@normal_capacity_ratio@@ 使用正常桩容量，分母为零时返回 NULL。两套容量分别为 {last['capacity_kw']:,} 和 {last['normal_capacity_kw']:,} kW。比值乘 100 后显示为百分数。

## 9 月 7 日故障窗口与对账

slot 69–80 对应 17:00 至 19:45 的 12 个起始时刻。未作插值或平滑。

| 统计范围 | 缺测位置 | 应有位置 | 缺测率 |
|---|---:|---:|---:|
| 全量网格，网侧 | {missing:,} | {grids*12:,} | {missing/(grids*12):.2%} |
| 有桩网格，网侧 | {last['fault_power']:,} | {piles*12:,} | {last['fault_power']/(piles*12):.2%} |
| 有桩网格，桩侧 | {last['fault_pile']:,} | {piles*12:,} | {last['fault_pile']/(piles*12):.2%} |
| 有桩网格，车侧 | {last['fault_vehicle']:,} | {piles*12:,} | {last['fault_vehicle']/(piles*12):.2%} |
| 有桩网格，任一侧 | {last['fault_any']:,} | {piles*12:,} | {last['fault_any']/(piles*12):.2%} |

按任务书第 6.3 节，无桩网格负荷定义为 0，无上报也不计业务缺测。前两行均以有桩网格缺网的 {missing:,} 个位置为分子，按全量或有桩范围选取分母。直接用全量应有位置数减去 DWD 网侧上报行数得到 {unreported:,} 个未上报位置（{unreported/(grids*12):.2%}），其中 {unreported-missing:,} 个位于无桩网格。该原始未上报率仅作采集诊断。

[逐时段对账](dws_trace_20260907.csv) 由 [来源 SQL](dws_trace.sql) 直接复算。@@cpw_dwd.dwd_power_15min@@ 与 @@cpw_dws.dws_source.source_charge_load@@ 的 96 个时段功率和逐一相同（精确到 W）。全天网侧电量按功率和乘 0.25 小时得 **{energy:,.2f} kWh**，峰值为 slot {peak['slot']}（{peak['p96']}）的 **{peak['source_kw']:,.1f} kW**。

17:00 网侧合计 {rows[68]['source_kw']:,.1f} kW，按桩侧左连接后为 {rows[68]['aligned_kw']:,.1f} kW。计算全市充电电量与峰值时应使用独立网侧数据。面板在缺桩位置保留时间和维度，将 82 项动态值留空。车、网来源表仅含有桩网格中至少一侧有数据的位置，不能用其行数直接充当缺测率分母。

## 模型接口

- @@cpw_dws.dws_model_82@@ 的六个键与时间字段之后，按 [特征契约](../../../preparation/model/feature_contract.json) 提供网侧 3、桩侧 49、车侧 30 项特征。已按 DESCRIBE 核对列名和顺序。[通道映射](dws_channels.json) 中 index 从 0 起，field 是物理列，hive_alias 是视图英文列，channel 是模型原名。车侧使用英文别名避免元数据库转换中文标识符造成重名。特征读取后可按 @@{{x['hive_alias']: x['channel'] for x in mapping}}@@ 恢复原名。
- @@cpw_dws.dws_target_h1@@ 按目标时刻记录 @@target_kw@@。同网格输入时刻 @@time_idx@@ 连接目标视图的 @@input_time_idx@@，相差 15 分钟。9 月 1 日预热、2–4 日训练、5–6 日验证、7 日测试。仅同一划分内保留跨午夜连接，共 {total('midnight'):,} 条。缺桩、缺网或异常的目标留空。可用目标值计数尚未筛选输入历史窗口，不能直接当成训练样本数。
- 已有 Swin-MoE v5 使用独立来源对齐，此处采用任务书的桩侧主键。未重训，原有评估指标不代表该面板上的表现。

## 重跑与证据

[试跑记录](dws_pilot.json) 和 [全周记录](dws_week.json) 中，9 月 7 日两次覆盖的计数、指标以及两张表的全字段行哈希汇总（和、最小、最大）一致。哈希仅作重跑检查。[运行日志](dws_runs.jsonl) 记录写入时间和 SQL 摘要。

在本目录运行下列命令可重建本层。第一条创建或更新视图并覆盖 9 月 7 日，第二条先核验该日再逐日覆盖全周，第三条只查询并更新本地报告。单独复核已有全周分区可使用 @@python -X utf8 check_dws.py --week-check@@。上游 ODS、DIM、DWD 均只读。

@@@powershell
python -X utf8 -u load_dws.py 20260907
python -X utf8 -u check_dws.py
python -X utf8 -u report_dws.py
@@@
"""
    (HERE/'DWS核验报告.md').write_text(body.replace('@',chr(96)),encoding='utf8')
    log('trace_passed',peak=peak,energy_kwh=round(energy,2),business_missing=missing,raw_unreported=unreported,rows=total('panel_rows'),
        missing_any=total('missing_15min'),dirty=total('dirty'),midnight=total('midnight'))
if __name__=='__main__':
    render()
