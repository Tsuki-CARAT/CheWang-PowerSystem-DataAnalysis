<script setup>
import { ref, computed, nextTick, onMounted, onBeforeUnmount, watch, unref } from "vue";
import {
  Trash2,
  PanelRightOpen,
  PanelRightClose,
  Maximize2,
  Minimize2,
  ArrowLeft,
  ArrowUp,
  Star,
  MapPin,
  Sparkles,
  ChartColumn,
  Database,
  PanelLeft,
  Plus,
  Search,
  MessageSquare,
  History,
  Check,
  Table2,
  ChevronDown,
  Copy,
  CalendarDays,
  MessagesSquare,
  ArrowUpRight,
  X,
  LoaderCircle,
  RotateCcw,
} from "lucide-vue-next";
import AnswerTable from "./AnswerTable.vue";
import { describe, resultMarker } from "./answerData.js";
import AnswerParts from "./AnswerParts.vue";
import Plot from "./Plot.vue";
import { api, fmt } from "./api";
import { readTurns, groupTurns, groupDate } from "./conversations";
import "./chat.css";
const p = defineProps(["context"]);
const emit = defineEmits(["back", "locate"]);
const uid = () =>
  crypto.randomUUID?.() ||
  Date.now().toString(36) +
    "-" +
    Array.from(crypto.getRandomValues(new Uint32Array(2))).join("-");
function hydrateClarificationStates(items) {
  const list = Array.isArray(items) ? items : [];
  for (const turn of list) {
    if (turn.status !== "clarify") continue;
    const child = list.some(
      (candidate) =>
        candidate !== turn &&
        candidate.thread === turn.thread &&
        (candidate.created || 0) > (turn.created || 0) &&
        (String(candidate.request || "").startsWith(`${turn.q}，补充条件：`) ||
          String(candidate.q || "").startsWith("补充条件：")),
    );
    if (child) turn.clarificationState = "resolved";
    else if (turn.clarificationState) continue;
    else if (turn.clarificationCancelled) turn.clarificationState = "cancelled";
    else if (turn.clarificationSkipped) turn.clarificationState = "skipped";
    else turn.clarificationState = "pending";
  }
  return list;
}
const turns = ref(hydrateClarificationStates(readTurns(localStorage)));
const currentId = ref(
  sessionStorage.cpwActiveTurn ?? turns.value.at(-1)?.turnId ?? "",
);
if (currentId.value && !turns.value.some((t) => t.turnId === currentId.value))
  currentId.value = turns.value.at(-1)?.turnId || "";
const selected = computed(() =>
  turns.value.find((t) => t.turnId === currentId.value),
);
const thread = ref(selected.value?.thread || uid());
const feed = ref(),
  input = ref(),
  clarificationInput = ref(),
  clarificationPencil = ref(),
  result = ref();
const question = ref(""),
  search = ref(""),
  only = ref(false),
  table = ref(false),
  copied = ref(false),
  storageError = ref(false);
const busy = ref(false);
const showProcess = ref(false);
const clarificationDraft = ref("");
const clarificationWriting = ref(false);
const removeTarget = ref(null),
  confirmDialog = ref();
const panel = ref(localStorage.cpwHideResult === "1" ? "hidden" : "split");
const workarea = ref(),
  dragging = ref(false);
const clampSize = (n) => Math.min(68, Math.max(32, n));
const width = ref(clampSize(Number(localStorage.cpwResultWidth) || 49));
function changePanel(next) {
  panel.value = next;
  localStorage.cpwHideResult = next === "hidden" ? "1" : "0";
  nextTick(() => {
    if (next === "full" || (window.innerWidth <= 760 && next === "split"))
      result.value?.scrollIntoView({ block: "start" });
    if (next !== "full" && window.innerWidth <= 760 && next === "hidden")
      window.scrollTo(0, 0);
  });
}
function escape() {
  if (confirmDialog.value?.open) return;
  if (panel.value === "full") changePanel("split");
  else closed.value = true;
}
function startResize(e) {
  if (e.button !== 0) return;
  e.currentTarget.setPointerCapture(e.pointerId);
  dragging.value = true;
}
function resize(e) {
  if (!dragging.value) return;
  const rect = workarea.value.getBoundingClientRect();
  width.value = clampSize(
    Math.round(((rect.right - e.clientX - 7) / rect.width) * 100),
  );
}
function storeWidth() {
  dragging.value = false;
  localStorage.cpwResultWidth = String(width.value);
}
function adjustWidth(n) {
  width.value = clampSize(n);
  storeWidth();
}
function confirmRemoval(group) {
  removeTarget.value = group;
  confirmDialog.value.showModal();
}
function removeThread() {
  const group = removeTarget.value;
  if (!group || group.turns.some((t) => t.pending)) return;
  const previous = turns.value;
  turns.value = turns.value.filter((t) => t.thread !== group.id);
  save();
  if (storageError.value) {
    turns.value = previous;
    return;
  }
  sessionStorage.removeItem("cpwSession:" + group.id);
  if (thread.value === group.id) {
    choose(groups.value[0]?.matches.at(-1) || null);
  }
  drafts.delete(group.id);
  confirmDialog.value.close();
}
const closed = ref(window.innerWidth < 1000);
const groups = computed(() =>
  groupTurns(turns.value, search.value, only.value),
);
const conversation = computed(() =>
  turns.value.filter((t) => t.thread === thread.value),
);
const displayData = computed(() => activeResult.value?.rows?.length ? describe(activeResult.value) : null);
const plotTitle = computed(() => displayData.value?.columns.at(-1)?.title);
const marker = computed(() => resultMarker(activeResult.value));
const scope = computed(() => {
  const t = selected.value;
  if (!t) return {};
  const saved = activeResult.value?.scope || t.scope || { dt: t.link?.dt || "历史记录" };
  if (!t.trace?.path?.includes("本地规则查询")) return saved;
  const regions = (t.trace.params || []).filter(
    (v) => typeof v === "string" && v.endsWith("区"),
  );
  return {
    dt: t.rows?.[0]?.dt ? "全部日期" : saved.dt,
    district: regions.join("、"),
  };
});
const initialScope = computed(() => selected.value?.trace?.initial_scope || selected.value?.scope || scope.value);
function scopeText(s) {
  if (!s) return "";
  return [
    s.date_range?.join(" 至 ") || s.dates?.join("、") || s.dt,
    s.district, s.street, s.grid,
    s.slot ? "第 " + s.slot + " 时段" : "",
  ].filter(Boolean).join(" · ");
}
function stepName(step) {
  if (step.label) return step.label;
  const labels = {
    summarize: "汇总各项结果", compare: "对比查询结果", peak: "提取负荷峰值",
    reconcile: "核对同一窗口的实时与离线数据", merge: "合并各来源结果",
    district_rank: "全市区排名", street_rank: "街镇排名",
  };
  return labels[step.tool] || sourceName(step.agent) + "查询";
}
function eventName(event) {
  const phase = event.type.split(".").at(-1);
  return {started:"开始", completed:"完成", failed:"失败"}[phase] || event.type;
}
function stepNumber(t, id) {
  const i = t.trace?.plan?.steps?.findIndex(step => step.id === id);
  return i >= 0 ? i + 1 : id;
}
function inputQuestion(t) {
  return String(t.request || t.q || "").split(/[,，]补充条件[:：]/)[0];
}
let disposed = false;
onBeforeUnmount(() => {
  disposed = true;
});

