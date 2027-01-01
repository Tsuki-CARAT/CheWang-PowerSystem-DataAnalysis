"""Check user-supplied constraints before planning, model calls or business reads."""
import re
from datetime import date, timedelta

if __package__:
    from .selection import selected
else:
    from selection import selected

if __package__:
    from .resolver import DATE, STREET, DISTRICT, normalize, parse_date, QueryError, split_range, DAILY_WORDS, WEEK, RELATIVE, PER_DAY
    from .domain import FIRST, LAST, DISTRICTS, METRICS, DAILY_METRICS, PILE_METRICS, STATIC_ARCHIVE_METRICS
    from .planning import SLOT, terms, hierarchy, street_population
else:
    from resolver import DATE, STREET, DISTRICT, normalize, parse_date, QueryError, split_range, DAILY_WORDS, WEEK, RELATIVE, PER_DAY
    from domain import FIRST, LAST, DISTRICTS, METRICS, DAILY_METRICS, PILE_METRICS, STATIC_ARCHIVE_METRICS
    from planning import SLOT, terms, hierarchy, street_population

DAYS = [(date.fromisoformat(FIRST) + timedelta(days=n)).isoformat()
        for n in range((date.fromisoformat(LAST)-date.fromisoformat(FIRST)).days+1)]
CITY = r"上海市?|全市|全上海|全市范围|所有区|各区|各行政区|全体区|16个?区"
LIVE = r"实时|最新窗口|当前窗口|最新回放|告警"
PRED = r"预测|四步|未来|v5|WAPE|MAE|RMSE"
SCORE = r"评估|精度|准确|WAPE|MAE|RMSE|误差指标"
PERIOD = r"全天|日内|快照|日均|日平均|曲线|分时走势|峰值|峰谷|谷值|最高值|最低值"
RANK = r"排名|排行榜?|榜单|前\d|top\d|各区|各街道|所有区|第1名|哪个区|最多的区|最高的区"
TOP = r"(?:前|top)\d+|\d+(?:个|名)?(?:行政区|区|街道)|各区|所有区|各行政区|第1(?:名|位)?|第一|榜首|首位|冠军"
FOLLOW = r"^(?:那就沿用|换成|改成|再看|同样|接着|沿用|第[一二三四五六七八九十\d]+名)|它|其中|该区|该街道|这个区|这个网格|同一天|同一时段|上次|刚才|上一个|之前的"


class Missing(QueryError):
    def __init__(self, field, question, detail, options=(), hint="", known=None):
        super().__init__(question, "clarify")
        self.card = dict(question=question, detail=detail, missing=[field], hint=hint,
                         options=[dict(label=v, value=v) for v in options])
        self.known = known or {}


def explicit_followup(q, previous):
    """Only explicit references may inherit a single, unambiguous answer scope."""
    if not previous or not (re.search(FOLLOW, q) or re.match(r"第[一二三四五六七八九十\d]+名", q)) or hierarchy(normalize(q)):
        return q
    prev = previous
    # Resolve an ordinal against the rows actually shown in the prior answer.
    ordinal = re.search(r"第([一二三四五六七八九十\d]+)名", q)
    rows = prev.get("_last_rows", [])
    if ordinal and rows:
        token = ordinal[1]
        rank = int(token) if token.isdigit() else {
            "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
            "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
        }.get(token)
        if rank and rank <= len(rows):
            row = rows[rank - 1]
            entity = next((row[k] for k in ("district", "district_name", "xzq_name", "area", "area_name",
                                            "street", "street_name", "jd_name", "grid_id", "grid") if row.get(k)), None)
            if not entity:
                entity = next((value for value in row.values()
                               if isinstance(value, str) and value in DISTRICTS), None)
            if entity:
                metric = prev.get("metric")
                metric_text = METRICS[metric].title if metric in METRICS else ""
                inherited_dt = prev.get("dt") or (prev.get("followup_dt") if prev.get("followup_explicit_dt") else "")
                dt = "" if DATE.search(q) else inherited_dt
                return " ".join(x for x in (q, dt, str(entity), metric_text) if x)
    extra = []
    short_day = re.search(r"(?<!\d)(\d{1,2})[号日](?!均|充电量)", q)
    if short_day and prev.get("dt") and not DATE.search(q):
        month = int(prev["dt"][5:7])
        q = q[:short_day.start()] + f"{month}月{int(short_day[1])}日" + q[short_day.end():]
    inherited_dt = prev.get("dt") or (prev.get("followup_dt") if prev.get("followup_explicit_dt") else "")
    has_explicit_dt = prev.get("explicit_dt") or prev.get("followup_explicit_dt")
    if not DATE.search(q) and not re.search(WEEK+"|"+DAILY_WORDS, q) and not re.search(r"今天|昨天|明天|上周|最近", q) and has_explicit_dt and inherited_dt:
        extra.append(inherited_dt)
    if not (STREET.search(q) or DISTRICT.search(q) or re.search(CITY+r"|\d+_\d+|哪个区|排名",q)):
        if prev.get("grid"):
            extra.append(prev["grid"])
        elif prev.get("street") and not re.search("该区|这个区",q):
            extra.append(prev["street"])
        elif len(prev.get("areas",[])) == 1:
            extra.append(prev["areas"][0])
        elif prev.get("confirmed_city"):
            extra.append("全市")
    if not terms(STREET.sub("",q)) and prev.get("metric") in METRICS and not re.search("排名|最好|指标|告警|预测|实时",q):
        extra.append(METRICS[prev["metric"]].title)
    if re.search("同一时段|同一时间|刚才的时段",q) and prev.get("slot") and not SLOT.search(q):
        extra.append(f"第{prev['slot']}时段")
    return "，".join([q, *extra])


