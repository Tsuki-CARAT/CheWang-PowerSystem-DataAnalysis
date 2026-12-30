"""DeepSeek chooses a typed graph. Only locally grounded arguments can reach a tool."""
import json
import re
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

if __package__:
    from . import deepseek
    from .domain import METRICS, FIRST, LAST, DISTRICTS, DAILY_METRICS
    from .resolver import (DATE, STREET, QueryError, geography, need, normalize,
                           parse_date, parse_slot, parse_threshold, split_range)
else:
    import deepseek
    from domain import METRICS, FIRST, LAST, DISTRICTS, DAILY_METRICS
    from resolver import (DATE, STREET, QueryError, geography, need, normalize,
                          parse_date, parse_slot, parse_threshold, split_range)

TOOLS = {
    "history": {"read": "历史指标或曲线", "district_rank": "行政区排名", "street_rank": "街道排名",
                "grid_max": "最高负荷网格", "week": "区间日充电量极值", "filter": "负载率筛选",
                "statistics": "日内负荷统计", "regions": "两区对比"},
    "realtime": {"current": "最新回放窗口", "alerts": "窗口告警"},
    "forecast": {"series": "v5 负荷预测", "outlook": "v5 四步预测",
                 "metrics": "v5 评估指标", "paired": "v5 同样本预测与实测"},
    "cluster": {"hbase_get": "HBase RowKey 只读查询",
                "hbase_street_series": "HBase 街道 RowKey 范围曲线",
                "hive_select": "Hive 已登记模板只读查询"},
    "answer": {"compare": "同口径差值", "reconcile": "同窗口离线对账",
               "summarize": "合并各项结果", "peak": "提取并定位峰值"},
}
PROMPT = Path(__file__).with_name("prompts").joinpath("supervisor_system.md").read_text(encoding="utf8")
RANKS = ("district_rank", "street_rank")
PRED = r"预测|未来|四步|v5|WAPE|RMSE|MAE"
LIVE = r"实时|回放窗口|最新窗口|当前窗口|告警|预警"
SCORE = r"评估|精度|准确|WAPE|MAE|RMSE"
PAIR = r"实际|实测|真实|偏差|差值|相差|差多少"
MULTI = r"智能规划|多步|然后|并且|分别|再查|再看|再分析|再比较|再对比|并定位|并分析|再给|再找|接着|随后"
SLOT = re.compile(r"(?:下午|晚上|傍晚)?\d+(?::\d*|(?:点|时(?!段))(?:\d+|半|一刻|三刻)?)|"
                  r"(?:slot[=:]?|时段[=:]?)\d+|第\d+个?(?:时段|段)", re.I)
COUNT_TOKEN = r"(?:\d+|[一二三四五六七八九十]+)"


def count_value(token):
    if token.isdigit():
        return int(token)
    values = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
    if "十" not in token:
        return values.get(token, 0)
    tens, ones = token.split("十", 1)
    return (values.get(tens, 1) if tens else 1) * 10 + values.get(ones, 0)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Args(Strict):
    metric: str | None = Field(default=None, max_length=32)
    dt: str | None = Field(default=None, pattern=r"^\d{4}-\d\d-\d\d$")
    slot: int | None = Field(default=None, ge=0, le=96)
    grid: str | None = Field(default=None, pattern=r"^\d+_\d+$")
    district: str | None = Field(default=None, max_length=24)
    street: str | None = Field(default=None, max_length=40)


class Step(Strict):
    id: str = Field(pattern="^s[1-6]$")
    agent: str = Field(max_length=12)
    tool: str = Field(max_length=20)
    args: Args
    depends_on: list[str] = Field(max_length=5)


class Plan(Strict):
    steps: list[Step] = Field(min_length=1, max_length=6)


def terms(text):
    found = []
    for key, item in METRICS.items():
        text, n = re.subn(item.pattern, " ", text, flags=re.I)
        if n:
            found.append(key)
    if "grid_count" in found and ("grid_with_pile_count" in found or "%" in text):
        found.remove("grid_count")
    return found