const examples = [
  { type: "日期分析", question: "哪一天的电量最高" },
  { type: "街道排名", question: "日充电量最高的 10 个街道" },
  {
    type: "复合查询",
    question: "查上海市总共有多少根充电桩和充电桩数量最多的 5 个区",
  },
  {
    type: "复合查询",
    question: "查杨浦区的平均负载率是多少和杨浦区全天充电负荷曲线",
  },
  {
    type: "依赖查询",
    question:
      "查桩最多的区，再单独查这个区9月7号电量前三的街镇，最后单独查第一名街镇的96点负荷和峰值",
  },
  {
    type: "跨源查询",
    question:
      "用 Hive 先找9月7日电量第一的街镇，再用 HBase 查它当天96点负荷。用曲线反算日电量，跟 Hive 比差多少？",
  },
  {
    type: "三源联合",
    question:
      "9月7日找实时 slot73 负载率最高的3格。分别查同格同段历史和预测，按预测减实测列偏差，指出绝对偏差最大的格。",
  },
  {
    type: "条件分支",
    question:
      "先查9月7日实时slot73的缺网率。如果超过10%，再查同一窗口历史缺报格数和有桩格数；否则查预测负荷。",
  },
  {
    type: "联合问答",
    question:
      "9月7日同一问题里查 MySQL 桩总数、Hive 区榜前五、HBase 桃浦镇曲线、实时最新告警、预测模型版本。",
  },
  { type: "多轮对话", question: "浦东新区和杨浦区的桩数" },
];
const simple = computed(() =>
  ["single", "card"].includes(activeResult.value?.chart_type),
);
const stats = computed(() => {
  const a = selected.value;
  if (!a) return "";
  if (a.status === "clarify") return "等待补充";
  if (a.status === "unsupported") return "缺少该口径的数据";
  return [
    showProcess.value ? a.trace?.plan?.method || a.trace?.path || a.path : "",
    stepResults.value ? sourceResults.value.length + " 次查询" :
      a.rows?.length != null ? a.rows.length + " 行" : "",
    (a.trace?.query_ms ?? a.trace?.duration_ms) != null
      ? (a.trace.query_ms ?? a.trace.duration_ms) + " ms"
      : "",
  ]
    .filter(Boolean)
    .join("  ·  ");
});
const sourceResults = computed(() =>
  Array.isArray(selected.value?.source_results)
    ? selected.value.source_results.filter((item) => item && item.source)
    : [],
);
const stepResults = computed(() => sourceResults.value.some(item => item.step_id && item.title));
const dailyBoards = computed(() => {
  const turn = selected.value;
  if (!turn?.trace?.daily_rank) return [];
  const groups = new Map();
  for (const { dt, 名次, ...entry } of turn.rows) {
    if (!groups.has(dt)) groups.set(dt, []);
    groups.get(dt).push(entry);
  }
  return Array.from(groups, ([dt, rows]) => ({
    step_id: dt, title: dt.slice(5), scope: {dt, district: turn.scope.district},
    chart_type: "bar_horizontal", rows, meta: turn.meta, source: turn.source,
    schema_version: turn.schema_version, conclusion: turn.conclusion,
    link: Object.hasOwn(rows[0], "正常桩数") ? null :
      { dt, focus: rows[0].xzq_name, metric: Object.hasOwn(rows[0], "kWh") ? "energy_kwh" : "pile_cnt" },
  }));
});
const activeStepId = ref("");
const activeResult = computed(() => {
  const t = selected.value;
  if (dailyBoards.value.length)
    return dailyBoards.value.find(d => d.step_id === activeStepId.value) || t;
  if (!stepResults.value) return t;
  const id = activeStepId.value || t.result_step_id;
  return sourceResults.value.find(s => s.step_id === id) || t;
});
function showStep(item) {
  activeStepId.value = item?.step_id || "";
  table.value = activeResult.value?.chart_type === "table";
}
const sourceName = (name) =>
  ({
    hive: "Hive",
    hbase: "HBase",
    history: "MySQL 历史",
    realtime: "实时回放",
    forecast: "模型预测",
  })[name] || name || "数据源";
