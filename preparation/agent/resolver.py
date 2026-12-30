"""Deterministic parsing for the CPW gateway. No credentials or model access."""
import re
import unicodedata
from datetime import date
from decimal import Decimal

if __package__:
    from .domain import DISTRICTS, STREETS, FIRST, LAST, METRICS, DAILY_METRICS
else:
    from domain import DISTRICTS, STREETS, FIRST, LAST, METRICS, DAILY_METRICS


class QueryError(Exception):
    def __init__(self, message, status="unavailable"):
        self.status = status
        super().__init__(message)


def need(message):
    raise QueryError(message, "clarify")


DIGITS = "零一二三四五六七八九"
NUMBER = r"[零〇一二两三四五六七八九十]+"
DATE = re.compile(r"(?:(\d{4})[-年/])?(\d{1,2})[-月/](\d{1,2})[日号]?")
STREET = re.compile("|".join(sorted(STREETS, key=len, reverse=True)))
ALIASES = {a: d for d in DISTRICTS for a in (d, d[:-1])}
ALIASES.update({"浦东": "浦东新区", "浦东区": "浦东新区"})
DISTRICT = re.compile("|".join(sorted(ALIASES, key=len, reverse=True)))
OPS = {"不超过": "<=", "不大于": "<=", "至多": "<=", "不高于": "<=", "以下": "<=",
       "不低于": ">=", "不少于": ">=", "不小于": ">=", "至少": ">=", "以上": ">=",
       "超过": ">", "高于": ">", "大于": ">", "低于": "<", "小于": "<", "等于": "=",
       "≥": ">=", "≤": "<=", ">=": ">=", "<=": "<=", ">": ">", "<": "<", "=": "="}
OP = "|".join(sorted(OPS, key=len, reverse=True))


def numeral(value):
    v = value.replace("两", "二").replace("〇", "零")
    if "十" in v:
        if not re.fullmatch("[一二三四五六七八九]?十[一二三四五六七八九]?", v):
            need("请用阿拉伯数字注明数量或时间。")
        a, b = v.split("十")
        return str((DIGITS.index(a) if a else 1) * 10 + (DIGITS.index(b) if b else 0))
    return "".join(str(DIGITS.index(ch)) for ch in v)


def normalize(text):
    q = unicodedata.normalize("NFKC", text)
    # Keep a grid ID and the following numeric date/time as separate tokens.
    q = re.sub(r"(\d+_\d+)\s+(?=\d)", r"\1，", q)
    # A numeric ISO date and a following clock must not collapse into one number.
    q = re.sub(r"(\d{1,2}[-/]\d{1,2})\s+(?=\d)", r"\1日", q)
    q = re.sub(r"\s+", "", q)
    q = re.sub(r"百分之(" + NUMBER + ")点(" + NUMBER + ")",
               lambda m: numeral(m[1]) + "." + numeral(m[2]) + "%", q)
    q = re.sub(NUMBER + r"(?=年|月|[日号](?!均|充电量)|点|时(?!段)|个|名|位|%)",
               lambda m: numeral(m[0]), q)
    q = re.sub(r"(百分之|前|第|时段|top|slot)(" + NUMBER + ")",
               lambda m: m[1] + numeral(m[2]), q, flags=re.I)
    # A daily series has 96 samples. Keep explicit 第96时段 and slot96 intact.
    q = re.sub(r"(?<![\d第])96(?:个)?(?:采样)?点(?!\d|钟)", "全天", q)
    q = re.sub(r"街镇|街道和镇|街道及镇", "街道", q)
    q = re.sub(r"(?<!\d)(\d{1,2})点(?:整)?(?=开始|起)", r"\1:00", q)
    return re.sub(r"百分之(\d+(?:\.\d+)?)", r"\1%", q)