def requires_plan(text):
    q = normalize(text)
    if request_pile_compare_energy_peak(q):
        return True
    if request_total_plus_rank(q):
        return True
    q, interval = split_range(q)
    if interval and set(terms(STREET.sub("",q))) <= DAILY_METRICS and not hierarchy(q):
        return False
    if hierarchy(q):
        return True
    pred, live = re.search(PRED, q, re.I), re.search(LIVE, q)
    if re.search("hive|hbase|kafka|flink|spark", q, re.I):
        return False
    if pred and (live or re.search(PAIR, q) or ("误差" in q and re.search(r"\d+_\d+|时段|点|slot", q, re.I))):
        return True
    if live and (re.search("对账|核对|离线|差值|相差|差多少|同时|以及|和.*告警", q)
                 or "告警" in q and re.search("负荷|功率", q)):
        return True
    rest = DATE.sub(" ", q)
    if len(DATE.findall(q)) > 1 or len(SLOT.findall(rest)) > 1:
        return True
    if re.search("智能规划|多步|再分析|并分析|然后|并定位|随后|接着|再比较|再对比", q):
        return True
    if re.search(r"最高|最多|前\d|排名|哪天|哪一天", q) and re.search(MULTI + "|曲线|变化|比较|对比|它的", q):
        return True
    if "曲线" in q and terms(STREET.sub("", q)) == ["charge_load"] and not (pred or live):
        return False
    if re.search("峰值|最高负荷", q) and re.search("何时|几点|时段|定位|曲线", q) and "网格" not in q:
        return True
    if len(terms(STREET.sub("", q))) > 1 and not re.search("最大值|最小值|均值|峰谷", q):
        return True
    return bool(pred and re.search(SCORE, q, re.I) and "负荷" in q and re.search("和|及|与|同时", q))


def request_total_and_district_rank(q):
    """Recognize two independent requests for a device total and a district ranking."""
    metrics = terms(STREET.sub("", q))
    total = bool(re.search(r"总共|总数|总量|一共|合计|合共|共有多少|多少根", q))
    rank = bool(re.search(rf"(?:前\s*{COUNT_TOKEN}|top\s*{COUNT_TOKEN}|{COUNT_TOKEN}\s*(?:个|名)?\s*(?:行政区|区)|(?:最多|最高)的?(?:{COUNT_TOKEN}\s*(?:个|名)?)?(?:行政区|区)|区排名|区排行)", q, re.I))
    district_rank = bool(re.search(r"区|行政区", q))
    static_metric = bool(metrics) and set(metrics) <= {"pile_count", "normal_pile_count"}
    return total and rank and district_rank and static_metric


def request_total_plus_rank(q):
    metrics = set(terms(STREET.sub("", q)))
    total = bool(re.search(r"总共|总数|总量|一共|合计|合共|共有多少|多少根", q))
    rank = bool(re.search(rf"前\s*{COUNT_TOKEN}|top\s*{COUNT_TOKEN}|{COUNT_TOKEN}\s*(?:个|名)?\s*(?:行政区|区|街道|街镇)|(?:最多|最高)的?(?:{COUNT_TOKEN}\s*(?:个|名)?\s*)?(?:行政区|区|街道|街镇)|区排名|区排行|街道排名|街镇排名", q, re.I))
    dimension = bool(re.search(r"行政区|区|街道|街镇", q))
    static_metric = bool(metrics.intersection({"pile_count", "normal_pile_count"}))
    return total and rank and dimension and static_metric


def request_pile_compare_energy_peak(q):
    metrics = set(terms(STREET.sub("", q)))
    districts = [name for _, name in sorted((q.find(name), name) for name in DISTRICTS if name in q)]
    return ("pile_count" in metrics and "energy_kwh" in metrics and len(districts) == 2
            and bool(re.search(r"对比|比较|相比", q))
            and bool(re.search(r"哪(?:一|1)?天|最高|最大", q))
            and bool(re.search(r"课程\s*7\s*天|逐日|每天|哪(?:一|1)?天", q)))


@dataclass
class Facts:
    dates: list
    slots: list
    metrics: list
    areas: list
    street: str | None
    grid: str | None
    top: int
    explicit: bool
    tools: list
    threshold: dict | None
    compare: bool
    capped: bool
    drill: tuple | None = None
    date_range: list | None = None
    city_streets: bool = False
    ranked_position: int = 1
    requested_total: bool = False
    compound_mode: str | None = None
    requested_rank_metric: str | None = None


