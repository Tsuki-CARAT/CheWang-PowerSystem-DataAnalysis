"""Session-aware routing to bounded MySQL SELECTs and read-only CPW gateway tools."""
import asyncio
import re
import time
import unicodedata
import uuid
from collections import OrderedDict
from datetime import date, timedelta

import httpx

if __package__:
    from .selection import selected, choice, label, versions
else:
    from selection import selected, choice, label, versions

if __package__:
    from .query_requirements import require_scope, explicit_followup, Missing
    from .outlook_query import resolve_outlook
else:
    from query_requirements import require_scope, explicit_followup, Missing
    from outlook_query import resolve_outlook
if __package__:
    from . import deepseek
    from .agent_service import Gateway, HistoryAgent, RealtimeAgent, ForecastAgent
    from .resolver import parse_slot, parse_date, resolve, QueryError, need, DATE, RANGE, WEEK, RELATIVE, split_range, normalize
    from .domain import METRICS, DISTRICTS, STREETS, FIRST, LAST, GRID_SUGGESTIONS, STATIC_ARCHIVE_METRICS
    from .sql_guard import SQLPolicyError
    from .planning import requires_plan, ground, request_pile_compare_energy_peak, request_total_plus_rank
    from .orchestrator import PlanExecutor
    from .cluster_adapters import HBaseAdapter, HiveAdapter, ClusterEmpty, ClusterUnavailable
    from .cluster_probe import probe as cluster_probe
    from .source_agents import HiveAgent, HBaseAgent
    from .source_execution import run_sources
else:
    import deepseek
    from agent_service import Gateway, HistoryAgent, RealtimeAgent, ForecastAgent
    from resolver import parse_slot, parse_date, resolve, QueryError, need, DATE, RANGE, WEEK, RELATIVE, split_range, normalize
    from domain import METRICS, DISTRICTS, STREETS, FIRST, LAST, GRID_SUGGESTIONS, STATIC_ARCHIVE_METRICS
    from sql_guard import SQLPolicyError
    from planning import requires_plan, ground, request_pile_compare_energy_peak, request_total_plus_rank
    from orchestrator import PlanExecutor
    from cluster_adapters import HBaseAdapter, HiveAdapter, ClusterEmpty, ClusterUnavailable
    from cluster_probe import probe as cluster_probe
    from source_agents import HiveAgent, HBaseAgent
    from source_execution import run_sources


def parse_conditional_request(question):
    """Parse a bounded live missing-rate condition with two registered branches."""
    q = unicodedata.normalize("NFKC", question or "")
    if not re.search(r"否则|不然|反之", q):
        return None
    condition = re.search(r"(不超过|不高于|不低于|不大于|不小于|不少于|超过|高于|大于|低于|小于|至少|至多)\s*(\d+(?:\.\d+)?)\s*%", q)
    if not condition or not re.search(r"缺网率|缺报率|缺失率|missing[_ ]?ratio", q[:condition.start()], re.I):
        return None
    otherwise = re.search(r"否则|不然|反之", q[condition.end():])
    if not otherwise:
        return None
    cut = condition.end() + otherwise.start()
    true_text = q[condition.end():cut]
    false_text = q[condition.end() + otherwise.end():]
    def branch(text):
        if re.search(r"预测|v5|模型", text, re.I):
            return "forecast"
        if re.search(r"历史|离线|缺报|有桩格|有桩网格", text):
            return "history"
        return None
    true_branch, false_branch = branch(true_text), branch(false_text)
    if not true_branch or not false_branch or true_branch == false_branch:
        return None
    op = condition[1]
    threshold = float(condition[2]) / 100
    return dict(operator=op, threshold=threshold,
                true_branch=true_branch, false_branch=false_branch,
                true_text=true_text.strip(" ，,；;。"), false_text=false_text.strip(" ，,；;。"),
                predicate=f"缺网率 {op} {float(condition[2]):g}%")


def _clarification_options(items):
    """Return a small, deterministic set of safe choices for the UI.

    These are vocabulary or dimension values, never query results. Keeping the
    list short makes the card usable on a 16GB development machine and avoids
    putting a whole dimension table into a chat response.
    """
    seen = set()
    options = []
    for item in items:
        if isinstance(item, str):
            label, value, detail = item, item, ""
        else:
            label, value, detail = item
        if not value or value in seen:
            continue
        seen.add(value)
        options.append({"label": label, "value": value, **({"detail": detail} if detail else {})})
    return options[:5]


def clarification_for(question, message, state=None, scope=None):
    """Build a structured, user-facing follow-up for a clarification error.

    The function deliberately uses only the registered business vocabulary and
    dimension values. It does not call the model, query the database, or expose
    credentials. Older clients can continue to render ``answer`` while newer
    clients use this object to show a ChatGPT-style follow-up card.
    """
    q = unicodedata.normalize("NFKC", question or "").strip()
    message = str(message or "请补充查询条件。")
    state = state or {}
    scope = scope or {}
    prior = state.get("slots", {}) if isinstance(state, dict) else {}
    combined = f"{q} {message}"
    if message.startswith("街镇榜"):
        limit = int(re.search(r"前(\d+)名", message)[1])
        return dict(question=message, missing=["street_position"],
                    detail="先确定排名第一的区，再按区内街镇排名，最后查所选街镇的 96 点负荷和峰值。",
                    hint=f"填写第 1 至 {min(20,limit)} 名，例如第1名",
                    options=_clarification_options([f"第{i}名" for i in range(1, min(limit,5)+1)]))
    if message.startswith(("请指定区排名依据", "请指定街镇排名依据")):
        target = "街镇" if "街镇" in message else "区"
        return dict(question=f"{target}按什么指标排名？", missing=["rank_metric"],
                    detail=f"只需补充{target}的排序指标。日期和其他步骤会保留。",
                    hint="例如日充电量", options=_clarification_options(["日充电量", "桩数", "额定容量"]))
    if message.startswith("时间“"):
        invalid = message.split("”")[0][3:]
        return dict(question=f"“{invalid}”不是有效的 15 分钟起点。要改查哪个时段？",
                    detail="可选全天 96 点，或输入具体起点。18:00 表示 18:00–18:15。",
                    missing=["slot"], hint="例如 18:00 或第73时段",
                    options=_clarification_options([("全天 96 点", "全天", "每 15 分钟一个点"),
                        ("17:45–18:00", "第72时段", "第72时段"),
                        ("18:00–18:15", "第73时段", "第73时段")]))

    if re.search(r"请(?:明确|指定|选择|补充).*指标|缺少.*指标", message, re.I):
        return {
            "question": "你希望查询哪一个业务指标？",
            "detail": "当前问题已经能确定查询范围，但缺少明确指标。请选择一个指标，后续会沿用当前对话中的日期、区域和时段。",
            "hint": "例如输入“日充电量”",
            "missing": ["metric"],
            "options": _clarification_options([
                ("日充电量", "日充电量", "按天统计，单位 kWh"),
                ("充电负荷", "充电负荷", "查询 15 分钟分时功率，单位 kW"),
                ("充电桩数量", "充电桩数量", "统计充电桩总数，单位 根"),
                ("负载率", "负载率", "返回负载率百分比"),
                ("网格数", "网格数", "统计网格数量，单位 个"),
            ]),
        }

    if re.search(r"网格编号|完整网格|RowKey|网格.*指定|网格.*编号", message, re.I) or (
        "网格" in combined and not re.search(r"(?<![0-9_])\d+_\d+(?![0-9_])", combined)
        and re.search(r"编号|指定|明确|请使用", message)
    ):
        return {
            "question": "要查询哪一个网格？",
            "detail": "网格查询需要一个网格编号，格式为“数字_数字”，例如 100_119。",
            "hint": "输入完整网格编号，例如 100_119",
            "missing": ["grid"],
            "options": _clarification_options(GRID_SUGGESTIONS),
        }

    if re.search(r"区或街道|行政区|区名|街道|两个需要比较|全市的区排名|街道全名", message, re.I):
        district = scope.get("district") or (prior.get("areas") or [None])[0]
        street_values = [s.name for s in STREETS.values() if not district or s.district == district]
        if re.search(r"街道|街道全名", message, re.I):
            values = sorted(street_values)[:5]
            detail = "请选择一个街道，或在卡片输入框中填写街道全名。"
            missing = ["street"]
        else:
            values = sorted(DISTRICTS)[:5]
            detail = "请选择一个上海行政区。若要比较两个区域，请在自定义回复中同时写出两个区名。"
            missing = ["district"]
        return {
            "question": "需要补充查询的行政区或街道。",
            "detail": detail,
            "hint": "输入真实区名或街道全名",
            "missing": missing,
            "options": _clarification_options(values),
        }

    if (not re.search(r"哪几天|日期范围|起止日期|单个日期无法比较", message, re.I)
            and re.search(r"日期|单日|完整日期|YYYY-MM-DD|历史数据只覆盖", message, re.I)):
        last = date.fromisoformat(LAST)
        values = [LAST, (last - timedelta(days=1)).isoformat(), FIRST]
        if re.search(r"复合查询中的日排名", message):
            return {
                "question": "日充电量前十街道要查哪一天？",
                "detail": "上海市登记桩总数共用同一份设备档案，不需要日期。所选日期只用于日充电量街道排名。",
                "hint": f"例如输入 {LAST}",
                "missing": ["date"],
                "options": _clarification_options(values),
            }
        return {
            "question": "要查询哪一天？",
            "detail": f"可查询日期为 {FIRST} 至 {LAST}。请选择范围内的单日日期，或在卡片内输入 YYYY-MM-DD。",
            "hint": f"例如输入 {LAST}",
            "missing": ["date"],
            "options": _clarification_options(values),
        }

    if re.search(r"哪几天|日期范围|起止日期|单个日期无法比较|课程7天", message, re.I):
        return {
            "question": "要比较哪几天的日充电量？",
            "detail": "找最高日电量需要至少两个日期。可选课程7天，或输入明确的起止日期。已保留两个行政区和桩数对比请求。",
            "hint": "例如课程7天，或9月1日到9月7日",
            "missing": ["date_range"],
            "options": _clarification_options(["课程7天"]),
        }

    if re.search(r"时段|15 分钟|15分钟|全天还是单个", message, re.I):
        return {
            "question": "要查询全天曲线，还是某一个 15 分钟时段？",
            "detail": "课程分时数据按 96 个 15 分钟时段保存。请选择全天，或输入 1 到 96 的时段编号，系统会沿用当前日期和区域。",
            "hint": "例如输入“全天”或“第72时段”",
            "missing": ["slot"],
            "options": _clarification_options([
                ("全天", "全天", "返回当天 96 个时段"),
                ("第72时段", "第72时段", "17:45–18:00"),
                ("第48时段", "第48时段", "11:45–12:00"),
            ]),
        }

    return {
        "question": "还需要补充一个查询条件。",
        "detail": message + " 请在下方选择可用条件，或使用卡片内输入框补充完整说明。",
        "hint": "输入补充条件…",
        "missing": ["clarification"],
        "options": [],
    }