def parse_slot(text):
    q = normalize(text)
    indices = re.findall(r"(?:slot[=:]?|第(?=\d+(?:个)?(?:时段|段))|时段[=:]?)(\d+)", q, re.I)
    clocks = re.findall(r"(\d+)(:|点|时(?!段))(\d+|半|一刻|三刻)?", q)
    if len(indices) + len(clocks) > 1:
        need("请一次指定一个时段，或查询全天曲线。")
    if clocks:
        hour, sep, minutes = clocks[0]
        h = int(hour)
        m = int({"半": "30", "一刻": "15", "三刻": "45"}.get(minutes, minutes or "0"))
        if (sep == ":" and not minutes) or h > 23 or m not in (0, 15, 30, 45):
            need(f"时间“{hour}{sep}{minutes}”无法匹配到单个时段。请指定 00:00 至 23:45 之间的 15 分钟起点。")
        if re.search("下午|晚上|傍晚", q) and h < 12:
            h += 12
        # Task §3.4: bare Chinese hours are window ends. HH:MM is P1's start label.
        return (h * 60 + m) // 15 + (0 if sep != ":" and not m and h else 1)
    if indices:
        slot = int(indices[0])
        if slot > 96:
            need("时段应为 0（全天）或 1 到 96。")
        return slot
    if re.search(r"slot|第\d+个?时段|时段-\d+|几点钟前", q, re.I):
        need("请指定有效的时段编号。")
    if re.search("全天|快照|日内", q):
        return 0


def window(slot):
    def hm(minutes):
        return f"{minutes // 60:02d}:{minutes % 60:02d}"
    return f"第{slot}时段（{hm((slot - 1) * 15)}–{hm(slot * 15)}）"


def parse_date(q, fallback):
    # The numeric suffix in e.g. 92_131日充电量 is an ID, not a partial date.
    q = re.sub(r"\d+_\d+", " ", q)
    matches = DATE.findall(q)
    if len(matches) > 1 or re.search(r"\d{8}|\d+[至到~]\d+日", q):
        need("请使用单日日期，例如 2026-09-07。")
    if matches:
        y, m, d = matches[0]
        day = f"{y or FIRST[:4]}-{int(m):02d}-{int(d):02d}"
    else:
        day = str(fallback) if fallback else None
        if re.search(r"\d+[年月日号]", q):
            need("请使用完整日期，例如 2026-09-07。")
    if not day:
        return None, False
    try:
        day = date.fromisoformat(day).isoformat()
    except ValueError:
        need("日期格式无效，请使用 YYYY-MM-DD。")
    if not FIRST <= day <= LAST:
        raise QueryError(f"没有找到相关数据，历史数据只覆盖 {FIRST} 至 {LAST}。", "empty")
    return day, bool(matches)


PER_DAY = r"各天|各日|每天|逐日|每日|每一天|每1天|按天|按日(?!均|充电量)|逐天|分天|分日"
DAILY_WORDS = r"哪(?:一|1)?天|哪(?:一|1)?日|" + PER_DAY
WEEK = r"(?<!\d)(?:课程|全部|这)?(?:7天|七天|一周)"
RANGE = re.compile(r"(?<!\d)" + DATE.pattern + r"(?:到|至|~|—|–|-)(?:" +
                   DATE.pattern + r"|(\d{1,2})[日号])(?!\d)")
RELATIVE = r"今天|昨天|前天|明天|今日|上周|最近(?:几|\d+|七)天|本月|上月"


def split_range(q):
    """Consume one inclusive interval. Keep independent dates for the comparison planner."""
    matches = list(RANGE.finditer(q))
    weeks = list(re.finditer(WEEK, q))
    if not matches and not weeks:
        return q, None
    if len(matches) + len(weeks) > 1:
        need("发现多个日期范围，请只保留一个起止范围。")
    m = (matches or weeks)[0]
    rest = q[:m.start()] + " " + q[m.end():]
    if DATE.search(rest) or re.search(r"(?<![_\d])\d{1,2}[日号](?!均|充电量)",rest):
        need("日期范围外还指定了其他日期，请确认唯一的比较范围。")
    if weeks:
        return rest, [FIRST, LAST]
    y, month, day, y2, month2, day2, short = m.groups()
    start = parse_date(f"{y or FIRST[:4]}年{month}月{day}日", None)[0]
    end = parse_date(f"{y2 or start[:4]}年{month2 or month}月{day2 or short}日", None)[0]
    if start >= end:
        need("逐日比较至少需要两天，起始日期应早于结束日期。")
    return rest, [start, end]