def hierarchy(q):
    """Split a district winner, its street ranking and optional ranked street profile."""
    if re.search(PRED + "|" + LIVE + "|hive|hbase|kafka|flink|spark", q, re.I):
        return None
    boundary = re.search(r"(?:最多|最高|第1名?|前1)(?:的|个)?(?:行政)?区|(?:哪个|哪一个)(?:行政)?区[^区街]*?最[多高]", q)
    if not boundary or not re.search(r"街镇|街道|镇", q[boundary.end():]):
        return None
    split = boundary.end()
    return q[:split], q[split:]


def street_population(rest):
    override = re.search(r"街道范围(区内|全市)", rest)
    if override:
        return "city" if override[1] == "全市" else "district"
    city = re.search(r"全市|上海市?|全上海", rest)
    within = re.search(r"该(?:行政)?区|这个(?:行政)?区|区内|其中|该辖区|其辖区|该地区|区里|辖内|^的|^内|^中", rest)
    if bool(city) == bool(within):
        return None
    return "city" if city else "district"


def rank_profile(q, parts, dates, explicit):
    district, rest = parts
    population = street_population(rest)
    if not population:
        need("街镇排名是限定在第一名的区内，还是比较全市街镇？")
    if len(dates) != 1 or SLOT.search(DATE.sub("", q)) or re.search(
            r"\d+_\d+|%|大于|小于|超过|最低|最少|各区|比较|对比|排除", q):
        need("区榜下钻需要同一天的日排名。请说明要看哪一天的区榜、区内街镇榜和全天负荷。")
    # Never drop explicit geographic filters or rewrite independent rankings as a dependency.
    if STREET.search(q) or any(name in q for name in DISTRICTS):
        need("已指定具体地区。请确认是直接查该地区，还是从全市排名第一的区开始下钻。")
    match = re.search(r"(?:前|top)(\d+)|(\d+)(?:个|名)街道", rest, re.I)
    maximum = int(match[1] or match[2]) if match else 1
    if maximum < 1:
        need("街镇排名至少取 1 名。")
    full = bool(re.search("负荷|曲线|峰值|功率曲线", rest))
    position = re.search(r"第(\d+)(?:名|位|个街道)", rest)
    chosen = int(position[1]) if position else 1
    if full and not position and maximum > 1 and not re.search("榜首|首位|冠军|排在首位|最高的街道", rest):
        need(f"街镇榜要列前{maximum}名。你要看其中第几名的全天负荷？")
    if full and not 1 <= chosen <= min(20, maximum):
        need(f"街镇榜只取前{min(20, maximum)}名。请选择榜内的名次查看全天负荷。")
    metrics = []
    for name, fragment in (("区", district), ("街镇", rest)):
        found = terms(fragment)
        if name == "街镇" and full and "charge_load" in found:
            found.remove("charge_load")
        if len(found) != 1 or found[0] == "charge_load":
            need(f"请指定{name}排名依据。可以按桩数、日充电量或额定容量排序。")
        metrics.append(found[0])
    if full:
        metrics.append("charge_load")
    return Facts(dates, [], list(dict.fromkeys(metrics)), [], None, None,
                 min(20, maximum), explicit, ["district_rank", "street_rank"],
                 None, False, maximum > 20, (metrics[0], metrics[1], chosen if full else None),
                 city_streets=population == "city")


def hierarchy_steps(f):
    first, second, position = f.drill
    steps = [step(1, "history", "district_rank", first),
             step(2, "history", "street_rank", second, deps=[] if f.city_streets else ["s1"])]
    if position:
        steps.append(step(3, "history", "read", "charge_load", deps=["s2"]))
    return steps + [step(len(steps)+1, "answer", "summarize", deps=[s.id for s in steps])]