def independent_query_clauses(question):
    """Split sibling query intents, requiring evidence on both sides of a boundary."""
    q = unicodedata.normalize("NFKC", question or "").strip()
    # Source-specific multi-step requests have their own dependency planner.
    if re.search(r"hive|hbase|kafka|flink|spark", q, re.I):
        return []
    # Ordinals and anaphora bind downstream questions to rows from an earlier
    # ranking. Those are dependencies, not sibling queries.
    if (re.search(r"再单独查|最后单独查|随后查|接着查", q)
            and re.search(r"这个区|该区|第一名街镇|第二名街镇|第[一二三四五六七八九十\d]+名街镇|榜首街镇", q)):
        return []
    actions = r"查询|查|统计|计算|对比|比较|排名|排行|总数|总量|一共|多少|几个|平均|均值|最高|最低|最多|最少|前\s*\d+|top\s*\d+|告警|版本"
    metrics = {key: definition.pattern for key, definition in METRICS.items()}
    def is_task(text):
        metric_present = any(re.search(pattern, text, re.I) for pattern in metrics.values())
        special_present = bool(re.search(r"告警|预警|模型版本|预测版本|版本号", text))
        return (metric_present or special_present) and bool(re.search(actions, text, re.I))

    # Explicit verbs make a strong boundary. The second pass considers natural
    # conjunctions only when both resulting phrases independently express a task.
    explicit = re.split(
        r"[,，;；]\s*(?=(?:然后|再|同时|并且|以及|和)?(?:查询|查|统计|计算|对比|比较))"
        r"|(?=(?:再查|再查询|然后查|然后查询|并查|并查询|和查|和查询|以及查|以及查询|同时查|同时查询))",
        q)
    clauses = [re.sub(r"^(?:然后|再|同时|并且|以及|和)?(?:查询|查|统计|计算|对比|比较)\s*", "", p).strip()
               for p in explicit if p.strip()]
    expanded = []
    connector = re.compile(r"(?:并且|同时|以及|另外|此外|还需要|还要|顺便|然后|再|分别|并|和|与|及)")
    for clause in clauses:
        matches = list(connector.finditer(clause))
        pieces, start = [], 0
        for match in matches:
            left, right = clause[start:match.start()].strip(" ，,；;"), clause[match.end():].strip(" ，,；;")
            if is_task(left) and is_task(right):
                pieces.append(left)
                start = match.end()
        pieces.append(clause[start:].strip(" ，,；;"))
        expanded.extend(piece for piece in pieces if piece)
    return expanded if len(expanded) > 1 and all(is_task(piece) for piece in expanded) else []


def attach_to_relevant_clause(base, item, field):
    clauses = independent_query_clauses(base)
    def metrics(clause):
        found = set()
        for key, definition in METRICS.items():
            if re.search(definition.pattern, clause, re.I):
                found.add(key)
        return found
    def has_location(clause):
        return (any(name in clause for name in STREETS)
                or any(name in clause for name in DISTRICTS)
                or bool(re.search(r"它|其|该镇|该街镇|该街道|榜首街镇|第一名街镇|上述街镇", clause))
                or bool(re.search(r"全市|上海市?|全上海|\d+_\d+", clause)))

    if len(clauses) >= 2:
        candidates = list(range(len(clauses)))
        if field in ("date", "date_range"):
            candidates = [i for i, clause in enumerate(clauses)
                          if metrics(clause) - STATIC_ARCHIVE_METRICS]
            targets = [i for i in candidates if not DATE.search(clauses[i])]
            if targets:
                clauses = [clause + ("，" + item if i in targets else "")
                           for i, clause in enumerate(clauses)]
                return clauses[0] + "".join("，查" + clause for clause in clauses[1:])
        elif field == "slot":
            candidates = [i for i, clause in enumerate(clauses)
                          if metrics(clause).intersection({"charge_load", "load_ratio", "avg_load_kw"})]
        elif field == "aggregation":
            candidates = [i for i, clause in enumerate(clauses) if "load_ratio" in metrics(clause)]
        elif field == "metric":
            candidates = [i for i, clause in enumerate(clauses)
                          if re.search(r"排名|排行|榜|前\s*\d+|top\s*\d+|最高|最多", clause, re.I)
                          and not metrics(clause)]
        elif field == "location":
            candidates = [i for i, clause in enumerate(clauses) if not has_location(clause)]
        else:
            candidates = []
        if candidates:
            targets = candidates if field in ("location", "slot") else [candidates[-1]]
            clauses = [clause + ("，" + item if i in targets else "")
                       for i, clause in enumerate(clauses)]
            return clauses[0] + "".join("，查" + clause for clause in clauses[1:])

    # Cross-source plans are not sibling-query clauses. Bind a supplement to
    # the source clause that is missing that particular slot.
    source_pattern = re.compile(r"hive|hbase|mysql|实时|预测|(?<![A-Za-z])v5(?![A-Za-z])", re.I)
    source_hits, seen = [], set()
    for hit in source_pattern.finditer(base):
        source = hit[0].lower()
        if source not in seen:
            seen.add(source)
            source_hits.append(hit)
    if len(source_hits) >= 2 and field in ("metric", "location", "slot"):
        ends = [source_hits[i + 1].start() if i + 1 < len(source_hits) else len(base)
                for i in range(len(source_hits))]
        candidates = []
        for hit, end in zip(source_hits, ends):
            clause = base[hit.end():end]
            keys = metrics(clause)
            if field == "metric" and re.search(r"排名|排行|榜|前\s*\d+|top\s*\d+|最高|最多", clause, re.I) and not keys:
                candidates.append(end)
            elif field == "location" and not has_location(clause):
                candidates.append(end)
            elif field == "slot" and keys.intersection({"charge_load", "load_ratio", "avg_load_kw"}):
                candidates.append(end)
        if candidates:
            out = base
            for end in sorted(set(candidates), reverse=True):
                position = end
                start = max((hit.end() for hit in source_hits if hit.end() <= end), default=0)
                clause = out[start:end]
                tail = re.search(r"\s*(?:再用|然后用|再让|接着用|再查|然后查|[,，、;；])\s*$", clause)
                if tail:
                    position = start + tail.start()
                out = out[:position].rstrip(" ，,、；;") + "，" + item + "，" + out[position:].lstrip(" ，,、；;")
            return out

    if len(clauses) < 2:
        return base + "，" + item
    candidates = list(range(len(clauses)))
    if field in ("date", "date_range"):
        candidates = [i for i, clause in enumerate(clauses)
                      if metrics(clause) - STATIC_ARCHIVE_METRICS]
    elif field == "slot":
        candidates = [i for i, clause in enumerate(clauses)
                      if metrics(clause).intersection({"charge_load", "load_ratio", "avg_load_kw"})]
    elif field == "aggregation":
        candidates = [i for i, clause in enumerate(clauses) if "load_ratio" in metrics(clause)]
    target = candidates[-1] if candidates else len(clauses) - 1
    clauses[target] += "，" + item
    return clauses[0] + "".join("，查" + clause for clause in clauses[1:])