def geography(q, context, last):
    names = list(dict.fromkeys(STREET.findall(q)))
    # Mask full street names first: 宝山路街道 belongs to 静安区.
    rest = STREET.sub(" ", q)
    areas = list(dict.fromkeys(ALIASES[x] for x in DISTRICT.findall(rest)))
    unmatched = DISTRICT.sub(" ", rest)
    unmatched = re.sub(r"(?:前|top)?\d+(?:名|个)?的?(?:行政区|区|街道)|最[高多]的?(?:区|街道)|哪些街道|各个区|各个街道", "", unmatched, flags=re.I)
    # Generic references to a ranked street are not literal place names. Keep
    # the ranking semantics while preventing words such as 榜首街镇 from
    # triggering an unknown-location clarification.
    unmatched = re.sub(r"(?:榜首|第一(?:名)?|第[一二三四五六七八九十\d]+名|最高|前\d+(?:名|个)?)(?:的)?(?:街镇|街道)", "", unmatched, flags=re.I)
    unmatched = re.sub(r"上海市?|全市|各区|所有区|按区|分区|区排名|区排行|区榜|行政区|地区|区域|市区|区县|哪个区|哪些区|个区|该区|这个区|两区|各街道|个街道|街道榜|街道排名|哪个街道", "", unmatched)
    if re.search(r"市|区|镇|乡|街道", unmatched) and not (
            re.search(r"^(?:请(?:问|查询)?|查询|统计|按|的|\s|\d+月\d+日)*街道", unmatched)
            and re.search(r"排名|排行|前\d+|top\d+|街道中|街道的?日?充电量最高", unmatched, re.I)
            and not re.search("市|区|镇|乡", unmatched)):
        need("未能确认区或街道，请使用实际的上海区名、街道或镇全名。")
    if not names and re.search("这条街|该街|这个镇", q):
        need("请使用街道或镇的完整名称。")
    if len(names) > 1:
        need("目前一次只能查询一个具体街道。")
    street = STREETS[names[0]] if names else None
    if street:
        if areas and areas != [street.district]:
            need(f"{street.name}属于{street.district}，请核对行政区。")
        areas = [street.district]
    elif not areas and re.search("该区|这个区|这里", q):
        area = context.get("district")
        areas = [area] if area in DISTRICTS else last.get("areas", [])
        if not areas:
            need("请指定上海市行政区名称。")
    elif not areas and not re.search("全市|上海|各区|哪个区|个区|网格|街道|行政区|分区", q):
        areas = last.get("areas", [])
        street = STREETS.get(last.get("street"))
    grids = re.findall(r"\d+_\d+", q)
    if "该网格" in q or "这个网格" in q:
        grids = [str(last.get("grid") or context.get("grid") or "")]
    if (grids and not re.fullmatch(r"\d+_\d+", grids[0])) or (not grids and re.search(r"网格(?:编号)?\d", q)):
        need("请使用完整网格编号，例如 100_119。")
    if len(grids) > 1 or (grids and areas):
        need("请单独指定一个网格编号。")
    return areas, street, grids[0] if grids else None, rest


def parse_threshold(q):
    # Remove syntactic equals in slot=72 before parsing comparisons.
    q = re.sub(r"(?:slot|时段)=", "", q, flags=re.I)
    matches = re.findall(rf"({OP})(\d+(?:\.\d+)?)%|(\d+(?:\.\d+)?)%(以上|以下)", q)
    if len(matches) == 1:
        before, n1, n2, after = matches[0]
        bound = Decimal(n1 or n2)
        if len(str(bound)) > 16 or q.count("%") != 1 or len(re.findall(OP, q)) != 1:
            need("请只指定一个有效的百分比阈值。")
        return {"op": OPS[before or after], "ratio": float(bound / 100)}
    if re.search(rf"{OP}|%|百分之", q):
        need("请提供一个负载率百分比及比较条件，例如超过1%。")