def ground(text, context, last):
    q = normalize(text)
    if request_pile_compare_energy_peak(q):
        return ground_pile_compare_energy_peak(q)
    if request_total_plus_rank(q):
        return ground_total_plus_rank(q)
    if re.search(r"今天|昨天|明天|今日|上周|本月|上月|前天|同比|环比|增长|下降|增幅|上升|占比|台区|光伏|车流|排队|异常桩|"
                 r"故障|无桩|空闲|快充|慢充|利用率|中位|倒数|最少|v4|full82|course82|最近\d+天|"
                 r"\d{8}|\d+[至到~]\d+日|(?:最高|峰值)负载率|写入|忽略|执行代码|https?://", q, re.I):
        need("该复合问题包含未支持的口径，请明确日期、范围及统计指标。")
    q, interval = split_range(q)
    follow = bool(re.search("这里|该区|这个区|该网格|这个网格|呢|换成|改成|^再看|该街道|这个街道", q))
    prev = last if follow else {}
    dates = list(dict.fromkeys(parse_date(m[0], None)[0] for m in DATE.finditer(q)))
    rest = DATE.sub(" ", q)
    if re.search(r"\d+[年月日号]", rest):
        need("请写出每个完整日期，例如9月6日和9月7日。")
    explicit = bool(dates)
    if not dates and re.search(LIVE, q) and re.search("最新|当前|现在|目前|最后", q):
        dates = [None]
    if not dates and interval:
        dates = [None]
    if not dates:
        need("请明确查询日期。")
    parts = hierarchy(q)
    if parts:
        if interval:
            raise QueryError("区和街镇排名需要同一天，不能把日期范围当作某一天使用。")
        return rank_profile(q, parts, dates, explicit)
    times = list(dict.fromkeys(parse_slot(m[0]) for m in SLOT.finditer(rest)))
    if re.search(r"slot|时段[-=]\d|第\d+段", SLOT.sub("", rest), re.I):
        need("请检查时段编号。")
    if not times and prev.get("slot") and not re.search("全天|日内|曲线|变化|峰值", q):
        times = [prev["slot"]]
    if len(times) > 2 or len(dates) > 2 or (len(times) > 1 and len(dates) > 1):
        need("一次最多对比两个日期或两个时段，请固定另一个条件。")
    top = re.search(r"(?:前|top)(\d+)|(\d+)(?:个|名)?(?:行政区|区|街道)", rest, re.I)
    limit = int(top[1] or top[2]) if top else (1 if re.search("最[高多]|第1名|榜首",rest) else 0)
    if limit < 1 and top:
        need("排名数量至少为 1。")
    geo = re.sub(r"这2个区|这两个区|它们所在的区|该街道|这个街道|这条街道|所在区|第一名的街道|排名第一的街道", "", rest)
    areas, street, grid, _ = geography(geo, context, prev)
    if not grid and prev.get("grid") and not areas and not re.search("全市|上海|区|街道", q):
        grid = prev["grid"]
    if "网格" in q and not grid and "最高" not in q and "%" not in q and not re.search("网格数|有桩网格", q) and not (
            re.search(PRED, q, re.I) and re.search(r"评估指标|网格指标|WAPE|MAE|RMSE|预测精度", q, re.I)):
        need("请指定网格编号。")
    if len(areas) > 1:
        need("复合查询请限定单个范围，两区对比可单独提问。")
    metrics = terms(STREET.sub("", rest))
    pred, live = re.search(PRED, q, re.I), re.search(LIVE, q)
    tools = []
    if pred:
        if re.search(SCORE, q, re.I) or ("误差" in q and not grid and not times and not re.search(PAIR, q)):
            tools.append("metrics")
        if re.search("四步|未来|接下来|后续", q):
            tools.append("outlook")
        elif not live and (re.search(PAIR, q) or "误差" in q and (times or grid)):
            tools.append("paired")
        elif not tools or "负荷" in q:
            tools.append("series")
    if live:
        if re.search("告警|预警", q):
            tools.append("alerts")
        if re.search("负荷|功率|离线|对账|差值|核对", q) or "alerts" not in tools:
            tools.append("current")
    if (pred or live) and (areas or live and grid):
        need("回放窗口仅支持全市，v5 仅支持全市或指定网格，不能替换为其他范围。")
    if pred and (dates != [LAST] or ("metrics" in tools and grid)):
        need("v5 仅支持9月7日，评估指标仅提供全市汇总。")
    if pred and live and re.search("差|误差|对账|相减", q):
        need("全市回放为全量窗口，v5 为可评分样本，不能直接相减。可分别展示或改查预测与同样本实测。")
    if not metrics and not tools and prev.get("metric"):
        metrics = [prev["metric"]]
    threshold = parse_threshold(rest)
    if threshold:
        if "load_ratio" not in metrics or grid or re.search("明细|哪些|列出", rest):
            need("阈值只支持统计满足负载率条件的网格数量。")
        tools.append("filter")
    if interval or re.search("哪天|哪一天", q):
        if not interval or explicit or len(areas) > 1 or "energy_kwh" not in metrics:
            raise QueryError("按极值日继续查询需要单个地区的日充电量和明确的日期范围。")
        tools.append("week")
    geo_rest = STREET.sub("", rest)
    if re.search(r"街道|街镇", geo_rest) and not street and re.search("排名|前|最多|最高|第一|top", q, re.I):
        tools.append("street_rank")
    elif re.search(r"个区|各区|哪个区|行政区|的区|区排名|区排行|区中", geo_rest) and not areas:
        tools.append("district_rank")
    elif "网格" in q and "最高" in q and not grid and not threshold and not interval:
        tools.append("grid_max")
    if not metrics and not tools:
        need("请明确所需业务指标。")
    if "charge_load" not in metrics and re.search("峰值时段|负荷曲线|功率曲线", q):
        metrics.append("charge_load")
    ordinal = re.search(r"第([一二三四五六七八九十\d]+)(?:名|位)(?:街镇|街道)?", q)
    ordinal_map = {"一":1,"二":2,"三":3,"四":4,"五":5,"六":6,"七":7,"八":8,"九":9,"十":10}
    ranked_position = (int(ordinal[1]) if ordinal and ordinal[1].isdigit() else
                       ordinal_map.get(ordinal[1], 1) if ordinal else 1)
    if ranked_position > min(20, limit) and "street_rank" in tools and "charge_load" in metrics:
        need(f"街镇榜只取前{min(20, limit)}名，请选择榜内名次查询曲线。")
    compare = bool(re.search("比较|对比|相差|差多少|差值|相减", q))
    if len(dates) * max(1, len(times)) > 1 and (tools or len(metrics) != 1):
        need("日期或时段对比请指定单个历史指标。")
    return Facts(dates, times, metrics, areas, street.name if street else None, grid,
                 min(20, limit), explicit, tools, threshold, compare, limit > 20,
                 date_range=interval, ranked_position=ranked_position,
                 requested_total=request_total_and_district_rank(q))