def require_scope(text, source="", prefix=""):
    q = normalize(text)
    known = {}
    def ask(field, question, detail, options=(), hint=""):
        raise Missing(field, prefix + question, detail, options, hint, known)

    live = source == "realtime" or bool(re.search(LIVE,q))
    pred = source == "forecast" or bool(re.search(PRED,q,re.I))
    version_only = source == "forecast" and bool(re.search(r"模型版本|预测版本|版本号", q)) and not bool(
        re.search(r"评估|误差|负荷|电量|指标|曲线|预测值", q))
    latest = live and bool(re.search("最新|当前|现在|目前|最后|此刻",q))
    grid = re.search(r"\d+_\d+", q)
    street = STREET.search(q)
    districts = list(dict.fromkeys(DISTRICT.findall(STREET.sub("",q))))
    by_district = bool(re.search(r"哪个(?:行政)?区|最[多高]的?(?:行政)?区|(?:\d+(?:个|名)?的?|各|所有|按)(?:行政)?区|区排名|区排行|区榜",q))
    # A district ranking is inherently over the city's districts. A street
    # ranking has no such intrinsic population and must state city or district.
    # Unqualified whole-city totals and latest-alert feeds have registered
    # citywide semantics as well.
    unqualified_total = bool(re.search(r"总数|总量|一共有|共有多少|总共", q)) and not (street or DISTRICT.search(q))
    global_latest_alerts = source == "realtime" and bool(re.search(r"最新|当前|现在|目前|此刻", q)) and bool(
        re.search(r"告警|预警", q)) and not (street or DISTRICT.search(q) or re.search(r"\d+_\d+", q))
    city = re.search(CITY, q) or by_district or unqualified_total or global_latest_alerts
    if street:
        known["street"] = street[0]
    if grid:
        known["grid"] = grid[0]
    if districts:
        known["district"] = "、".join(districts)
    elif city:
        known["district"] = "上海市"
    daily = bool(re.search(DAILY_WORDS, q))
    pile = bool(STATIC_ARCHIVE_METRICS.intersection(terms(STREET.sub("", q))))
    metric_set = set(terms(STREET.sub("", q)))
    static_pile = (pile and not daily and not live and
                   bool(metric_set) and metric_set <= STATIC_ARCHIVE_METRICS)
    if pile and re.search("新增|新建|增量|新装|新投运|净增|增加|增长|新接入|退役|拆除|减少|新安装|新投产|新上线|新投入|增减",q):
        raise QueryError("课程桩档案只有建设年份，没有逐日投运、退役记录，无法计算每天新增或减少的桩数。可查询各天登记桩数或正常桩数。","unsupported")
    if pile and not live and re.search("在线|在用|正在充电|使用中",q):
        raise QueryError("登记桩数和正常桩数都不能代表实时在线或正在充电的桩数。","unsupported")
    if pile and not live and re.search("故障桩|故障的?(?:充电)?桩|检修的?(?:充电)?桩|离线的?(?:充电)?桩|快充桩|慢充桩",q):
        raise QueryError("当前汇总表只提供登记桩数和正常桩数，无法按指定类型或状态单独统计。","unsupported")
    def ask_range(reason):
        ask("date_range","要比较哪几天的日数据？",reason + f" 课程日期为 {FIRST} 至 {LAST}，包含起止两天。",
            ["课程7天"],"例如 9月1日到9月5日")
    if re.search(RELATIVE,q):
        if daily or re.search("最近.*天", q):
            ask_range("请用课程日期指定起止范围。")
        ask("date","要查课程数据中的哪一天？","相对日期不能自动替换为演示日。请明确选择课程日期。",DAYS)
    try:
        q, date_range = split_range(q)
    except QueryError as exc:
        ask_range(str(exc))
    dates = list(dict.fromkeys(m[0] for m in DATE.finditer(q)))
    rest = DATE.sub(" ",q)
    if date_range:
        known["date_range"] = date_range
    elif daily:
        ask_range("需要至少两天的连续日期范围。" if dates else "请提供起止日期，或选择课程全部七天。")
    if len(dates)>1 and not re.search("对比|比较|分别|与|和|相差|差值",q):
        ask("date","问题中有多个日期，要查询哪一天？","请选择一个日期，或另行说明需要比较的时间。",DAYS)
    if len(dates)==1:
        known["dt"] = parse_date(dates[0],None)[0]
    elif not dates and not date_range and not (latest and not pred) and not static_pile and not version_only:
        if live and not pred:
            ask("window","要查哪个实时回放窗口？","最新完整窗口按实际落库时间确定。也可以明确填写日期及 15 分钟时段。",["最新完整窗口"],"例如 9月7日第73时段")
        if pred:
            ask("date","要查哪一天的预测？",f"正式预测归档覆盖 {LAST}，选择后才会查询。",[LAST],"请填写目标日期")
        title = "要查哪一天"
        if "网格" in q and "最高" in q and "负荷" in q:
            title += "的最高负荷网格"
        elif "街道" in q and "电量" in q:
            title += "的街道充电量排名"
        else:
            title += "的数据"
        clock = SLOT.search(rest)
        kept = f"已保留 {clock[0]}。" if clock else ""
        detail = kept + f"历史数据覆盖 {FIRST} 至 {LAST}。"
        if not (street or grid or city or districts):
            detail += "还需指定全市或具体地区，可以一起填写。"
        if static_pile:
            title = "要用哪一天的汇总表查询桩数"
            detail += "各日共用一份桩档案，日期仅用于选择汇总表。可选单日，或填写日期范围并说明要逐日查询。"
        elif "load_ratio" in metric_set:
            title = "要查哪一天的平均负载率"
            detail += "已识别到充电桩数量属于共用设备档案，无需日期。所选日期仅用于杨浦区负载率查询。"
        elif "energy_kwh" in metric_set:
            title = "要查哪一天的日充电量"
        elif pile:
            title = "要查哪一天的日数据"
        ask("date",title+"？",detail,DAYS,"例如 9月6日 全市")
    if source=="hbase" and not (street or grid):
        ask("location","要查哪个街镇或网格？","HBase 需要街镇全名或网格编号。",(), "例如 桃浦镇 或 100_119")
    if not (grid or street or city or districts or version_only):
        if "网格" in q and not re.search("最高|最低|排名|几个|多少|数量|有桩|前\\d|网格数|评估指标|网格指标|WAPE|MAE|RMSE|预测精度",q,re.I):
            ask("grid","要查询哪个网格？","请填写完整网格编号，格式为数字_数字。",(),"例如 100_119")
        detail = "已选 "+known["dt"]+"。" if known.get("dt") else ""
        if date_range:
            ask("location","要比较哪个地区的每日数据？","已选 " + " 至 ".join(date_range) + "。请选择全市或一个区，也可以填写街镇全名或网格编号。",
                ["全市",*DISTRICTS],"例如 杨浦区")
        if live:
            ask("location","要统计哪个地区的实时数据？",detail+"实时汇总当前支持上海全市。",["全市"])
        if pred:
            ask("location","要查全市还是指定网格的预测？",detail+"可选全市，或输入网格编号。",["全市"],"例如 100_119")
        ask("location","要在什么范围内查询？",detail+"可选上海全市或指定行政区。",["全市",*DISTRICTS],"例如 杨浦区")
    metrics = terms(STREET.sub("",rest).replace("容量加权","").replace("按总容量",""))
    if date_range:
        if live or pred or source not in ("","history"):
            raise QueryError("逐日比较仅支持 MySQL 历史数据，未切换数据来源。")
        rank_query = bool(re.search(RANK + r"|\d+(?:个|名)?(?:行政区|区|街道)", rest, re.I))
        if not metrics:
            if rank_query:
                ask("metric","每天要按哪个指标排名？","已保留日期范围和地区。",["充电桩数量","正常桩数","日充电量"])
            ask("metric","要逐日比较哪项指标？","已保留日期范围和地区。也可输入充电桩数量或正常桩数。",["日充电量"])
        if not (len(metrics)==1 and metrics[0] in DAILY_METRICS or set(metrics)=={"energy_kwh","charge_load"}):
            raise QueryError("逐日查询支持充电桩数量、正常桩数或日充电量，请指定其中一项。","unsupported")
        if rank_query and not re.search(PER_DAY,rest) and not re.search("哪天|哪一天",rest):
            ask("rank_period","要分别列出每天的排名吗？","已保留起止日期。逐日排名会每天重新排序。",["按天排名"])
        if re.search(r"哪(?:一|1)?[天日]",q) and not re.search("最高|最低|最大|最小|最多|最少",q):
            ask("direction",f"要找{METRICS[metrics[0]].title}最高还是最低的一天？","已保留日期范围、地区和指标。",["最高","最低"])
    score = pred and re.search(SCORE + (r"|误差" if selected.get() else ""),q,re.I)
    alert = live and re.search("告警", q)
    if not version_only and not metrics and not score and not alert and not (source=="hbase" and "快照" in q):
        choices = ["日充电量","充电负荷","充电桩数量","负载率","网格数","额定容量"]
        if pred:
            choices = ["预测负荷","预测评估指标"]
        elif live:
            choices = ["充电负荷","告警数量"]
        ask("metric","用哪个指标排名？" if re.search(RANK,q,re.I) else "要查询哪项指标？",
            "日期和地区已经保留。请选择要统计的业务指标。",choices,"输入指标名称")
    if re.search(r"最好|最差|好坏|最优",q) and not re.search("最高|最低|最多|最少|前\\d|从高到低|从低到高",q):
        ask("direction","怎样判断排名更靠前？","请明确排序方向。",["从高到低","从低到高"])
    if "从低到高" in q:
        raise QueryError("当前不支持升序排名，未执行查询。","unavailable")
    if hierarchy(q):
        _, sub = hierarchy(q)
        if not street_population(sub):
            ask("street_scope","街镇排名要比较哪些街镇？","区排名会按上海全市统计。请选择街镇榜是否只比较排名第一的区内街镇。",
                ["排名第一的区内", "全市街镇"])
        if not re.search(TOP+r"|最[高多]",sub,re.I):
            ask("top","要列出区内前几名街镇？","请指定街镇榜数量，范围为 1 至 20。",["前3名","前5名","前10名"])
    if re.search(RANK,q,re.I) and not hierarchy(q) and not re.search(TOP,q,re.I) and not re.search(r"最[多高低少]",q):
        ask("top","要列出前几名？","请给出 1 至 20 之间的正整数。",["前3名","前5名","前10名","前20名"],"例如 前8名")
    grid_rank = live and bool(re.search(r"负载率|负荷率|容量利用率|容量负载率", q)) and bool(re.search(r"格|网格", q))
    if re.search(r"前\d+|top\d+|排名|排行",q,re.I) and not grid_rank and not re.search(r"区|街道|网格|告警",DISTRICT.sub("",q)):
        ask("dimension","按什么对象排名？","请选择统计层级。",["按区","按街道"])
    if live and not latest and not SLOT.search(rest):
        ask("window","要查看哪一个回放窗口？","可以选择最新完整窗口，或输入时段编号。",["最新完整窗口"],"例如 第73时段")
    if alert and not latest and not re.search("数量|几条|多少|总数|前\\d|条数",q):
        ask("alert_kind","要查告警总数还是明细？","明细请指明条数。",["告警数量","前5条告警","前10条告警"])
    if pred and not selected.get() and not version_only and not re.search("v5|正式模型|正式版|full82|course82",q,re.I):
        ask("model","要使用哪个预测模型？","当前问数支持正式版 v5。",["正式模型v5"])
    if not live and not score and "avg_load_kw" in metrics and not re.search("日均|日平均|全天", q):
        ask("slot","平均功率要按哪个时间范围计算？","请选择全天日均或指定一个 15 分钟窗口。",["全天"],"例如 17:45")
    if not live and not score and set(metrics).intersection({"charge_load","load_ratio"}) and not SLOT.search(rest) and not re.search(PERIOD,q):
        exact = bool(re.search("最高的?网格|网格.*最高|未来|四步|排名|前\\d",q))
        opts = [] if exact else (["全天"] if "load_ratio" in metrics else ["全天96点负荷曲线","日均功率","全天峰值"])
        ask("slot","要查哪个 15 分钟时段？" if exact else "要查哪个时段，还是看全天统计？",
            "请填写具体起点或时段编号。"+("此查询需要一个时段。" if exact else "也可以选择全天口径。"),
            opts,"例如 17:45 或第72时段")
    if "负载率" in q and re.search("平均|日均",q) and not re.search("容量加权|等权|按总容量",q) and not grid:
        ask("aggregation","负载率要按哪种方式计算？","容量加权用总功率除以总容量。网格等权则先算每个有桩网格的比率。",["容量加权","网格等权"])
    if "网格等权" in q:
        raise QueryError("当前尚未提供网格等权计算，未用容量加权值代替。","unavailable")
    return known