def resolve(text, context, previous, *, source=None):
    q = normalize(text)
    if re.search(r"hive|hbase|kafka|flink|spark", q, re.I):
        raise QueryError("当前问数未直连该组件。可查询 MySQL 历史统计、回放窗口或 v5 预测归档。")
    if re.search(r"今日|今天|昨天|明天|上周|本月|上月|前天|同比|环比|增长|下降|增幅|上升|占比|台区|光伏|车流|排队|正常.*容量|异常桩|故障桩|无桩|v4|full82|course82|最近\d+天", q, re.I):
        need("暂不支持该口径，请选择课程范围内的日期和指标。")
    follow = bool(re.search("呢|换成|改成|再看|同样|该区|这个区|这里|该网格|这个网格", q))
    last = previous if follow else {}
    q, date_range = split_range(q)
    day, explicit = (None, False) if date_range else parse_date(q, last.get("dt"))
    areas, street, grid, rest = geography(q, context, last)
    slot = parse_slot(DATE.sub(" ", rest))
    if slot and re.search("全天|快照|日内", rest):
        need("请明确查询全天还是单个时段。")
    if slot is None:
        slot = last.get("slot")
    top = re.search(r"(?:前|top)(\d+)|(\d+)(?:个|名)?(?:行政区|区|街道)", rest, re.I)
    alert_list = bool(re.search("告警|预警",rest))
    rank_street = bool(re.search(r"街道|街镇", rest)) and not street
    ranking = not alert_list and bool(top or rank_street or re.search("排名|排行|各区|各行政区|所有区|各个区|分区|哪个区|哪些区|哪个行政区|最[多高]的?(?:行政)?区", rest))
    if len(areas) == 2 and not top and not rank_street:
        ranking = False
    stats = bool(re.search("负荷|功率", rest) and re.search("峰谷|最大值|最小值|峰值|谷值|最高值|最低值|均值", rest)
                 and not re.search("负载率|负荷率|峰谷差|预测|实时|告警|预警", rest))
    if re.search(r"96\s*(?:个)?(?:采样)?点|九十六点|曲线", text) and re.search(METRICS["charge_load"].pattern, rest):
        stats = False
    if stats and (ranking or len(areas) > 1 or slot or re.search("哪个|几点|何时|时刻|在哪|哪一段|哪个时段", rest)):
        need("日内统计请指定单个范围和统计量，查询峰值时间可改问全天负荷曲线。")
    if not stats and re.search(r"最少|最低|倒数", rest) and not (date_range or re.search(DAILY_WORDS, q)):
        need("目前排名按从高到低返回，请指定前几名。")
    limit = int(top[1] or top[2]) if top else (1 if re.search(r"最[多高]|第一|第1(?:名|位)?|榜首|首位|冠军",rest) else 0)
    if not top and ranking and not rank_street and re.search("各区|各行政区|所有区|各个区", rest):
        limit = len(DISTRICTS)
    if limit < 1 and (ranking or top):
        need("排名数量至少为 1。")
    if ranking and not rank_street and not re.search("区", rest):
        need("请说明按区还是按街道排名。")
    if ranking and (street or grid or len(areas) > 1 or (areas and not rank_street)):
        need("请明确要查询全市的区排名，或全市、某区的街道排名。")
    forecast = re.search("预测|未来|四步|v5|WAPE|RMSE|MAE", q, re.I)
    realtime = re.search("实时|最新窗口|当前窗口", q)
    if forecast and realtime:
        need("实时和预测请分别查询，并核对目标窗口。")
    route = source or ("forecast" if forecast else "realtime" if realtime or re.search("告警|预警", q) else last.get("route", "history"))
    found = []
    remaining = rest
    for key, metric in METRICS.items():
        remaining, count = re.subn(metric.pattern, " ", remaining, flags=re.I)
        if count:
            found.append(key)
    threshold = parse_threshold(rest)
    if not stats and re.search(r"无充电桩|没有(?:充电)?桩|车桩比|空闲|快充|慢充|故障率|利用率|峰值负载率|最高负载率|最小|中位数", rest.replace("最小","") if date_range else rest):
        need("暂不支持该统计口径，请明确单一指标。")
    if not threshold and "网格" in rest and not grid and not (
            "grid_count" in found or "grid_with_pile_count" in found or
            ("charge_load" in found and "最高" in rest) or
            (forecast and re.search(r"评估指标|网格指标|WAPE|MAE|RMSE|预测精度", rest, re.I))):
        need("请指定网格编号，或明确要统计的网格数量。")
    if "grid_count" in found and ("grid_with_pile_count" in found or threshold):
        found.remove("grid_count")
    if stats:
        if route != "history" or set(found) - {"charge_load", "avg_load_kw"} or threshold:
            need("当前日内统计仅支持历史充电负荷。")
        found = ["charge_load"]
    if len(found) > 1 or (route in {"forecast", "realtime"} and ranking):
        need("请一次查询一个指标，排名目前只支持历史统计。")
    metric = found[0] if found else last.get("metric")
    if threshold and re.search("哪些|列出|列表|明细", rest):
        need("当前支持统计符合阈值的网格数量，请改问有几个网格。")
    if threshold and (metric != "load_ratio" or route != "history" or ranking or grid or len(areas) > 1):
        need("目前仅支持按历史负载率阈值统计一个范围内的网格数量。")
    forecast_version = bool(re.search(r"模型版本|预测版本|版本号", q)) and not bool(
        re.search(r"评估|误差|负荷|电量|指标|曲线|预测值", q))
    if forecast and not forecast_version and not metric and not re.search(r"四步|误差|评估|精度|准确|指标|WAPE|MAE|RMSE", q, re.I):
        need("请明确预测指标，目前支持 v5 充电负荷或误差评估。")
    week = bool(date_range or re.search(DAILY_WORDS, q))
    if week and (len(areas) > 1 or slot or metric not in DAILY_METRICS or route != "history"):
        raise QueryError("逐日查询支持日充电量、充电桩总数或正常桩数，请按天查询单一指标。")
    if week and ranking and (rank_street or areas or grid or street or not date_range):
        raise QueryError("逐日排名目前支持上海各行政区。查询街镇排名请指定单日。","unsupported")
    if week and ranking and re.search("最低|最少|倒数|从低到高", q):
        raise QueryError("逐日区榜目前仅支持从高到低排名。","unsupported")
    if re.search(r"对比|相比|相差|比较", rest) and not date_range and len(areas) < 2 and route == "history":
        need("请指定两个需要比较的行政区。")
    if len(areas) > 1 and not date_range and (len(areas) != 2 or not re.search("对比|比较|相比|和|与|差|、|哪个", rest)):
        need("请指定两个需要比较的行政区。")
    quality_breakdown = bool(re.search(r"缺报|实报零|实报非零|负荷质量分类|零值与缺测", q))
    intent = ("quality" if quality_breakdown else "filter" if threshold else "rank" if ranking else "compare" if len(areas) == 2
              else "time" if week or slot or metric == "charge_load" else "aggregate")
    if re.search("定位|跳转", q):
        if not metric and route == "history" and (areas or grid or slot is not None):
            metric = "charge_load" if slot else "energy_kwh"
        intent = "jump"
    return dict(dt=day, statistics=stats, explicit_dt=explicit, areas=areas, metric=metric, slot=slot,
                street=street.name if street else None, street_id=street.code if street else None,
                rank_street=rank_street, top=min(limit, 20), capped=limit > 20,
                ranking=ranking, grid=grid, route=route, threshold=threshold, week=week,
                date_range=date_range, intent=intent)