def ground_pile_compare_energy_peak(q):
    """Ground an independent archive comparison plus daily-energy maximum."""
    districts = [name for _, name in sorted((q.find(name), name) for name in DISTRICTS if name in q)]
    if len(districts) != 2:
        need("请明确要比较桩数的两个行政区。")
    try:
        _, date_range = split_range(q)
    except QueryError:
        date_range = None
    if not date_range:
        need("要查哪几天的日电量最高？请提供日期范围，例如课程7天或9月1日到9月7日。单个日期无法比较最高日。")
    return Facts([LAST], [], ["pile_count", "energy_kwh"], districts, None, None,
                 0, bool(re.search(r"\d{1,2}月\d{1,2}日", q)), ["regions", "week"],
                 None, True, False, date_range=date_range,
                 compound_mode="district_piles_and_energy_peak")


def ground_total_plus_rank(q):
    found = set(terms(STREET.sub("", q)))
    total_metric = "normal_pile_count" if "normal_pile_count" in found else "pile_count"
    rank_metric = next((metric for metric in ("energy_kwh", "charge_load", "normal_pile_count", "pile_count")
                        if metric in found and metric != total_metric), total_metric)
    street_rank = bool(re.search(r"街道|街镇", q))
    rank_tool = "street_rank" if street_rank else "district_rank"
    match = re.search(rf"(?:前|top)\s*({COUNT_TOKEN})|({COUNT_TOKEN})\s*(?:个|名)?\s*(?:行政区|区|街道|街镇)", q, re.I)
    top = count_value(match[1] or match[2]) if match else 5
    if not 1 <= top <= 20:
        need("排名数量请指定 1 至 20。")
    day_matches = list(DATE.finditer(q))
    if rank_metric in {"energy_kwh", "charge_load"} and len(day_matches) != 1:
        need("复合查询中的日排名需要明确一个查询日期。")
    if len(day_matches) > 1:
        need("复合查询中的日排名一次只支持一个明确日期。")
    dates = [parse_date(day_matches[0][0], None)[0]] if day_matches else [LAST]
    explicit = bool(day_matches)
    metrics = list(dict.fromkeys([total_metric, rank_metric]))
    return Facts(dates, [], metrics, [], None, None, top, explicit,
                 [rank_tool], None, False, top > 20, requested_total=True,
                 requested_rank_metric=rank_metric)