def apply_supplements(question):
    """Replay a clarification card with all confirmed conditions intact.

    The UI sends one field marker with every answer. Markers make a response
    unambiguous even when the original question contains several possible
    dates, metrics, or locations. They are removed before the normal parser.
    """
    pieces = re.split(r"[,，]\s*补充条件[:：]", question)
    base = pieces[0].strip()
    for index, raw in enumerate(pieces[1:], 1):
        # A conflicting reply has not been confirmed. Replay only the user's decision.
        if index+1 < len(pieces) and re.match(r"补充字段[:：]range_conflict[,，]",pieces[index+1]):
            continue
        item = raw.strip()
        if not item:
            continue
        field = None
        marker = re.match(r"补充字段[:：]?([a-z_]+)\s*[,，]?", item, re.I)
        if marker:
            field = marker.group(1).lower()
            item = item[marker.end():].strip()
        if field == "street_scope" and item in ("排名第一的区内", "全市街镇", "全市", "区内"):
            # Avoid introducing another rank number or metric in the request.
            item = "街镇范围全市" if "全市" in item else "街镇范围区内"
        if field == "range_conflict":
            if item == "保留原范围":
                continue
            field = "date_range"
        if not item:
            continue
        if field in ("date","date_range") or not field and (
                RANGE.search(item) or re.fullmatch(WEEK, item) or DATE.fullmatch(item)):
            # Repair invalid / partial dates without discarding the location or metric.
            base = re.sub(RELATIVE, "", base)
            base = RANGE.sub("", base)
            base = re.sub(WEEK, "", DATE.sub("", base))
            base = re.sub(r"(?<![_\d])\d{1,2}[日号](?!均|充电量)", "", base)
        elif field in ("location","metric","direction") and (DATE.search(item) or re.search(WEEK,item)):
            _, interval = split_range(normalize(base))
            if interval:
                try:
                    extra, new_range = split_range(normalize(item))
                except QueryError:
                    new_range = None
                if interval != new_range:
                    raise Missing("range_conflict","是否更换已选日期范围？",
                                  "已选 " + " 至 ".join(interval) + "。单日无法比较，请保留原范围或重新输入起止日期。",
                                  ["保留原范围"],"例如 9月2日到9月6日", {"date_range":interval})
                item = extra
        if item == "日均功率":
            base = re.sub(r"(?:充电)?(?:负荷|功率)", "", base)
        if re.fullmatch(r"\d{1,2}:\d\d|第\d+时段",item):
            base = re.sub(r"平均(?=(?:充电)?(?:功率|负荷))","",base)
        if item in ("桩数","日充电量","额定容量") and re.search("街道|街镇",base):
            first = re.search(r"最[多高]的?(?:行政)?区", base)
            if first and not any(re.search(m.pattern, base[:first.end()]) for m in METRICS.values()):
                base = item + base
                continue
        if field == "slot" or re.fullmatch(r"全天|第?\d{1,2}(?:个)?时段|slot\d+|\d{1,2}:\d{2}|\d{1,2}点(?:\d+分?)?", item, re.I):
            base = re.sub(r"第\d+(?:个)?时段|slot\s*=?\s*\d+|\d{1,2}:\d{1,2}|(?<!\d)(?!96点)\d{1,2}点(?:\d+分?)?|全天|日内", "", base, flags=re.I)
        elif re.fullmatch(r"第?\d+名", item):
            item = "第" + item.lstrip("第")
            base = re.sub(r"第[一二三四五六七八九十\d]+名", "", base)
        if item == "按区":
            item = "各区"
        if field == "rank_period" and item == "按天排名":
            item = "按天"
        base = attach_to_relevant_clause(base, item, field)
    return base


def apply_dashboard_defaults(question, scope):
    """Dashboard state is display context and must never fill query slots."""
    return unicodedata.normalize("NFKC", question or "").strip()


def m05_intent(question):
    """Recognize M05 by its business concepts, regardless of word order."""
    q = unicodedata.normalize("NFKC", question)
    realtime = bool(re.search(r"实时|当前窗口|最新回放", q))
    ratio = bool(re.search(r"负载率|容量利用率", q))
    ranking = bool(re.search(r"最高|最大|排名|排序|前\s*\d+|前[一二三四五六七八九十]+|top\s*\d+", q, re.I))
    grids = bool(re.search(r"网格|\d+_\d+|格", q))
    forecast = bool(re.search(r"预测|v5|模型", q, re.I))
    compare = bool(re.search(r"对比|比较|偏差|差值|相减|差多少|减去|误差", q))
    rank = realtime and ratio and ranking and grids
    return dict(rank=rank, bundle=rank and forecast and compare)


def m05_followup_intent(question, previous_intent):
    q = unicodedata.normalize("NFKC", question)
    refers = bool(re.search(r"这三|前三|这几|这几个|它们|上述|同网格|同一组|这批", q))
    historical = bool(re.search(r"历史|离线|同一时段|相同时段", q))
    forecast = bool(re.search(r"预测|v5|模型", q, re.I))
    compare = bool(re.search(r"对比|比较|偏差|差值|相减|差多少|减去|误差", q))
    return previous_intent == "live_grid_ratio_rank" and refers and historical and forecast and compare