const sourceState = (item) => {
  const status = item?.meta?.status || "ok";
  return status === "stale"
    ? "断流回放"
    : status === "empty"
      ? "空结果"
      : status === "unavailable"
        ? "不可用"
        : "已读取";
};
const sourceStateClass = (item) =>
  `source-${item?.meta?.status || "ok"}`;
const traceEvents = computed(() => selected.value?.trace?.events || []);
const completedEvents = computed(
  () =>
    traceEvents.value.filter((event) =>
      String(event.type || "").endsWith("completed"),
    ).length,
);
function locateSource(item) {
  if (item?.link) emit("locate", item.link);
}
const drafts = new Map();
const pendingClarification = computed(() => {
  const t = selected.value;
  if (
    !t ||
    t.pending ||
    (t.trace?.forecast_model && t.trace.forecast_model !== p.context.forecast_model) ||
    t.status !== "clarify" ||
    t.clarificationState !== "pending"
  )
    return null;
  return t.clarification || null;
});
watch(
  () => [selected.value?.turnId, selected.value?.clarificationDraft],
  () => {
    clarificationDraft.value = selected.value?.clarificationDraft || "";
    clarificationWriting.value = !!clarificationDraft.value;
  },
  { immediate: true },
);
function save() {
  try {
    localStorage.cpwHistory = JSON.stringify(
      turns.value.filter((t) => !t.pending),
    );
    storageError.value = false;
  } catch {
    storageError.value = true;
  }
}
function reveal() {
  nextTick(() => {
    const item = feed.value?.querySelector(".activeTurn");
    if (item) feed.value.scrollTop = item.offsetTop - 10;
    if (result.value) result.value.scrollTop = 0;
  });
}
function choose(t, fromSide = false) {
  if (thread.value !== t?.thread) {
    drafts.set(thread.value, question.value);
    thread.value = t?.thread || uid();
    question.value = drafts.get(thread.value) || "";
  }
  if (currentId.value !== t?.turnId) {
    showProcess.value = false;
    activeStepId.value = "";
  }
  currentId.value = t?.turnId || "";
  sessionStorage.cpwActiveTurn = currentId.value;
  table.value = activeResult.value?.chart_type === "table";
  copied.value = false;
  if (fromSide && window.innerWidth < 1000) closed.value = true;
  reveal();
}
function fresh() {
  search.value = "";
  only.value = false;
  choose(null, true);
  nextTick(() => input.value?.focus({ preventScroll: true }));
}
function updateClarificationDraft(value) {
  clarificationDraft.value = String(value || "").slice(0, 500);
  if (selected.value) selected.value.clarificationDraft = clarificationDraft.value;
}
async function writeClarification() {
  clarificationWriting.value = true;
  await nextTick();
  clarificationInput.value?.focus();
}
function collapseClarification() {
  clarificationWriting.value = false;
  nextTick(() => clarificationPencil.value?.focus());
}
function cancelClarification() {
  const t = selected.value;
  if (!t) return;
  t.clarificationState = "cancelled";
  t.clarificationCancelled = true;
  t.clarificationDraft = "";
  clarificationDraft.value = "";
  clarificationWriting.value = false;
  save();
}
function skipClarification() {
  const t = selected.value;
  if (!t) return;
  t.clarificationState = "skipped";
  t.clarificationSkipped = true;
  clarificationWriting.value = false;
  save();
}
function clarificationEscape() {
  if (clarificationWriting.value) collapseClarification();
  else cancelClarification();
}
function submitClarification() {
  const value = clarificationDraft.value.trim().slice(0, 500);
  if (!value || busy.value) return;
  replyClarification(value, value);
}
function clarificationEnter(e) {
  if (!e.shiftKey && !e.isComposing) {
    e.preventDefault();
    submitClarification();
  }
}
function replyClarification(value, label = value) {
  const t = selected.value;
  const supplement = String(value || "").trim().slice(0, 500);
  if (!t || !pendingClarification.value || !supplement || busy.value) return;
  const base = String(t.request || t.q || "").trim();
  const field = String(t.clarification?.missing?.[0] || "clarification").trim();
  const backendQuestion = `${base}，补充条件：补充字段：${field}，${supplement}`;
  if (backendQuestion.length > 500) {
    t.clarification.detail = "原问题与补充内容合计超过 500 字，请缩短补充内容，或取消后重新提问。";
    return;
  }
  t.clarificationState = "resolved";
  t.clarificationCancelled = false;
  t.clarificationSkipped = false;
  clarificationWriting.value = false;
  clarificationDraft.value = "";
  ask(backendQuestion, `补充条件：${String(label || supplement).trim().slice(0, 500)}`);
}
function star() {
  if (!selected.value) return;
  selected.value.star = !selected.value.star;
  save();
}
function shortDate(ts) {
  if (!ts) return "";
  const d = new Date(ts);
  return groupDate(ts) === "今天"
    ? d.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString("zh-CN", { month: "2-digit", day: "2-digit" });
}
async function copySQL() {
  const sqlText = selected.value.sqls?.length
    ? selected.value.sqls.join("\n\n")
    : selected.value.sql;
  try {
    await navigator.clipboard.writeText(sqlText);
    copied.value = true;
    setTimeout(() => (copied.value = false), 1800);
  } catch {
    const r = document.createRange();
    r.selectNodeContents(feed.value.querySelector(".activeTurn pre.executedSQL"));
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(r);
  }
}
function fillExample(text) {
  if (busy.value || pendingClarification.value) return;
  question.value = String(text || "");
  drafts.set(thread.value, question.value);
  input.value?.focus();
}
async function ask(text, displayText = text) {
  const context = Object.fromEntries(
    Object.entries(p.context || {}).map(([key, value]) => [key, unref(value)]),
  );
  const backendQuestion = String(text || "").trim().slice(0, 500);
  const q = String(displayText || text || "").trim().slice(0, 500);
  if (!backendQuestion || !q || busy.value) return;
  const id = thread.value;
  const key = "cpwSession:" + id;
  const turnId = uid();
  question.value = "";
  busy.value = true;
  only.value = false;
  search.value = "";
  turns.value.push({
    turnId,
    thread: id,
    q,
    request: backendQuestion,
    scope: context,
    created: Date.now(),
    pending: true,
  });
  const item = turns.value.at(-1);
  choose(item);
  try {
    let sid = sessionStorage.getItem(key);
    if (!sid) {
      const session = await api("chat/sessions", {}, { context });
      sid = session.session_id;
      if (!sid) throw Error("未能创建对话");
      sessionStorage.setItem(key, sid);
    }
    const res = await api(
      "chat/sessions/" + encodeURIComponent(sid) + "/ask",
      {},
      { question: backendQuestion, message: backendQuestion, stream: false, context },
    );
    if(res.status==="ok" && context.forecast_model && res.trace?.forecast_model!==context.forecast_model)
      throw Error("Agent 版本未同步，请检查服务");
    Object.assign(item, res, {
      q,
      request: backendQuestion,
      thread: id,
      turnId,
      scope: res.scope || {},
      failed: res.status === "unavailable",
      clarificationState:
        res.status === "clarify" ? "pending" : item.clarificationState,
      conclusion: res.conclusion || res.answer || "没有找到相关数据",
    });
    if (selected.value === item) showStep(null);
  } catch (e) {
    item.failed = true;
    item.conclusion =
      e.name === "TimeoutError"
        ? "查询超时，请缩小范围"
        : e.message.includes("Agent")
          ? e.message
          : "问数服务不可用，请稍后重试";
    sessionStorage.removeItem(key);
  } finally {
    item.pending = false;
    if (disposed) {
      const saved = readTurns(localStorage);
      saved.push(item);
      turns.value = saved.sort((a, b) => (a.created || 0) - (b.created || 0));
    }
    busy.value = false;
    while (turns.value.filter((t) => !t.star).length > 40) {
      const i = turns.value.findIndex(
        (t) => !t.star && t.turnId !== currentId.value,
      );
      if (i < 0) break;
      turns.value.splice(i, 1);
    }
    save();
    if (!disposed && currentId.value === turnId) choose(item);
  }
}
onMounted(() => {
  table.value = activeResult.value?.chart_type === "table";
  reveal();
  const url = new URL(location.href);
  const q = url.searchParams.get("q");
  if (q?.trim()) {
    url.searchParams.delete("q");
    window.history.replaceState({}, "", url);
    fresh();
    ask(q);
  }
});
</script>
<template>
  <div
    class="chat"
    :class="{
      closed,
      fullResult: panel === 'full',
      hiddenResult: panel === 'hidden',
    }"
    @keydown.esc="escape"
  >
    <header>
      <button class="back" @click="emit('back')"><ArrowLeft />返回大屏</button>
      <div class="chatBrand">上海<span>市车桩网</span><i></i>智能问数</div>
      <span class="spacer"></span>
      <small class="chatDate chat-model" title="跟随预测预警页的选择，已完成的历史回答保留原模型">新问题 · {{p.context.forecast_model==='full82'?'实验 full82':'正式 v5'}}</small>
      <small class="chatDate"
        ><CalendarDays />{{ scope.date_range?.join(" 至 ") || scope.dates?.join("、") || scope.dt || "日期待确认" }}
        <span>{{ scope.grid || scope.street || scope.district || "范围待确认" }}</span></small
      >
      <button v-if="closed" class="showHistory" @click="closed = false">
        <PanelLeft />历史对话
      </button>
    </header>
    <dialog
      ref="confirmDialog"
      class="removeDialog"
      @close="removeTarget = null"
      @keydown.esc.stop
      aria-labelledby="removeTitle"
    >
      <h3 id="removeTitle"><Trash2 />删除这条对话？</h3>
      <p>
        将从当前浏览器删除「{{ removeTarget?.title }}」的全部
        {{ removeTarget?.turns.length }} 轮问答及相关收藏，删除后无法恢复。
      </p>
      <small v-if="storageError">无法更新浏览器记录，请稍后再试。</small>
      <div>
        <button autofocus @click="confirmDialog.close()">取消</button
        ><button class="confirmRemove" @click="removeThread">确认删除</button>
      </div>
    </dialog>
    <main>
      <div v-if="!closed" class="shade" @click="closed = true"></div>
      <aside v-if="!closed" class="historyRail">
        <h2>
          <History />历史对话<span class="spacer"></span
          ><button
            @click="closed = true"
            aria-label="收起历史对话"
            title="收起历史对话"
          >
            <PanelLeft />
          </button>
        </h2>
        <button class="newChat" @click="fresh"><Plus />新建对话</button>
        <label class="search"
          ><Search /><input
            v-model="search"
            placeholder="搜索对话"
            aria-label="搜索对话" /><button
            v-if="search"
            @click="search = ''"
            title="清空搜索"
          >
            <X /></button
        ></label>
        <div class="historyFilter">
          <button :class="{ on: !only }" @click="only = false">全部对话</button
          ><button :class="{ on: only }" @click="only = true">
            <Star />我的收藏
          </button>
        </div>
        <div class="threads">
          <template v-for="(g, i) in groups" :key="g.id">
            <small
              v-if="
                !i ||
                groupDate(g.turns.at(-1).created) !==
                  groupDate(groups[i - 1].turns.at(-1).created)
              "
              class="groupTitle"
              >{{ groupDate(g.turns.at(-1).created) }}</small
            >
            <div class="threadRow">
              <button
                class="thread"
                :class="{ active: g.id === thread }"
                @click="choose(g.matches.at(-1), true)"
                :title="g.title"
              >
                <MessageSquare />
                <div>
                  <strong>{{
                    search || only ? g.matches.at(-1).q : g.title
                  }}</strong>
                  <small
                    >{{ g.turns.length }} 轮对话
                    <span>{{ shortDate(g.turns.at(-1).created) }}</span></small
                  >
                </div>
                <Star
                  v-if="g.turns.some((t) => t.star)"
                  class="gold"
                  fill="currentColor"
                />
              </button>
              <button
                class="removeThread"
                :disabled="g.turns.some((t) => t.pending)"
                :aria-label="'删除对话 ' + g.title"
                :title="
                  g.turns.some((t) => t.pending) ? '请等待查询完成' : '删除对话'
                "
                @click="confirmRemoval(g)"
              >
                <Trash2 />
              </button>
            </div>
            <template v-if="(only || search) && g.matches.length > 1">
              <button
                v-for="t in g.matches.slice(0, -1)"
                :key="t.turnId"
                class="match"
                @click="choose(t, true)"
              >
                {{ t.q }}
              </button>
            </template>
          </template>
          <div v-if="!groups.length" class="noHistory">
            <MessagesSquare />
            <p>
              {{
                search
                  ? "未找到匹配对话"
                  : only
                    ? "还没有收藏的问题"
                    : "暂无历史对话"
              }}
            </p>
            <small v-if="!search && !only">发送问题后会自动保存</small>
          </div>
        </div>
        <small class="localNote"
          ><Database />{{
            storageError
              ? "存储空间不足，最新记录未保存"
              : "对话保存在当前浏览器"
          }}</small
        >
      </aside>
      <div
        class="chatWork"
        ref="workarea"
        :style="{ '--result-share': width + '%' }"
        :class="{ dragging }"
      >
        <section class="conversation">
          <h2>
            <Sparkles />问数对话
            <small v-if="conversation.length"
              >{{ conversation.length }} 轮</small
            ><span class="spacer"></span
            ><button v-if="closed" class="inlineNew" @click="fresh">
              <Plus />新建对话
            </button>
            <button
              v-if="panel === 'hidden'"
              class="showResult"
              @click="changePanel('split')"
              title="显示分析结果"
            >
              <PanelRightOpen />显示分析结果
            </button>
          </h2>
          <div class="feed" ref="feed">
            <div v-if="!conversation.length" class="welcome">
              <div class="sparkIcon"><Sparkles /></div>
              <h3>想了解哪些充电数据？</h3>
              <p>可以按区域、时段或指标提问</p>
            </div>
            <article
              v-for="t in conversation"
              :class="{ activeTurn: t === selected }"
              :key="t.turnId"
            >
              <button class="bubble" @click="choose(t)">{{ t.q }}</button>
              <div
                class="process"
                v-if="t === selected"
                :class="{ folded: !showProcess && t.rows?.length }"
              >
                <button
                  class="processHead"
                  :aria-expanded="!!(showProcess || !t.rows?.length)"
                  :disabled="!t.rows?.length"
                  @click="showProcess = !showProcess"
                >
                  <Database />查询过程<small v-if="stats">{{ stats }}</small
                  ><ChevronDown v-if="t.rows?.length" />
                </button>
                <div v-show="showProcess || !t.rows?.length">
                  <div class="step planStep" v-if="t.trace?.plan?.steps?.length">
                    <Check /><b>结构化计划</b>
                    <p v-if="t.trace.initial_scope">起始范围　{{ scopeText(initialScope) }}</p>
                    <ol class="planList">
                      <li v-for="step in t.trace.plan.steps" :key="step.id">
                        {{ stepName(step) }}
                        <small v-if="step.depends_on?.length">依据第 {{ step.depends_on.map(id => stepNumber(t,id)).join("、") }} 步</small>
                      </li>
                    </ol>
                  </div>
                  <div class="step" v-else>
                    <Check /><b>查询范围</b>
                    <p>{{ scopeText(initialScope) || (t.status === 'unsupported' ? '已检查指标口径' : '等待确认查询范围') }}</p>
                  </div>
                  <div class="step executionStep" v-if="stepResults">
                    <Check /><b>实际查询范围与结果</b>
                    <ol class="planList">
                      <li v-for="item in sourceResults" :key="item.step_id">
                        <b>{{ scopeText(item.scope) || item.title }}</b>
                        <small>返回 {{ item.rows.length }} 行</small>
                        <p>{{ item.answer }}</p>
                      </li>
                    </ol>
                  </div>
                  <div class="step eventStep" v-if="t.trace?.events?.length">
                    <Check />
                    <details>
                      <summary>执行记录 · 已完成 {{ completedEvents }} 步</summary>
                      <ul class="eventList">
                        <li v-for="(event, index) in traceEvents" :key="index">
                          <span>第 {{ stepNumber(t, event.step_id) }} 步 · {{ eventName(event) }}</span>
                          <small v-if="event.rows != null && t.trace.plan?.steps?.find(s => s.id === event.step_id)?.agent !== 'answer'">{{ event.rows }} 行</small>
                        </li>
                      </ul>
                    </details>
                  </div>
                  <div
                    class="step"
                    v-for="call in t.trace?.requests"
                    :key="call.meta?.trace_id || call.request"
                  >
                    <Check /><b><template v-if="call.step_id">第 {{ stepNumber(t,call.step_id) }} 步 · </template>数据来源</b>
                    <p>{{ sourceName(call.meta?.source) }} · {{ call.meta?.source_mode }} · {{ call.meta?.status }}</p>
                    <pre v-if="!call.meta?.read_only">{{ call.request }}</pre>
                    <p v-else>
                      {{ call.meta?.provenance?.[0]?.table || "受控业务读取" }} · 只读 ·
                      {{ call.meta?.query_ms ?? "—" }} ms
                      <br />分区 {{ t.trace.partitions?.join("、") || call.meta?.provenance?.[0]?.partition || "按业务范围" }}
                    </p>
                  </div>
                  <div class="step" v-if="t.sql || t.sqls?.length">
                    <Check /><b>{{ t.trace?.read_only ? "实际执行 SQL" : "生成 SQL" }}</b>
                    <button class="copySQL" @click="copySQL">
                      <Copy />{{ copied ? "已复制" : "复制" }}
                    </button>
                    <template v-for="(statement, index) in (t.sqls?.length ? t.sqls : [t.sql])" :key="index">
                      <p v-if="stepResults">{{ sourceResults.filter(s => s.sql)[index]?.title }}</p>
                      <pre class="executedSQL">{{ statement }}</pre>
                    </template>
                    <p v-if="t.trace?.definition">{{ t.trace.definition }}</p>
                  </div>
                  <div class="step" v-if="t.pending">
                    <LoaderCircle class="spin" />查询中
                  </div>
                  <div v-else-if="t.status === 'unsupported'" class="step">
                    <b>当前数据无法回答，未执行查询</b>
                  </div>
                  <div v-else-if="t.failed" class="step failed">
                    <X />查询失败
                    <button @click="ask(t.request || t.q, t.q)"><RotateCcw />重试</button>
                  </div>
                  <div v-else-if="t.status === 'rejected'" class="step failed">
                    <X /><b>校验拒绝，未执行查询</b>
                  </div>
                  <div v-else-if="t.status === 'empty'" class="step">
                    <b>没有找到相关数据</b>
                  </div>
                  <div v-else-if="t.status === 'clarify'" class="step">
                    {{
                      t.clarificationState === 'resolved'
                        ? "本轮追问已完成"
                        : t.clarificationState === 'cancelled' || t.clarificationCancelled
                        ? "本轮追问已取消"
                        : t.clarificationState === 'skipped' || t.clarificationSkipped
                          ? "本轮追问已跳过"
                          : "请在输入区上方补充查询条件"
                    }}
                  </div>
                  <div v-else class="step">
                    <Check /><b>查询完成</b>
                    <p v-if="t.trace?.daily_rank">
                      读取 {{ t.trace.daily_rank.read_rows }} 条区日记录，按 {{ t.trace.daily_rank.days }} 天分别排名，返回 {{ t.rows.length }} 行。
                    </p>
                    <p v-else-if="stepResults">已完成 {{ sourceResults.length }} 次查询，各步分别返回 {{ sourceResults.map(s => s.rows.length).join("、") }} 行。</p>
                    <p v-else>已返回 {{ t.rows?.length || 0 }} 行数据</p>
                  </div>
                  <div class="step" v-if="t.rows?.length && !stepResults">
                    <Check /><b>展示结果</b>
                    <p>
                      {{
                        simple
                          ? "指标卡"
                          : t.chart_type === "line"
                            ? "折线图"
                            : t.chart_type === "table"
                              ? "数据表"
                              : "条形图"
                      }}
                    </p>
                  </div>
                </div>
              </div>
              <small v-if="t.trace?.model_version" class="answer-origin">预测来源 · {{ t.trace.model_version }} · {{ t.trace.release_id }}</small>
              <AnswerTable
                v-if="t === selected && t.rows?.length && !t.pending"
                :turn="t"
                :inline="true"
              />
              <button
                v-else-if="t !== selected || !t.pending"
                class="answer"
                @click="choose(t)"
              >
                <Sparkles /><span>{{
                  t.pending ? "正在查询…" : t.conclusion
                }}</span
                ><ArrowUpRight v-if="t !== selected" />
              </button>
            </article>
          </div>
          <div class="composer">
            <section
              v-if="pendingClarification"
              class="follow-up-card"
              role="dialog"
              aria-labelledby="clarification-title"
              @keydown.esc.stop="clarificationEscape"
            >
              <header>
                <span class="follow-up-mark">?</span>
                <strong>需要确认</strong>
                <span class="spacer"></span>
                <button
                  class="follow-up-close"
                  type="button"
                  aria-label="取消本轮追问"
                  title="取消本轮追问"
                  @click="cancelClarification"
                >
                  <X />
                </button>
              </header>
              <div class="follow-up-copy" aria-live="polite">
                <h3 id="clarification-title" tabindex="-1">
                  {{ pendingClarification.question || "请补充查询条件" }}
                </h3>
                <p v-if="pendingClarification.detail">
                  {{ pendingClarification.detail }}
                </p>
              </div>
              <div
                v-if="pendingClarification.options?.length"
                class="follow-up-options"
              >
                <button
                  v-for="(option, index) in pendingClarification.options"
                  :key="option.value"
                  type="button"
                  class="follow-up-option"
                  :disabled="busy || (clarificationWriting && !!clarificationDraft.trim())"
                  @click="replyClarification(option.value, option.label)"
                >
                  <span class="follow-up-number">{{ index + 1 }}</span>
                  <span class="follow-up-option-text">
                    <strong>{{ option.label }}</strong>
                    <small v-if="option.detail">{{ option.detail }}</small>
                  </span>
                  <ArrowUpRight />
                </button>
              </div>
              <p v-else class="follow-up-empty">
                请在卡片内填写补充条件。
              </p>
              <footer class="follow-up-footer">
                <button
                  v-if="!clarificationWriting"
                  ref="clarificationPencil"
                  type="button"
                  class="follow-up-write"
                  @click="writeClarification"
                >
                  ✎　{{ clarificationDraft ? "继续编辑回复" : "自行输入回复" }}
                </button>
                <div v-else class="follow-up-editor">
                  <textarea
                    ref="clarificationInput"
                    :value="clarificationDraft"
                    rows="1"
                    maxlength="500"
                    aria-label="追问回复"
                    :placeholder="pendingClarification.hint || '输入补充条件…'"
                    @input="updateClarificationDraft($event.target.value)"
                    @keydown.enter="clarificationEnter"
                  ></textarea>
                  <button
                    type="button"
                    class="follow-up-collapse"
                    title="收起输入框，保留草稿"
                    @click="collapseClarification"
                  >
                    收起
                  </button>
                  <small v-if="clarificationDraft.length > 400">
                    {{ clarificationDraft.length }} / 500
                  </small>
                </div>
                <button
                  type="button"
                  class="follow-up-skip"
                  @click="skipClarification"
                >
                  跳过
                </button>
                <button
                  type="button"
                  class="follow-up-send"
                  :disabled="busy || !clarificationWriting || !clarificationDraft.trim()"
                  @click="submitClarification"
                >
                  发送
                </button>
              </footer>
            </section>
            <div class="examples">
              <button
                v-for="q in examples"
                :key="q.type + q.question"
                :disabled="busy || !!pendingClarification"
                :title="q.question"
                :aria-label="'填入' + q.type + '问题'"
                @click="fillExample(q.question)"
              >
                <span class="example-type">{{ q.type }}</span>
                <span class="example-question">{{ q.question }}</span>
              </button>
            </div>
            <form @submit.prevent="ask(question)">
              <textarea
                ref="input"
                v-model="question"
                maxlength="500"
                rows="2"
                aria-label="输入问题"
                :readonly="!!pendingClarification"
                :aria-readonly="!!pendingClarification"
                placeholder="输入问题，Enter 发送，Shift + Enter 换行"
                @keydown.enter="
                  (e) => {
                    if (!e.shiftKey && !e.isComposing) {
                      e.preventDefault();
                      ask(question);
                    }
                  }
                "
              ></textarea>
              <button
                aria-label="发送"
                title="发送"
                :disabled="busy || !!pendingClarification || !question.trim()"
              >
                <LoaderCircle v-if="busy" class="spin" /><ArrowUp v-else />
              </button>
            </form>
          </div>
        </section>
        <div
          v-if="panel === 'split'"
          class="resizeResult"
          role="separator"
          aria-label="调整分析结果宽度"
          title="拖动调整宽度，双击恢复默认"
          aria-orientation="vertical"
          tabindex="0"
          :aria-valuenow="width"
          aria-valuemin="32"
          aria-valuemax="68"
          @pointerdown.prevent="startResize"
          @pointermove="resize"
          @lostpointercapture="storeWidth"
          @dblclick="adjustWidth(49)"
          @keydown.left.prevent="adjustWidth(width + 3)"
          @keydown.right.prevent="adjustWidth(width - 3)"
          @keydown.home.prevent="adjustWidth(49)"
        ></div>
        <section class="result" v-if="panel !== 'hidden'" ref="result">
          <h2>
            <ChartColumn />分析结果<span class="spacer"></span>
            <button
              v-if="selected && !selected.pending"
              class="link"
              @click="star"
            >
              <Star
                :class="{ gold: selected.star }"
                :fill="selected.star ? 'currentColor' : 'none'"
              />{{ selected.star ? "已收藏" : "收藏" }}
            </button>
            <button
              v-if="activeResult?.link"
              class="tool"
              @click="emit('locate', activeResult.link)"
            >
              <MapPin />定位到大屏
            </button>
            <div class="panelControls">
              <button
                :title="panel === 'full' ? '还原分析结果' : '放大分析结果'"
                :aria-label="panel === 'full' ? '还原分析结果' : '放大分析结果'"
                @click="changePanel(panel === 'full' ? 'split' : 'full')"
              >
                <Minimize2 v-if="panel === 'full'" /><Maximize2 v-else />
              </button>
              <button
                title="隐藏分析结果"
                aria-label="隐藏分析结果"
                @click="changePanel('hidden')"
              >
                <PanelRightClose />
              </button>
            </div>
          </h2>
          <template v-if="selected && !selected.pending">
            <div class="conclusion">
              <small>结论</small>
              <template v-if="selected.answer_parts?.length">
                <AnswerParts :parts="selected.answer_parts" />
              </template>
              <template v-else>
                <h3>{{ inputQuestion(selected) }}</h3>
                <p>{{ selected.conclusion }}</p>
              </template>
              <small v-for="note in selected.insights" :key="note" class="metricNote">{{ note }}</small>
              <em
                v-if="
                  selected.meta?.placeholder ||
                  selected.meta?.source_mode === 'fixture'
                "
                >开发测试数据</em
              >
              <small v-for="warning in selected.warnings">{{ warning }}</small>
            </div>
            <div v-if="dailyBoards.length" class="stepSelector">
              <div class="stepButtons dailyTabs" role="group" aria-label="按日期查看排名">
                <button :aria-pressed="activeResult === selected" @click="showStep(null)">全部日期</button>
                <button v-for="board in dailyBoards" :key="board.step_id"
                  :aria-pressed="activeResult === board" :title="board.step_id"
                  @click="showStep(board)">{{ board.title }}</button>
              </div>
            </div>
            <div v-else-if="stepResults" class="stepSelector">
              <div class="stepButtons" role="group" aria-label="分步查询结果">
                <button v-if="!selected.result_step_id" :aria-pressed="activeResult === selected" @click="showStep(null)">汇总</button>
                <button v-for="(item,i) in sourceResults" :key="item.step_id"
                  :aria-pressed="activeResult === item" @click="showStep(item)">
                  <span>{{ i+1 }}</span>{{ item.title }}
                </button>
              </div>
              <div class="stepEvidence" v-if="activeResult !== selected">
                <b>{{ scopeText(activeResult.scope) || activeResult.title }}</b>
                <span>{{ activeResult.metric_title }}</span>
                <small class="sourceProvenance">{{ activeResult.meta?.provenance?.[0]?.table }}
                  <template v-if="activeResult.meta?.query_ms != null"> · {{ activeResult.meta.query_ms }} ms</template>
                </small>
              </div>
            </div>
            <div v-else-if="sourceResults.length > 1" class="sourceSummary" aria-label="数据源状态">
              <span class="sourceSummaryTitle">联合来源</span>
              <button
                v-for="item in sourceResults"
                :key="item.step_id || item.source"
                class="sourceBadge"
                :class="sourceStateClass(item)"
                type="button"
                @click="locateSource(item)"
                :title="item.link ? '定位该来源的查询范围' : '该来源没有可定位范围'"
              >
                <Database />{{ item.title || sourceName(item.source) }}
                <small>{{ sourceState(item) }}</small>
              </button>
            </div>
            <template v-if="activeResult.rows?.length">
              <div class="plotHead">
                <span>{{ dailyBoards.length && activeResult !== selected ? activeResult.scope.dt + " · " : "" }}{{ activeResult.chart_type !== "table" ? plotTitle + " · " : "" }}{{ activeResult.rows.length }} 行数据</span>
                <div v-if="activeResult.chart_type !== 'table'" class="switcher">
                  <button :class="{ on: !table }" @click="table = false">
                    <ChartColumn />{{ simple ? "指标" : "图表" }}</button
                  ><button :class="{ on: table }" @click="table = true">
                    <Table2 />数据
                  </button>
                </div>
              </div>
              <AnswerTable v-if="table || activeResult.chart_type === 'table'" :turn="activeResult" :key="activeResult.step_id" />
              <div v-else-if="simple" class="single">
                {{ displayData.values[0][0] }} <small>{{ displayData.columns[0].title }}</small>
              </div>
              <Plot
                v-else
                :rows="activeResult.rows"
                :peak-slot="marker ? activeResult.rows[marker.index].slot : null"
                :selected-day="marker ? activeResult.rows[marker.index].dt : null"
                :chat="activeResult.chart_type || 'bar'"
                :big="true"
              />
            </template>
            <section v-if="!stepResults && sourceResults.length > 1" class="sourceBreakdown">
              <div class="sourceBreakdownHead">
                <h3><Database />各来源结果</h3>
                <small>{{ sourceResults.length }} 个真实来源</small>
              </div>
              <article v-for="item in sourceResults" :key="item.step_id || item.source" class="sourceCard">
                <header>
                  <div>
                    <strong>{{ item.title || sourceName(item.source) }}</strong>
                    <span class="sourcePill" :class="sourceStateClass(item)">{{ sourceState(item) }}</span>
                  </div>
                  <button v-if="item.link" class="sourceLocate" type="button" @click="locateSource(item)">
                    <MapPin />定位
                  </button>
                </header>
                <p class="sourceAnswer">{{ item.answer || item.conclusion || "没有附带文字结论" }}</p>
                <small class="sourceProvenance">
                  {{ item.meta?.provenance?.[0]?.table || "受控业务读取" }}
                  <span v-if="item.meta?.provenance?.[0]?.partition"> · 分区 {{ item.meta.provenance[0].partition }}</span>
                  <span v-if="item.meta?.query_ms != null"> · {{ item.meta.query_ms }} ms</span>
                </small>
                <template v-if="item.rows?.length">
                  <AnswerTable v-if="item.chart_type === 'table'" :turn="item" />
                  <div v-else-if="['single', 'card'].includes(item.chart_type)" class="sourceValue">
                    {{ fmt(Object.values(item.rows[0])[0], 2) }}
                    <small>{{ Object.keys(item.rows[0])[0] }}</small>
                  </div>
                  <Plot v-else :rows="item.rows" :chat="item.chart_type || 'bar'" :big="false" />
                </template>
                <p v-else class="sourceEmpty">该来源没有返回业务行。</p>
              </article>
            </section>
          </template>
          <div v-else class="empty">
            <LoaderCircle v-if="selected?.pending" class="spin" /><ChartColumn
              v-else
            /><strong>{{
              selected?.pending ? "正在生成结果" : "等待查询结果"
            }}</strong
            ><small>这里将显示结论、图表和数据</small>
          </div>
        </section>
      </div>
    </main>
  </div>
</template>