class InvalidPlan(ValueError):
    pass


def check(condition):
    if not condition:
        raise InvalidPlan("计划未通过工具、范围或依赖检查")


def validate(raw, f):
    plan = Plan.model_validate(raw)
    index = {s.id: s for s in plan.steps}
    check(len(index) == len(plan.steps))
    for s in plan.steps:
        check(s.tool in TOOLS.get(s.agent, {}))
        check(len(set(s.depends_on)) == len(s.depends_on) and set(s.depends_on) <= index.keys())
    ordered = []
    done = set()
    while len(done) < len(index):
        ready = [s for s in plan.steps if s.id not in done and set(s.depends_on) <= done]
        check(ready)
        ordered.extend(ready)
        done.update(s.id for s in ready)
    leaves = set(index) - {p for s in ordered for p in s.depends_on}
    check(len(leaves) == 1)
    used, observed, dates, times, signatures = [], set(), set(), set(), set()
    for s in ordered:
        a, tool = s.args, s.tool
        parents = [index[i] for i in s.depends_on]
        check(all(p.agent != "answer" for p in parents))
        if s.agent == "answer":
            check(s.id in leaves and a == Args())
            if tool == "summarize":
                check(len(parents) >= 1)
            elif tool == "peak":
                check(len(parents) == 1 and parents[0].tool == "read"
                      and parents[0].args.metric == "charge_load" and not parents[0].args.slot)
            elif tool == "reconcile":
                check(len(parents) == 1 and parents[0].tool == "current")
            elif tool == "compare":
                if len(parents) == 1:
                    check(parents[0].tool == "paired")
                else:
                    check(len(parents) == 2 and all(p.tool == "read" and not p.depends_on for p in parents))
                    x, y = [p.args for p in parents]
                    check(x.metric == y.metric and bool(x.slot) == bool(y.slot))
                    check(x.metric != "charge_load" or x.slot)
                    check((x.dt == y.dt) != (x.slot == y.slot))
            continue
        check(len(parents) <= 1)
        if tool != "read":
            check(tool in f.tools)
            used.append(tool)
        if s.agent == "history":
            check(a.metric in f.metrics)
            observed.add(a.metric)
            if tool == "week":
                check(a.metric == "energy_kwh")
            if tool == "filter":
                check(a.metric == "load_ratio")
            if tool == "grid_max":
                check(a.metric == "charge_load")
            if tool in RANKS:
                check(not f.street and not f.grid and (tool == "street_rank" or not f.areas))
            if tool == "read" and a.metric == "charge_load":
                check(not set(f.tools).intersection({"paired", "current", "series", "outlook"}))
        else:
            check(a.metric in (None, "charge_load"))
            if tool not in ("metrics", "alerts"):
                observed.add("charge_load")
        if not a.dt and len(f.dates) == 1:
            a.dt = f.dates[0]
        check(a.dt in f.dates)
        if a.grid:
            check(a.grid == f.grid)
        if a.district:
            check(a.district in f.areas)
        if a.street:
            check(a.street == f.street)
        dates.add(a.dt)
        if a.slot:
            check(a.slot in f.slots and tool not in ("week", "metrics"))
            check(s.agent != "history" or a.metric in ("charge_load", "load_ratio"))
            times.add(a.slot)
        if tool == "outlook":
            check(f.grid and a.slot)
        if tool == "paired":
            check(a.grid == f.grid and a.slot in f.slots)
        if tool == "grid_max" or tool in RANKS and a.metric == "charge_load":
            check(a.slot or parents)
        if parents:
            parent = parents[0]
            if parent.tool in RANKS:
                if f.drill:
                    check((parent.tool, tool) in {("district_rank", "street_rank"), ("street_rank", "read")})
                else:
                    # A ranked street list can be followed by an all-day curve
                    # for its first row. `PlanExecutor.one` resolves that row
                    # from the actual returned ranking, so a top-N limit alone
                    # does not make this dependency ambiguous.
                    check(tool == "read" and (f.top == 1 or parent.tool in RANKS))
                    check(f.top == 1 or a.metric != "charge_load" or a.slot or parent.tool == "street_rank")
            elif parent.tool == "week":
                check(tool in ("read", *RANKS))
            elif parent.tool == "grid_max":
                check(tool in ("read", "series", "paired"))
            elif parent.tool == "current":
                check(tool == "series")
            else:
                check(parent.tool == "read" and parent.args.metric == "charge_load" and not parent.args.slot
                      and not a.slot and tool in ("read", "grid_max", "filter", *RANKS)
                      and a.metric in ("load_ratio", "charge_load"))
        sig = (tool, a.dt, a.slot or 0, a.metric, tuple(s.depends_on))
        sig = (*sig, a.district, a.street, a.grid)
        check(sig not in signatures)
        signatures.add(sig)
    check(sorted(set(used)) == sorted(f.tools) and set(f.metrics) <= observed)
    check(dates == set(f.dates) and times == set(filter(None, f.slots)))
    if f.requested_total:
        total_reads = [s for s in ordered if s.agent == "history" and s.tool == "read"
                       and s.args.metric in {"pile_count", "normal_pile_count"}]
        ranked = [s for s in ordered if s.agent == "history" and s.tool in RANKS
                  and s.args.metric == f.requested_rank_metric]
        check(len(total_reads) == 1 and len(ranked) == 1)
        check(not total_reads[0].depends_on and not ranked[0].depends_on)
    last = ordered[-1]
    if f.drill:
        # The requested district, street metric and selected position cannot be
        # exchanged, skipped or modified by a generated plan.
        expected = hierarchy_steps(f)
        for read in expected[:-1]:
            read.args.dt = f.dates[0]
        check(ordered == expected)
    if "paired" in used or f.compare and (len(dates) > 1 or len(times) > 1):
        check(last.tool == "compare")
    if "current" in used and "series" in used:
        check(any(s.tool == "series" and s.depends_on for s in ordered))
    if any(t in used for t in (*RANKS, "week", "grid_max")):
        independent_total = f.requested_total and all(s.args.metric in {"pile_count", "normal_pile_count"}
                                                       for s in ordered if s.tool == "read")
        check(independent_total or all(s.depends_on for s in ordered if s.tool == "read"))
    if "current" in used and len(ordered) <= 2 and len(used) == 1 and not f.metrics[:-1]:
        check(last.tool == "reconcile")
    return ordered