class SupervisorAgent:
    def __init__(self, *, allow_model=True):
        self.allow_model = allow_model
        self.agents = {a.name: a for a in (HistoryAgent(), RealtimeAgent(), ForecastAgent(), HiveAgent(), HBaseAgent())}
        self.executor = PlanExecutor(self)
        self.sessions = OrderedDict()
        self.runs = OrderedDict()

    def session(self, sid):
        state = self.sessions.setdefault(sid, dict(session_id=sid, slots={}, last_intent=None,
                                                   turns=[], provenance=[]))
        self.sessions.move_to_end(sid)
        if len(self.sessions) > 256:
            self.sessions.popitem(last=False)
        return state

    async def _cluster_turn(self, q, context, state):
        return await run_sources(q, context, state, self.agents, allow_model=self.allow_model)

    async def _independent_turn(self, api, run_id, session_id, question, clauses, state):
        """Execute explicit sibling questions through the ordinary single-query resolver."""
        started = time.perf_counter()
        sections, events, sqls = [], [], []
        # Resolve every sibling before the first database call so a missing
        # slot in a later question cannot leave a partial multi-query result.
        prepared = [re.sub(r"容量加权|按总容量", "", clause) if "负载率" in clause or "负荷率" in clause else clause
                    for clause in clauses]
        resolved = [(clause, resolve(clause, {}, {})) for clause in prepared]
        for index, (clause, slots) in enumerate(resolved, 1):
            route = slots["route"]
            before = len(api.calls)
            rows, chart, answer, link = await self.agents[route].query(api, clause, slots)
            added_calls = api.calls[before:]
            sql = getattr(api, "sql", None)
            if sql:
                sqls.append(sql)
            title = ("行政区排名" if slots.get("ranking") and not slots.get("rank_street") else
                     "街镇排名" if slots.get("ranking") else METRICS.get(slots.get("metric"), METRICS["charge_load"]).title)
            section = dict(step_id=f"s{index}", source=route,
                           tool=("district_rank" if title == "行政区排名" else "street_rank" if title == "街镇排名" else "read"),
                           title=title, answer=answer, rows=rows, chart=chart, chart_type=chart,
                           scope=dict(dt=None if slots.get("metric") in STATIC_ARCHIVE_METRICS else slots.get("dt"),
                                      district="、".join(slots.get("areas", [])) or ("上海市" if slots.get("confirmed_city") else None),
                                      street=slots.get("street"), grid=slots.get("grid"), slot=slots.get("slot")),
                           resolved=slots, link=link, requests=added_calls, insights=list(api.insights))
            sections.append(section)
            events.append({"type": "plan.step.completed", "step_id": f"s{index}", "agent": route,
                           "rows": len(rows)})
        answer = "\n".join(section["answer"] for section in sections)
        result_rows = [{"查询项": section["title"], "结果": section["answer"]} for section in sections]
        trace = dict(path="独立子问题解析 → 分别执行受控单问 → 汇总", requests=api.calls,
                     tables=list(dict.fromkeys(p.get("table") for call in api.calls
                                               for p in call.get("meta", {}).get("provenance", []) if p.get("table"))),
                     row_count=sum(int(call.get("meta", {}).get("row_count", 0)) for call in api.calls),
                     query_ms=round(1000 * (time.perf_counter() - started)),
                     plan={"method": "按独立子问题分别解析", "steps":[
                         dict(id=section["step_id"], agent=section["source"], tool=section["tool"],
                              depends_on=[], status="completed", rows=len(section["rows"])) for section in sections]},
                     events=events, sqls=sqls, read_only=True)
        state.update(slots=sections[-1]["resolved"], last_intent="independent_queries")
        state["turns"] = (state["turns"] + [dict(run_id=run_id, question=question,
                           status="ok", chart_type="table")])[-20:]
        self.runs[run_id] = {"status": "completed", "events": events}
        return dict(schema_version="chat.v1", run_id=run_id, session_id=session_id,
                    status="ok", answer=answer, conclusion=answer, rows=result_rows,
                    chart_type="table", link=None,
                    scope={"source_results": [section["scope"] for section in sections]},
                    meta=dict(source="multi", status="ok", placeholder=False,
                              sources=[call["meta"] for call in api.calls]),
                    source="multi", trace=trace, sql=None, sqls=sqls,
                    answer_parts=[dict(step_id=section["step_id"], title=section["title"], text=section["answer"])
                                  for section in sections],
                    source_results=sections, insights=list(dict.fromkeys(
                        insight for section in sections for insight in section.get("insights", []))),
                    warnings=[], clarification=None)

    async def _conditional_turn(self, api, run_id, session_id, q, spec, day, slot, state):
        """Execute the condition read first, then exactly one data-dependent branch."""
        started = time.perf_counter()
        current = await api.read("realtime/current")
        actual_day = current["window_start"][:10]
        actual_slot = int(current["slot"])
        if actual_day != day or actual_slot != slot:
            need(f"实时数据当前窗口是 {actual_day} slot{actual_slot}，与请求的 {day} slot{slot} 不一致，未执行条件分支。")
        raw_ratio = (current.get("realtime") or {}).get("missing_ratio")
        if raw_ratio is None:
            raise QueryError("实时窗口没有缺网率，无法判断条件分支。", "empty")
        ratio = float(raw_ratio)
        ratio = ratio / 100 if ratio > 1 else ratio
        op, threshold = spec["operator"], spec["threshold"]
        passed = {
            "超过": ratio > threshold, "高于": ratio > threshold, "大于": ratio > threshold,
            "低于": ratio < threshold, "小于": ratio < threshold,
            "至少": ratio >= threshold, "不低于": ratio >= threshold,
            "不少于": ratio >= threshold, "不大于": ratio <= threshold,
            "不小于": ratio >= threshold, "不超过": ratio <= threshold,
            "至多": ratio <= threshold, "不高于": ratio <= threshold,
        }[op]
        branch_name = spec["true_branch"] if passed else spec["false_branch"]
        branch_question = spec["true_text"] if passed else spec["false_text"]
        branch_text = "满足条件分支" if passed else "否则分支"
        source_step = dict(id="s1", agent="realtime", tool="current", depends_on=[],
                           status="completed", rows=1)
        branch_step = dict(id="s2", agent=branch_name, tool="quality" if branch_name == "history" else "series",
                           depends_on=["s1"], status="completed")
        skipped_agent = spec["false_branch"] if passed else spec["true_branch"]
        skipped_step = dict(id="s3", agent=skipped_agent,
                            tool="quality" if skipped_agent == "history" else "series",
                            depends_on=["s1"], status="skipped",
                            skip_reason=f"条件「{spec['predicate']}」未命中该分支")
        if branch_name == "history":
            history_question = f"{day} slot{slot} 全市负荷质量分类，历史缺报格数和有桩格数"
            slots = dict(dt=day, explicit_dt=True, areas=[], metric="charge_load",
                         slot=slot, grid=None, street=None, route="history",
                         intent="quality", ranking=False, rank_street=False,
                         top=0, threshold=None, week=False, statistics=False)
            rows, chart, branch_answer, link = await self.agents["history"].query(
                api, history_question, slots)
            title = "同一窗口历史缺报格数和有桩格数"
        else:
            forecast_question = f"{day} slot{slot} {branch_question}"
            slots = resolve(forecast_question, {}, {}, source="forecast")
            rows, chart, branch_answer, link = await self.agents["forecast"].query(
                api, forecast_question, slots)
            title = "同一时段 v5 预测负荷"
        branch_step["rows"] = len(rows)
        live_pct = ratio * 100
        answer = (f"{day} slot{slot} 实时缺网率为 {live_pct:.2f}%，条件为“缺网率 {op} "
                  f"{threshold*100:g}%”，{branch_text}。{branch_answer}")
        calls = api.calls
        provenance = [p for call in calls for p in call.get("meta", {}).get("provenance", [])]
        events = [
            {"type": "plan.step.started", "step_id": "s1", "agent": "realtime", "tool": "current"},
            {"type": "plan.step.completed", "step_id": "s1", "rows": 1},
            {"type": "plan.step.started", "step_id": "s2", "agent": branch_name, "tool": branch_step["tool"]},
            {"type": "plan.step.completed", "step_id": "s2", "rows": len(rows)},
            {"type": "plan.step.skipped", "step_id": "s3", "agent": skipped_agent,
             "reason": skipped_step["skip_reason"]},
        ]
        plan = {"method": "实时条件求值后单分支执行",
                "condition": dict(predicate=spec["predicate"], observed=live_pct,
                                  selected=branch_name, matched=passed),
                "steps": [source_step, branch_step, skipped_step]}
        trace = dict(path="实时条件读取 → 数值判定 → 单一后续分支",
                     initial_scope={"dt": day, "slot": slot}, requests=calls,
                     tables=list(dict.fromkeys(p.get("table") for p in provenance if p.get("table"))),
                     row_count=sum(int(c.get("meta", {}).get("row_count", 0)) for c in calls),
                     result_row_count=len(rows), query_ms=round(1000*(time.perf_counter()-started)),
                     plan=plan, events=events, read_only=True)
        source_status = [c["meta"] for c in calls]
        warnings = (["实时回放窗口已 stale，分支判断依据为最后保存窗口。"]
                    if any(m.get("status") == "stale" for m in source_status) else [])
        state.update(slots=dict(dt=day, explicit_dt=True, areas=[], metric="charge_load",
                                slot=slot, grid=None, ranking=False, route=branch_name,
                                _last_rows=rows), last_intent="conditional_branch")
        state["turns"] = (state["turns"] + [dict(run_id=run_id, question=q,
                           status="ok", chart_type=chart)])[-20:]
        self.runs[run_id] = {"status": "completed", "events": events}
        return dict(schema_version="chat.v1", run_id=run_id, session_id=session_id,
                    status="ok", answer=answer, conclusion=answer, rows=rows,
                    chart_type=chart, link=link,
                    scope={"dt": day, "district": "上海市", "slot": slot},
                    meta=dict(source="multi", source_mode="conditional_single_branch",
                              status="ok", placeholder=False, read_only=True,
                              sources=source_status, provenance=provenance),
                    source="multi", trace=trace, sql=None,
                    sqls=[call["sql"] for call in calls if call.get("sql")],
                    source_results=[dict(step_id="s1", source="realtime", title="实时缺网率",
                                         answer=f"{live_pct:.2f}%", rows=[{"缺网率(%)": live_pct}])] +
                                   [dict(step_id="s2", source=branch_name, title=title,
                                         answer=branch_answer, rows=rows, chart=chart,
                                         scope={"dt": day, "district": "上海市", "slot": slot})],
                    answer_parts=[dict(step_id="s1", title="实时缺网率",
                                       text=f"{day} slot{slot} 实时缺网率为 {live_pct:.2f}%。"),
                                  dict(step_id="s2", title=title, text=branch_answer)],
                    insights=[], warnings=warnings, clarification=None)

    async def _m05_turn(self, api, run_id, session_id, q, day, slot, state, selected_grid_ids=None):
        realtime = await api.read("heatmap", dt=day, slot=slot, metric="load_ratio",
                                  mode="grid", source="realtime")
        live_points = [p for p in realtime.get("points", [])
                       if p.get("id") and p.get("value") is not None]
        live_points.sort(key=lambda p: (-float(p["value"]), str(p["id"])))
        if selected_grid_ids:
            by_id = {str(p["id"]): p for p in live_points}
            leaders = [by_id[grid_id] for grid_id in selected_grid_ids if grid_id in by_id]
        else:
            leaders = live_points[:3]
        if len(leaders) != 3:
            raise QueryError(f"实时全市负载率仅返回 {len(leaders)} 个有效网格，不能完成前三名比较。", "empty")
        grid_ids = [str(p["id"]) for p in leaders]
        load_data = await api.read("heatmap", dt=day, slot=slot, metric="charge_load",
                                   mode="grid", source="realtime")
        live_loads = {str(p.get("id")): p.get("value") for p in load_data.get("points", [])
                      if p.get("id")}
        history_values = await self.agents["history"].grid_slot_values(api, day, slot, grid_ids)
        rows = []
        for rank, point in enumerate(leaders, 1):
            grid_id = str(point["id"])
            forecast = await api.read(f"forecast/grids/{grid_id}", dt=day)
            pred_point = next((p for p in forecast.get("points", [])
                               if int(p.get("slot", -1)) == int(slot)), None)
            hist_value = history_values.get(grid_id)
            forecast_value = pred_point.get("pred_kw") if pred_point else None
            live_value = live_loads.get(grid_id)
            scored = int((pred_point or {}).get("scored") or 0)
            delta = (float(forecast_value) - float(live_value)
                     if forecast_value is not None and live_value is not None else None)
            ratio = float(point["value"])
            rows.append({"实时负载率排名": rank, "网格": grid_id,
                         "实时负载率(%)": ratio * (100 if ratio <= 1 else 1),
                         "历史负荷(kW)": hist_value, "实时负荷(kW)": live_value,
                         "v5预测(kW)": forecast_value, "官方评分样本数": scored,
                         "预测减实时(kW)": delta, "差值可比": "是" if delta is not None else "否"})
        comparable = [r for r in rows if r["预测减实时(kW)"] is not None]
        maximum = max(comparable, key=lambda r: abs(r["预测减实时(kW)"])) if comparable else None
        def number(value, places=3):
            return f"{float(value):,.{places}f}" if value is not None else "缺测"
        summary = "；".join(
            f"{r['网格']}（实时负载率 {r['实时负载率(%)']:.4f}%，历史 "
            f"{number(r['历史负荷(kW)'])} kW，v5 {number(r['v5预测(kW)'], 6)} kW，"
            f"预测减实时 {number(r['预测减实时(kW)'], 6) if r['预测减实时(kW)'] is not None else '不可比'} kW）"
            for r in rows)
        answer = (f"{day} slot{slot} 全市实时负载率最高的三个网格为：{summary}。"
                  + (f"可比网格中绝对偏差最大的是 {maximum['网格']}，绝对偏差为 {abs(maximum['预测减实时(kW)']):,.6f} kW（预测减实时 {maximum['预测减实时(kW)']:,.6f} kW）。"
                     if maximum else "三个网格均缺少可对齐的实时或预测值，未计算最大偏差。")
                  + "缺失值单列，v5 的官方评分样本标志不影响独立业务差值。")
        status_meta = api.calls[0]["meta"] if api.calls else {}
        warnings = (["实时回放窗口已 stale，排名和读数来自最后保存窗口，不能解释为当前现场值。"]
                    if status_meta.get("status") == "stale" else [])
        provenance = [p for c in api.calls for p in c.get("meta", {}).get("provenance", [])]
        trace = dict(path="实时负载率地图 → 历史同键 SELECT → v5 逐网格读取 → 按日期、slot、grid_id 合并",
                     requests=api.calls, tables=list(dict.fromkeys(p["table"] for p in provenance)),
                     row_count=sum(int(c.get("meta", {}).get("row_count", 0)) for c in api.calls),
                     result_row_count=len(rows), read_only=True)
        meta = dict(source="multi", source_mode="realtime_history_forecast_alignment", status="ok",
                    placeholder=False, sources=[c["meta"] for c in api.calls], provenance=provenance)
        slots = dict(dt=day, explicit_dt=True, areas=[], metric="load_ratio", slot=slot,
                     grid=None, ranking=True, top=3, route="realtime", week=False, statistics=False,
                     _last_rows=rows)
        state.update(slots=slots, last_intent="m05_three_source_alignment")
        state["turns"] = (state["turns"] + [dict(run_id=run_id, question=q,
                           status="ok", chart_type="table")])[-20:]
        self.runs[run_id] = {"status": "completed", "events": []}
        return dict(schema_version="chat.v1", run_id=run_id, session_id=session_id,
                    status="ok", answer=answer, conclusion=answer, rows=rows,
                    chart_type="table", link={"dt": day, "slot": slot, "grid": grid_ids[0]},
                    scope={"dt": day, "district": "上海市", "grid": "、".join(grid_ids), "slot": slot},
                    meta=meta, source="multi", trace=trace, sql=None, sqls=[],
                    insights=[], warnings=warnings, clarification=None)

    async def _live_grid_rank_turn(self, api, run_id, session_id, q, day, slot, state):
        ratios = await api.read("heatmap", dt=day, slot=slot, metric="load_ratio",
                                mode="grid", source="realtime")
        loads = await api.read("heatmap", dt=day, slot=slot, metric="charge_load",
                               mode="grid", source="realtime")
        load_by_id = {str(p.get("id")): p.get("value") for p in loads.get("points", [])
                      if p.get("id")}
        points = [p for p in ratios.get("points", []) if p.get("id") and p.get("value") is not None]
        points.sort(key=lambda p: (-float(p["value"]), str(p["id"])))
        leaders = points[:3]
        if len(leaders) != 3:
            raise QueryError(f"实时全市负载率仅返回 {len(leaders)} 个有效网格，不能完成前三名查询。", "empty")
        rows = []
        for rank, point in enumerate(leaders, 1):
            ratio = float(point["value"])
            rows.append({"实时负载率排名": rank, "网格": str(point["id"]),
                         "实时负载率(%)": ratio * (100 if ratio <= 1 else 1),
                         "实时负荷(kW)": load_by_id.get(str(point["id"]))})
        answer = (f"{day} slot{slot} 全市实时负载率最高的三个网格依次是" + "、".join(
            f"{row['网格']}（{row['实时负载率(%)']:.4f}%，{float(row['实时负荷(kW)']):,.3f} kW）"
            if row["实时负荷(kW)"] is not None else f"{row['网格']}（{row['实时负载率(%)']:.4f}%，负荷缺测）"
            for row in rows) + "。本轮只读取实时排名，尚未查询历史或 v5。")
        status_meta = api.calls[0]["meta"] if api.calls else {}
        warnings = (["实时回放窗口已 stale，排名和读数来自最后保存窗口，不能解释为当前现场值。"]
                    if status_meta.get("status") == "stale" else [])
        provenance = [p for c in api.calls for p in c.get("meta", {}).get("provenance", [])]
        trace = dict(path="实时负载率地图与实时负荷地图 → 按网格负载率排序",
                     requests=api.calls, tables=list(dict.fromkeys(p["table"] for p in provenance)),
                     row_count=sum(int(c.get("meta", {}).get("row_count", 0)) for c in api.calls),
                     result_row_count=len(rows), read_only=True)
        meta = dict(source="realtime", source_mode=status_meta.get("source_mode", "ods_replay"), status=status_meta.get("status", "ok"),
                    placeholder=False, provenance=provenance)
        grid_ids = [row["网格"] for row in rows]
        slots = dict(dt=day, explicit_dt=True, areas=[], confirmed_city=True, metric="load_ratio",
                     slot=slot, grid=None, ranking=True, top=3, route="realtime", week=False,
                     statistics=False, _last_rows=rows)
        state.update(slots=slots, last_intent="live_grid_ratio_rank")
        state["turns"] = (state["turns"] + [dict(run_id=run_id, question=q,
                           status="ok", chart_type="table")])[-20:]
        self.runs[run_id] = {"status": "completed", "events": []}
        return dict(schema_version="chat.v1", run_id=run_id, session_id=session_id,
                    status="ok", answer=answer, conclusion=answer, rows=rows,
                    chart_type="table", link={"dt": day, "slot": slot, "grid": grid_ids[0]},
                    scope={"dt": day, "district": "上海市", "grid": "、".join(grid_ids), "slot": slot},
                    meta=meta, source="realtime", trace=trace, sql=None, sqls=[],
                    insights=[], warnings=warnings, clarification=None)

    async def turn(self, session_id, text, *, scope=None):
        state = self.session(session_id)
        requested = (scope or {}).get("forecast_model")
        if requested is not None and (not isinstance(requested, str) or requested not in versions):
            return dict(status="unsupported", answer="预测版本无效，请重新选择。", rows=[], trace={}, meta={})
        if state.get("forecast_model", "v5") != (requested or "v5"):
            state.update(slots={}, last_intent=None)
            for key in ("last_location", "source_preference", "pending"):
                state.pop(key, None)
        state["forecast_model"] = requested or "v5"
        token = selected.set(requested)
        try:
            result = await self._answer(session_id, text, state, scope=scope)
            if requested:
                trace = result.setdefault("trace", {})
                trace["forecast_model"] = requested
                calls = [c.get("meta", {}) for c in trace.get("requests", []) if isinstance(c, dict)]
                forecasts = [m for m in calls if m.get("model_version") in versions.values()]
                if forecasts:
                    trace["release_id"] = forecasts[-1].get("release_id")
                    trace["model_version"] = versions[requested]
                    if result["status"] == "ok":
                        result.setdefault("insights", []).append(
                            f"预测来源 · {label()} · {trace['release_id']} · 课程回放")
                        if requested == "full82":
                            result["insights"].append("仅使用可用预测，指标按有预测且实测可评分的共同样本计算。")
                if any(m.get("source_mode") == "continuous_demo" for m in calls):
                    trace["realtime_source"] = "continuous_demo"
                    if result["status"] == "ok" and "隔离演示" not in result.get("answer",""):
                        result["answer"] = result["conclusion"] = "隔离演示 · " + result["answer"]
        finally:
            selected.reset(token)
        # Only links issued by a successful turn in this session can be reused.
        if result["status"] == "ok" and (result.get("trace") or {}).get("intent") != "map_followup":
            state.pop("last_location", None)
            link = result.get("link")
            if result.get("run_id") and isinstance(link, dict) and any(link.get(k) for k in ("focus", "street", "grid", "region", "dt")):
                state["last_location"] = dict(link=dict(link), run_id=result["run_id"])
        return result

    def _direct_answer(self, state, run_id, q, start, api, answer, link, rows, scope, intent, **details):
        meta = api.calls[-1]["meta"] if api.calls else {}
        tables = list(dict.fromkeys(p["table"] for p in meta.get("provenance", []) if p.get("table")))
        if intent == "map_followup":
            meta = dict(source="session", source_mode="session_link", placeholder=False, status="ok",
                        provenance=[{"run_id": details["referenced_run_id"]}])
        trace = dict(intent=intent, path="会话定位" if intent == "map_followup" else f"{label()} → 预测归档",
                     definition=api.definition, requests=api.calls, tables=tables, read_only=True,
                     row_count=len(rows), query_ms=round(1000 * (time.perf_counter()-start)), **details)
        state["turns"] = (state["turns"] + [dict(run_id=run_id, question=q, status="ok", chart_type="table")])[-20:]
        state["provenance"] = (state["provenance"] + tables)[-20:]
        self.runs[run_id] = "completed"
        if len(self.runs) > 512:
            self.runs.popitem(last=False)
        return dict(schema_version="chat.v1", run_id=run_id, session_id=state["session_id"], status="ok",
                    answer=answer, conclusion=answer, rows=rows, chart_type="table", link=link, scope=scope,
                    meta=meta, source=meta.get("source", "session"), trace=trace, sql=None,
                    insights=api.insights, warnings=[], clarification=None)

    async def _answer(self, session_id, text, state, *, scope=None):
        start = time.perf_counter()
        run_id = "run_" + uuid.uuid4().hex
        api = Gateway()
        api.allow_model = self.allow_model
        error_code = None
        q = unicodedata.normalize("NFKC", text.strip())
        known = {}
        pending = None
        multi_clauses = []
        scope = dict(scope or {})
        rows, chart, link, slots = [], "table", None, {}
        method, status = "规则", "ok"
        try:
            if not q or "sk-" in q.lower():
                need("请输入业务问题，请勿在对话中输入密钥。")
            async with asyncio.timeout(9):
                # NFKC normalizes full-width Chinese semicolons to ASCII punctuation.
                # Semicolons are valid prose separators for conditional branches.
                if re.search(r"""['"]|(?<![a-z_])(?:select|drop|delete|insert|update|alter|truncate|union|grant)(?![a-z_])""", q, re.I):
                    raise SQLPolicyError("invalid_input", "请只输入中文业务问题，不要输入 SQL 语句或引号。")
                q = apply_supplements(q)
                if selected.get():
                    asks82 = re.search(r"full\s*82|course82|82\s*通道|实验版", q, re.I)
                    asks5 = re.search(r"\bv5\b|v5(?!\d)|正式模型|正式版", q, re.I)
                    if (asks82 and choice() != "full82") or (asks5 and choice() != "v5"):
                        raise QueryError(f"当前大屏选择{label()}，请在预测页切换后再查询其他模型。", "unsupported")
                    if asks82:
                        q = re.sub(r"full\s*82|course82|82\s*通道|实验版", "预测", q, flags=re.I)
                    if (re.search(r"模型版本|预测版本|版本号|预测.{0,6}(哪个|什么|哪一).{0,2}模型",q)
                            and not re.search(r"负荷|车辆|电量|误差|预警|指标|曲线|实测|实时|历史|Hive|HBase|SQL", q, re.I)):
                        contract = await api.read("forecast/release")
                        if contract.get("model_version") != versions[choice()]:
                            raise QueryError("预测发布版本不一致，已停止查询。","unavailable")
                        release = api.calls[-1]["meta"]["release_id"]
                        return self._direct_answer(state, run_id, q, start, api,
                            f"当前预测与问数使用 Swin-MoE {label()}，版本 {versions[choice()]}，发布号 {release}。",
                            None, [{"模型版本": versions[choice()], "发布号": release}], {}, "forecast_version")
                    if choice() == "full82" and re.search(r"实时|最新窗口|历史|Hive|HBase|MySQL", q, re.I) and re.search(r"预测|未来|四步|模型|WAPE|RMSE|MAE", q, re.I):
                        raise QueryError("实验 full82 暂不支持跨来源联合预测，请单独查询预测数据。", "unsupported")
                if re.fullmatch(r"(?:请|帮我|请帮我)?(?:把上(?:一轮|个)结果)?(?:定位|跳转|标注)(?:到|在)?地图(?:上)?[。!?？]*", q):
                    last = state.get("last_location")
                    if not last:
                        raise Missing("location", "要定位到哪里？", "当前会话还没有可定位的查询结果，请先查询一个地区或网格。")
                    link = dict(last["link"])
                    area = link.get("focus") or link.get("region")
                    location = " ".join(x for x in (area, link.get("street"), link.get("grid")) if x) or "上海全市"
                    answer = f"已保留最近一次成功查询的范围，点击定位按钮可在地图查看{location}。"
                    target = dict(dt=link.get("dt"), district=area, grid=link.get("grid"),
                                  street=link.get("street"), slot=link.get("slot"))
                    return self._direct_answer(state, run_id, q, start, api, answer, link,
                                               [{"定位范围": location}], target, "map_followup",
                                               referenced_run_id=last["run_id"])
                request = resolve_outlook(q, state["slots"])
                if request:
                    known = dict(dt=request["dt"], grid=request["grid"], slot=request["slot"],
                                 district="上海市" if request["confirmed_city"] else None)
                    slots = request
                    rows, _, answer, link = await self.agents["forecast"].query(api, q, request)
                    state.update(slots=dict(request, _last_rows=rows), last_intent=request["intent"])
                    state.pop("source_preference", None)
                    return self._direct_answer(state, run_id, q, start, api, answer, link, rows, known,
                                               request["intent"], tool=request["tool"], input_slot=request["slot"],
                                               trial_queue=request["trial_queue"], release_id=api.calls[-1]["meta"]["release_id"])
                q = explicit_followup(q, state["slots"])
                conditional = parse_conditional_request(q)
                if conditional:
                    day, explicit_day = parse_date(q, None)
                    slot = parse_slot(q)
                    if not day or not explicit_day or not slot:
                        need("条件分支查询需要明确日期和一个实时 15 分钟时段。")
                    return await self._conditional_turn(api, run_id, session_id, q,
                                                        conditional, day, slot, state)
                previous_areas = state["slots"].get("areas", [])
                entity_reference = re.search(r"它|其中|这两者|这两个", q)
                named_previous = [area for area in previous_areas if area in q]
                if entity_reference and len(previous_areas) == 2 and not named_previous:
                    raise Missing("district", "你说的对象对应浦东新区和杨浦区，要查哪一个？",
                                  "上一轮有两个区域，系统不会替你选其中一个。已保留上一轮日期和当前指标。",
                                  previous_areas, "请选择浦东新区或杨浦区",
                                  {"dt": state["slots"].get("dt") or
                                   (state["slots"].get("followup_dt") if state["slots"].get("followup_explicit_dt") else None)})
                # Query scope must be stated by the user or explicitly inherited
                # through a follow-up reference. Dashboard filters are not scope.
                q = apply_dashboard_defaults(q, scope)
                paired_grid_ids = re.findall(r"(?<![0-9_])(\d+_\d+)(?![0-9_])", q)
                paired_quality = (len(paired_grid_ids) == 2 and
                                  re.search(r"没上报|缺报|未上报", q) and
                                  re.search(r"报了零|报零|实报零|负荷为零", q))
                m01_bundle = (re.search(r"分三次查", q) and "桩数" in q and
                              "日充电量" in q and re.search(r"负荷最高的三个时段", q))
                m05_shape = m05_intent(q)
                m05_bundle = m05_shape["bundle"]
                district_piles_and_energy_peak = request_pile_compare_energy_peak(q)
                total_plus_rank = request_total_plus_rank(q)
                multi_clauses = independent_query_clauses(q)
                live_grid_rank = m05_shape["rank"] and not m05_bundle
                m05_followup = m05_followup_intent(q, state.get("last_intent"))
                if paired_quality:
                    known = require_scope(q)
                    special_day = known.get("dt")
                elif m05_bundle:
                    known = require_scope(q)
                    special_day = known.get("dt")
                elif live_grid_rank:
                    known = require_scope(q)
                    special_day = known.get("dt")
                elif m05_followup:
                    special_day = state["slots"].get("dt")
                    known = {"dt": special_day, "district": "上海市" if state["slots"].get("confirmed_city") else None}
                elif district_piles_and_energy_peak:
                    compound_facts = ground(q, scope, state["slots"])
                    special_day = compound_facts.dates[0]
                    known = {"district": "、".join(compound_facts.areas),
                             "date_range": compound_facts.date_range}
                elif total_plus_rank:
                    compound_facts = ground(q, scope, state["slots"])
                    special_day = compound_facts.dates[0]
                    known = {"dt": special_day if compound_facts.explicit else None,
                             "district": "上海市"}
                elif m01_bundle:
                    special_day, _ = parse_date(q, None)
                    if not special_day:
                        require_scope("日充电量")
                    if not re.search(r"全市|全上海|上海市?", q):
                        require_scope(f"{special_day} 日充电量")
                    known = {"dt": special_day, "district": "上海市"}
                if paired_quality:
                    special_slot = parse_slot(q)
                    if not special_slot:
                        need("请指定一个 15 分钟时段。")
                    known = {"dt": special_day, "district": None}
                elif m01_bundle:
                    known = {"dt": special_day, "district": "上海市"}
                elif not (m01_bundle or m05_bundle or live_grid_rank or m05_followup or district_piles_and_energy_peak or total_plus_rank or multi_clauses) and not re.search(r"hive|hbase", q, re.I):
                    known = require_scope(q)
                if multi_clauses and not (district_piles_and_energy_peak or total_plus_rank):
                    for clause in multi_clauses:
                        require_scope(clause)
                q = re.sub("容量加权|按总容量","",q) if "负载率" in q else q
                if m05_bundle:
                    if known.get("district") != "上海市":
                        need("M05 需要明确查询全市网格，请补充“全市”。")
                    special_slot = parse_slot(q)
                    if not special_day or not special_slot:
                        need("M05 需要明确日期和一个 15 分钟时段。")
                    return await self._m05_turn(api, run_id, session_id, q,
                                                special_day, special_slot, state)
                if m05_followup:
                    previous_slot = state["slots"].get("slot")
                    special_slot = parse_slot(q) or previous_slot
                    grid_ids = [str(row["网格"]) for row in state["slots"].get("_last_rows", [])]
                    special_day = parse_date(q, special_day)[0]
                    if not special_day or not special_slot or len(grid_ids) != 3:
                        need("没有找到上一轮的三个实时网格、日期或时段，请重新查询实时榜单。")
                    return await self._m05_turn(api, run_id, session_id, q, special_day,
                                                special_slot, state, selected_grid_ids=grid_ids)
                if live_grid_rank:
                    if known.get("district") != "上海市":
                        need("实时网格前三名需要明确查询全市，请补充“全市”。")
                    special_slot = parse_slot(q)
                    if not special_day or not special_slot:
                        need("实时网格负载率排名需要明确日期和一个 15 分钟时段。")
                    return await self._live_grid_rank_turn(api, run_id, session_id, q,
                                                           special_day, special_slot, state)
                if multi_clauses and not (district_piles_and_energy_peak or total_plus_rank):
                    return await self._independent_turn(api, run_id, session_id, q, multi_clauses, state)
                cluster_result = await self._cluster_turn(q, scope, state)
                if cluster_result is not None:
                    cluster_result.update(schema_version="chat.v1", run_id=run_id, session_id=session_id,
                                          status=cluster_result.get("status", "ok"))
                    state["turns"] = (state["turns"] + [dict(run_id=run_id, question=q, status=cluster_result.get("status", "ok"),
                                                               chart_type=cluster_result["chart_type"])])[-20:]
                    self.runs[run_id] = {"status": "completed" if cluster_result["status"] == "ok" else cluster_result["status"],
                                         "events": cluster_result.get("trace", {}).get("events", [])}
                    if len(self.runs) > 512:
                        self.runs.popitem(last=False)
                    if cluster_result["status"] == "clarify":
                        cluster_result["clarification"] = clarification_for(q, cluster_result["answer"], state, scope)
                    return cluster_result
                if paired_quality:
                    rows, answer = await self.agents["history"].compare_grid_quality(
                        api, special_day, special_slot, paired_grid_ids)
                    chart = "table"
                    slots = dict(dt=special_day, explicit_dt=True, metric="charge_load",
                                 areas=[], grid=None, slot=special_slot, ranking=False,
                                 week=False, statistics=False, _last_rows=rows)
                    state.update(slots=slots, last_intent="grid_quality_comparison")
                    state["turns"] = (state["turns"] + [dict(run_id=run_id, question=q,
                                       status="ok", chart_type=chart)])[-20:]
                    meta = api.calls[-1]["meta"]
                    trace = dict(initial_scope=known, path="规则 → 双网格质量对比 SELECT → MySQL",
                                 requests=api.calls, tables=["ads_grid_15min"], row_count=len(rows),
                                 query_ms=round(1000 * (time.perf_counter() - start)), read_only=True)
                    self.runs[run_id] = {"status": "completed", "events": []}
                    return dict(schema_version="chat.v1", run_id=run_id, session_id=session_id,
                                status="ok", answer=answer, conclusion=answer, rows=rows,
                                chart_type=chart, link={"dt": special_day, "slot": special_slot},
                                scope={"dt": special_day, "district": None, "grid": "、".join(paired_grid_ids),
                                       "slot": special_slot}, meta=meta, source="mysql", trace=trace,
                                sql=api.sql, insights=[], warnings=[])
                if m01_bundle:
                    records, parts, sqls = await self.agents["history"].m01_three_objectives(api, special_day)
                    rows = [{"查询项": item["title"], "结果": item["answer"]} for item in records]
                    answer = "\n".join(part["text"] for part in parts)
                    state.update(slots=dict(dt=special_day, explicit_dt=True, areas=[], metric="pile_count",
                                            slot=0, grid=None, ranking=False, week=False, statistics=False,
                                            _last_rows=rows), last_intent="m01_three_objectives")
                    state["turns"] = (state["turns"] + [dict(run_id=run_id, question=q,
                                       status="ok", chart_type="table")])[-20:]
                    provenance = [p for call in api.calls for p in call["meta"].get("provenance", [])]
                    meta = dict(source="mysql", source_mode="historical_ads", status="ok", placeholder=False,
                                read_only=True, row_count=sum(r["meta"]["row_count"] for r in api.calls),
                                provenance=provenance)
                    trace = dict(initial_scope=known, path="规则 → 三条独立只读 SELECT → 分项合并",
                                 requests=api.calls, tables=list(dict.fromkeys(p["table"] for p in provenance)),
                                 row_count=meta["row_count"], result_row_count=len(rows),
                                 query_ms=round(1000 * (time.perf_counter() - start)), read_only=True,
                                 sqls=sqls, events=[{"type":"plan.step.completed", "step_id":f"s{i}",
                                                     "rows":len(records[i-1]["rows"])} for i in range(1,4)])
                    self.runs[run_id] = {"status": "completed", "events": trace["events"]}
                    return dict(schema_version="chat.v1", run_id=run_id, session_id=session_id,
                                status="ok", answer=answer, conclusion=answer, rows=rows,
                                chart_type="table", answer_parts=parts, source_results=records,
                                result_step_id=None, link=None, scope={"dt": special_day, "district":"上海市"},
                                meta=meta, source="mysql", trace=trace, sql=None, sqls=sqls,
                                insights=[], warnings=[])
                grid_pair = re.search(r"(?<![0-9_])(\d+_\d+)(?![0-9_])", q)
                time_pair = parse_slot(q)
                if (grid_pair and time_pair and re.search(r"实时", q) and
                        re.search(r"预测减实时|预测与实时|预测.*减.*实时", q)):
                    grid, slot, day = grid_pair[1], time_pair, known.get("dt")
                    realtime = await api.read("heatmap", dt=day, slot=slot, metric="charge_load",
                                              mode="grid", source="realtime")
                    real_point = next((p for p in realtime.get("points", []) if p.get("id") == grid), None)
                    if not real_point:
                        raise QueryError("实时地图没有返回指定网格，无法进行同键对齐。", "empty")
                    forecast = await api.read(f"forecast/grids/{grid}", dt=day)
                    pred_point = next((p for p in forecast.get("points", []) if p.get("slot") == slot), None)
                    if not pred_point:
                        raise QueryError("v5 归档没有返回指定网格和时段。", "empty")
                    real_value, pred_value = real_point.get("value"), pred_point.get("pred_kw")
                    scored = int(pred_point.get("scored") or 0)
                    realtime_status = api.calls[0]["meta"].get("status")
                    if real_value is None or pred_value is None:
                        raise QueryError("实时或预测值缺测，不能计算业务差值。", "empty")
                    delta = float(pred_value) - float(real_value)
                    rows = [{"网格": grid, "slot": slot, "实时负荷(kW)": real_value,
                             "v5预测(kW)": pred_value, "官方评分样本数": scored,
                             "官方评估纳入": "是" if scored else "否",
                             "预测减实时(kW)": delta}]
                    realtime_label = "最后已保存的实时回放值" if realtime_status == "stale" else "实时负荷"
                    answer = (f"{day} 网格 {grid} slot{slot}：{realtime_label} {float(real_value):,.6g} kW，"
                              f"v5 预测 {float(pred_value):,.12g} kW。该点官方评分样本数为 {scored}，"
                              f"{ '纳入' if scored else '不纳入' }官方误差统计；独立业务差值（预测−实时）为 {delta:,.12g} kW。")
                    warnings = (["实时回放窗口已 stale，实时读数为最后保存值，不能解释为当前现场读数。"]
                                if realtime_status == "stale" else [])
                    state["turns"] = (state["turns"] + [dict(run_id=run_id, question=q,
                                       status="ok", chart_type="table")])[-20:]
                    provenance = [p for c in api.calls for p in c.get("meta", {}).get("provenance", [])]
                    trace = dict(initial_scope=known, path="实时地图 GET → v5 单网格 GET → 按日期、网格、slot 对齐",
                                 requests=api.calls, tables=list(dict.fromkeys(p["table"] for p in provenance)),
                                 row_count=sum(int(c.get("meta", {}).get("row_count", 0)) for c in api.calls),
                                 result_row_count=1, read_only=True)
                    meta = dict(source="multi", source_mode="realtime_forecast_alignment", status="ok",
                                placeholder=False, sources=[c["meta"] for c in api.calls],
                                provenance=provenance)
                    self.runs[run_id] = {"status": "completed", "events": []}
                    link = {"dt": day, "grid": grid, "slot": slot}
                    return dict(schema_version="chat.v1", run_id=run_id, session_id=session_id,
                                status="ok", answer=answer, conclusion=answer, rows=rows,
                                chart_type="table", link=link,
                                scope={"dt": day, "grid": grid, "slot": slot}, meta=meta,
                                source="multi", trace=trace, sql=None, sqls=[], insights=[], warnings=warnings,
                                source_results=[{"source": "realtime", "row": real_point},
                                                {"source": "forecast", "row": pred_point}])
                interval_match = re.search(
                    r"(?<!\d)(\d{1,2}):(\d{2})\s*(?:到|至|~|～|-)\s*(\d{1,2}):(\d{2})", q)
                if re.search(r"不含结束点|半开区间", q) and "充电量" in q:
                    if not interval_match:
                        need("请写明起止时间，例如 17:45到18:15，并说明是否包含结束点。")
                    sh, sm, eh, em = (int(v) for v in interval_match.groups())
                    if max(sh, eh) > 23 or max(sm, em) > 59 or sm % 15 or em % 15:
                        need("区间端点须是 00:00 至 23:45 之间的 15 分钟边界。")
                    first_minute, end_minute = sh * 60 + sm, eh * 60 + em
                    if not 0 <= first_minute < end_minute <= 24 * 60:
                        need("结束时间必须晚于开始时间，且区间不能跨越课程日。")
                    first_slot, end_slot = first_minute // 15 + 1, end_minute // 15 + 1
                    rows, chart, answer, link = await self.agents["history"].interval_energy(
                        api, known["dt"], first_slot, end_slot)
                    slots = dict(dt=known["dt"], explicit_dt=True, areas=[], metric="energy_kwh",
                                 slot=first_slot, grid=None, street=None, route="history",
                                 intent="interval_energy", threshold=None, top=0, capped=False,
                                 ranking=False, week=False, statistics=False, _last_rows=rows)
                    state.update(slots=slots, last_intent="interval_energy")
                    state["turns"] = (state["turns"] + [dict(run_id=run_id, question=q,
                                       status="ok", chart_type=chart)])[-20:]
                    tables = list(dict.fromkeys(p["table"] for c in api.calls
                                                for p in c.get("meta", {}).get("provenance", [])))
                    trace = dict(initial_scope=known, path="规则 → 单条受控区间积分 SELECT → MySQL",
                                 requests=api.calls, tables=tables,
                                 row_count=sum(int(c.get("meta", {}).get("row_count", 0)) for c in api.calls),
                                 result_row_count=len(rows),
                                 query_ms=round(1000 * (time.perf_counter() - start)),
                                 sql_template=api.template, policy="sqlglot/mysql", read_only=True)
                    self.runs[run_id] = {"status": "completed", "events": []}
                    return dict(schema_version="chat.v1", run_id=run_id, session_id=session_id,
                                status="ok", answer=answer, conclusion=answer, rows=rows,
                                chart_type=chart, link=link, scope={"dt": known["dt"],
                                "district": "上海市", "slot": first_slot}, meta=api.calls[-1]["meta"],
                                source="mysql", trace=trace, sql=api.sql, insights=[], warnings=[])
                if requires_plan(q):
                    facts = ground(q, scope, state["slots"])
                    planned = await self.executor.run(q, facts, allow_model=self.allow_model)
                    rows, chart = planned.get("rows", []), planned.get("chart", "table")
                    answer, link = planned.get("answer", ""), planned.get("link")
                    calls = planned.get("calls", [])
                    api.calls.extend(calls)
                    api.sql = planned.get("sql")
                    slots = dict(dt=facts.dates[0], explicit_dt=facts.explicit, areas=facts.areas,
                                 metric=facts.metrics[0] if facts.metrics else "charge_load",
                                 slot=facts.slots[0] if facts.slots else 0, street=facts.street,
                                 street_id=STREETS[facts.street].code if facts.street in STREETS else None,
                                 grid=facts.grid, route="history", intent="plan", threshold=facts.threshold,
                                 top=facts.top, capped=facts.capped, ranking=False, week=False, statistics=False)
                    if planned.get("resolved"):
                        slots = planned["resolved"]
                    state.update(slots=slots, last_intent="plan", last_plan=planned["planning"])
                    state.pop("source_preference", None)
                    state["turns"] = (state["turns"] + [dict(run_id=run_id, question=q,
                                       status="ok", chart_type=chart)])[-20:]
                    if len(self.runs) >= 512:
                        self.runs.popitem(last=False)
                    tables = list(dict.fromkeys(p["table"] for c in calls for p in c.get("meta", {}).get("provenance", []) if p.get("table")))
                    initial = dict(known)
                    if len(facts.dates) > 1:
                        initial["dates"] = facts.dates
                    trace = dict(initial_scope=initial, path=planned["planning"]["method"] + " → 多步子 Agent → 确定性合并",
                                 requests=calls, tables=tables, row_count=len(rows),
                                 query_ms=planned.get("duration_ms", 0), plan=planned["planning"],
                                 events=planned.get("events", []))
                    sqls = planned.get("sqls", [])
                    if sqls:
                        trace.update(sqls=sqls, read_only=True, policy="sqlglot/mysql")
                    meta = planned.get("meta", {})
                    warnings = ["课程回放已断流，仅显示最后保存的窗口。"] if meta.get("status") == "stale" else []
                    if facts.capped:
                        warnings.append("排名最多返回前 20 项。")
                    self.runs[run_id] = {"status": "completed", "events": planned.get("events", [])}
                    result_scope = dict(dt=slots.get("dt") or known.get("dt"), district="、".join(slots.get("areas", [])) or known.get("district"),
                                        grid=slots.get("grid"), slot=slots.get("slot"), street=slots.get("street"),
                                        street_id=slots.get("street_id"))
                    if facts.date_range:
                        result_scope["date_range"] = facts.date_range
                    if len(facts.dates) > 1:
                        result_scope.update(dates=facts.dates, dt=None)
                        state["slots"] = dict(slots, dt=None, explicit_dt=False)
                    return dict(schema_version="chat.v1", run_id=run_id, session_id=session_id, status="ok",
                                answer=answer, conclusion=answer, rows=rows, chart_type=chart, link=link,
                                scope=result_scope, meta=meta, source=meta.get("source"), trace=trace,
                                sql=api.sql, sqls=sqls, warnings=warnings,
                                answer_parts=planned.get("answer_parts", []), insights=planned.get("insights", []),
                                result_step_id=planned.get("result_step_id"), source_results=planned.get("source_results", []))
                if re.search(r"mysql|实时|预测", q, re.I):
                    state.pop("source_preference", None)
                slots = resolve(q, scope, state["slots"])
                route = slots["route"]
                slots["confirmed_city"] = known.get("district") == "上海市"
                if route == "history" and not slots["metric"]:
                    need("请指定历史指标。")
                if slots["metric"] and slots["metric"] not in METRICS:
                    need("当前不支持该指标。")
                rows, chart, answer, link = await self.agents[route].query(api, q, slots)
                if route == "history" and slots.get("metric") in STATIC_ARCHIVE_METRICS and not slots.get("week"):
                    # The registered pile archive is shared across daily partitions.
                    # Hide the storage partition date from the user-facing scope.
                    # Retain only a date explicitly provided by the user for a later
                    # referential follow-up such as "它的日充电量呢？".
                    if slots.get("explicit_dt") and slots.get("dt"):
                        slots["followup_dt"] = slots["dt"]
                        slots["followup_explicit_dt"] = True
                    slots.update(dt=None, explicit_dt=False)
                    known.pop("dt", None)
                if route == "realtime":
                    slots.update(dt=link["dt"], slot=link["slot"])
                slots["_last_rows"] = rows
                state.update(slots=slots, last_intent=slots["intent"])
        except Missing as exc:
            status, answer, pending, known = "clarify", str(exc), exc.card, exc.known
        except SQLPolicyError as exc:
            error_code = exc.code
            status, answer = "rejected", "SQL 校验未通过：" + exc.message
        except ClusterEmpty as exc:
            status, answer = "empty", str(exc)
        except ClusterUnavailable as exc:
            status, answer = "unavailable", str(exc)
        except QueryError as exc:
            status, answer = exc.status, str(exc)
        except (httpx.TimeoutException, TimeoutError):
            status, answer = "unavailable", "查询超时，请缩小范围。"
        except (httpx.HTTPError, ValueError, TypeError, AttributeError, KeyError, IndexError):
            status = "unavailable"
            answer = ("历史数据字段或查询范围异常，请核对表结构。"
                      if slots.get("route") == "history" else "数据网关不可用或数据格式异常，请检查 8320 服务。")
        meta = api.calls[-1]["meta"] if api.calls else {}
        tables = list(dict.fromkeys(p["table"] for p in meta.get("provenance", []) if "table" in p))
        trace = dict(path=method + " → " + slots.get("route", status), requests=api.calls,
                     tables=tables, row_count=len(rows), query_ms=round(1000 * (time.perf_counter() - start)))
        if multi_clauses:
            trace["subquestions"] = list(multi_clauses)
        if re.search(r"hive", q, re.I):
            trace.update(source="hive", transport="hiveserver2-thrift", read_only=True,
                         cluster_status=status, database="cpw_agent_ads")
            meta = {"source": "hive", "source_mode": "hive_server2", "status": status,
                    "placeholder": False, "provenance": []}
        elif re.search(r"hbase", q, re.I):
            trace.update(source="hbase", transport="hbase-rest", read_only=True,
                         cluster_status=status)
            meta = {"source": "hbase", "source_mode": "hbase_rest", "status": status,
                    "placeholder": False, "provenance": []}
        if error_code:
            trace["error_code"] = error_code
        if api.sql:
            method = api.generation or method
            trace.update(path=method + " → 参数化 SQL → MySQL", sql_template=api.template,
                         policy="sqlglot/mysql", db_ms=meta["query_ms"], read_only=True)
        if slots:
            trace["intent"] = slots["intent"]
            trace["metric"] = slots["metric"]
            trace["threshold"] = slots["threshold"]
            if slots["route"] == "forecast":
                trace["definition"] = f"{label()} 课程预测回放，四步查询的 slot 为最后输入时段，其余按目标时段"
            elif slots["route"] == "realtime":
                trace["definition"] = "课程回放最后窗口，网侧均值和同窗口离线聚合对账"
            elif slots["metric"] in METRICS:
                trace["definition"] = METRICS[slots["metric"]].definition
        if api.definition:
            trace["definition"] = api.definition
        if api.degraded and status == "ok":
            answer += "（未使用模型，按规则生成）"
        state["turns"] = (state["turns"] + [dict(run_id=run_id, question=q if "sk-" not in q.lower() else "",
                                                 status=status, chart_type=chart)])[-20:]
        state["provenance"] = (state["provenance"] + tables)[-20:]
        result_scope = dict(dt=slots.get("dt") or known.get("dt"), district="、".join(slots.get("areas", [])) or known.get("district"),
                            grid=slots.get("grid"), slot=slots.get("slot"),
                            street=slots.get("street"), street_id=slots.get("street_id"))
        if known.get("date_range"):
            result_scope["date_range"] = known["date_range"]
        if rows and "dt" in rows[0]:
            result_scope["date_range"] = [rows[0]["dt"], rows[-1]["dt"]]
            trace["partitions"] = list(dict.fromkeys(p["dt"].replace("-", "") for p in rows))
        insights = list(api.insights)
        if rows and slots.get("week") and slots.get("ranking"):
            trace["daily_rank"] = dict(top=slots["top"], days=len(trace["partitions"]),
                                       read_rows=meta["row_count"], returned_rows=len(rows))
            trace["daily_rank"]["order"] = "按日期分组，指标降序，数值相同时按区名升序"
        if rows and slots.get("metric") in STATIC_ARCHIVE_METRICS and slots.get("route") == "history":
            insights.append(METRICS[slots["metric"]].definition)
        warnings = []
        if meta.get("status") == "stale":
            warnings.append("课程回放已断流，仅显示最后保存的窗口。")
        if slots.get("capped"):
            warnings.append("排名最多返回前 20 项。")
        if status == "clarify":
            result_scope.update(known)
        clarification = pending or (clarification_for(q, answer, state, scope) if status == "clarify" else None)
        if clarification:
            # Never keep offering an option that failed to resolve its own field.
            field = clarification["missing"][0]
            replies = re.findall(r"[,，]\s*补充条件[:：]补充字段[:：]([a-z_]+)[,，]([^,，]*)", text)
            if replies and replies[-1][0] == field:
                value = replies[-1][1].strip()
                if any(value == opt["value"] for opt in clarification.get("options", [])):
                    status, clarification = "unavailable", None
                    answer = "已收到所选条件，但当前查询无法按这个组合执行。请重新说明问题或拆开查询。"
                else:
                    clarification["detail"] = "上次补充仍无法确定该条件。" + clarification["detail"]
            if clarification:
                answer = clarification["question"]
        state["turns"][-1]["status"] = status
        self.runs[run_id] = "completed" if status == "ok" else status
        if len(self.runs) > 512:
            self.runs.popitem(last=False)
        return dict(schema_version="chat.v1", run_id=run_id, session_id=session_id, status=status,
                    answer=answer, conclusion=answer, rows=rows, chart_type=chart, link=link,
                    scope=result_scope, meta=meta, source=meta.get("source"), trace=trace, sql=api.sql,
                    insights=insights, warnings=warnings, clarification=clarification)