def step(n, agent, tool, metric=None, deps=(), **kwargs):
    return Step(id=f"s{n}", agent=agent, tool=tool, args=Args(metric=metric, **kwargs), depends_on=list(deps))


def fallback(f):
    # Only unambiguous decompositions. Never run an unvalidated model plan.
    if f.requested_total and len(f.tools) == 1 and f.tools[0] in RANKS:
        metric = next((m for m in f.metrics if m in {"pile_count", "normal_pile_count"}), None)
        rank_metric = f.requested_rank_metric or metric
        return [step(1, "history", "read", metric),
                step(2, "history", f.tools[0], rank_metric),
                step(3, "answer", "summarize", deps=["s1", "s2"])]
    if f.compound_mode == "district_piles_and_energy_peak":
        return [step(1, "history", "regions", "pile_count"),
                step(2, "history", "week", "energy_kwh", district=f.areas[0]),
                step(3, "history", "week", "energy_kwh", district=f.areas[1]),
                step(4, "answer", "summarize", deps=["s1", "s2", "s3"])]
    if set(f.tools) == {"alerts", "current"} and f.metrics == ["charge_load"]:
        slot = next(iter(f.slots), None)
        return [step(1, "realtime", "current", slot=slot), step(2, "realtime", "alerts", slot=slot),
                step(3, "answer", "summarize", deps=["s1","s2"])]
    if f.tools in (["paired"], ["current"]) and set(f.metrics) <= {"charge_load"}:
        paired = f.tools == ["paired"]
        return [step(1, "forecast" if paired else "realtime", f.tools[0], slot=next(iter(f.slots), None), grid=f.grid),
                step(2, "answer", "compare" if paired else "reconcile", deps=["s1"])]
    if not f.tools and len(f.metrics) == 1 and (len(f.dates) == 2 or len(f.slots) == 2):
        steps = [step(i, "history", "read", f.metrics[0], dt=d, slot=t)
                 for i, (d, t) in enumerate(((d, t) for d in f.dates for t in (f.slots or [None])), 1)]
        return steps + [step(3, "answer", "compare" if f.compare else "summarize", deps=["s1", "s2"])]
    if not f.tools and not f.compare and not f.slots and 1 < len(f.metrics) <= 5:
        steps = [step(i, "history", "read", m) for i, m in enumerate(f.metrics, 1)]
        return steps + [step(len(steps)+1, "answer", "summarize", deps=[s.id for s in steps])]
    if f.tools == ["street_rank"] and {"energy_kwh", "charge_load"} <= set(f.metrics):
        return [step(1, "history", "street_rank", "energy_kwh"),
                step(2, "history", "read", "charge_load", deps=["s1"]),
                step(3, "answer", "peak", deps=["s2"])]
    if f.tools == ["district_rank"] and {"pile_count", "charge_load"} <= set(f.metrics):
        return [step(1, "history", "district_rank", "pile_count"),
                step(2, "history", "read", "charge_load", slot=next(iter(f.slots), None), deps=["s1"]),
                step(3, "answer", "summarize", deps=["s2"])]
    if f.tools == ["grid_max"] and "charge_load" in f.metrics:
        return [step(1, "history", "grid_max", "charge_load", slot=next(iter(f.slots), None)),
                step(2, "history", "read", "charge_load", deps=["s1"]),
                step(3, "answer", "peak", deps=["s2"])]
    if f.tools == ["week"] and {"energy_kwh", "charge_load"} <= set(f.metrics):
        return [step(1, "history", "week", "energy_kwh"),
                step(2, "history", "read", "charge_load", slot=next(iter(f.slots), None), deps=["s1"]),
                step(3, "answer", "summarize", deps=["s2"])]
    return []


async def plan_question(q, f, allow_model):
    if f.drill:
        method = "全市区榜与街镇榜分别查询" if f.city_streets else "按区、街镇逐级查询"
        return validate(Plan(steps=hierarchy_steps(f)), f), method, None
    if f.compound_mode or f.requested_total:
        plan = validate(Plan(steps=fallback(f)), f)
        return plan, "按独立问题拆分后并行查询", None
    facts = dict(dates=f.dates, slots=f.slots, metrics=f.metrics, tools=f.tools,
                 top=f.top, grid=f.grid, district=f.areas[0] if f.areas else None, street=f.street)
    prompt = PROMPT + "\n本题约束 JSON " + json.dumps(facts, ensure_ascii=False)
    raw, method = (await deepseek.request_json(q, prompt, 900)) if allow_model else (None, "模型已关闭")
    if raw is not None:
        try:
            return validate(raw, f), method, None
        except (InvalidPlan, ValidationError):
            method = "模型计划未通过校验"
    try:
        return validate(Plan(steps=fallback(f)), f), "规则降级", method
    except (InvalidPlan, ValidationError):
        need(method + "。没有执行查询，请拆分问题或明确指标和先后关系。")


def single_tool(s, q):
    if s["route"] == "realtime":
        return "alerts" if re.search("告警|预警", q) else "current"
    if s["route"] == "forecast":
        return ("metrics" if re.search(SCORE + "|误差|指标", q, re.I) else
                "outlook" if re.search("未来|接下来|四步|下一个|后续|之后", q) else "series")
    return ("week" if s["week"] else "statistics" if s.get("statistics") else
            "filter" if s["threshold"] else "grid_max" if "网格" in q and "最高" in q and s["metric"] == "charge_load" else
            "street_rank" if s["rank_street"] else "district_rank" if s["ranking"] else
            "regions" if len(s["areas"]) == 2 else "read")

