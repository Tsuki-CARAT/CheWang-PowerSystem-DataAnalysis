<script setup>
import { ref, computed, nextTick, onMounted, onBeforeUnmount } from "vue";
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
import Plot from "./Plot.vue";
import { api, fmt } from "./api";
import { readTurns, groupTurns, groupDate, nextContext } from "./conversations";
import "./chat.css";
const p = defineProps(["context"]);
const emit = defineEmits(["back", "locate"]);
const turns = ref(readTurns(localStorage));
const uid = () =>
  crypto.randomUUID?.() ||
  Date.now().toString(36) +
    "-" +
    Array.from(crypto.getRandomValues(new Uint32Array(2))).join("-");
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
  result = ref();
const question = ref(""),
  search = ref(""),
  only = ref(false),
  table = ref(false),
  copied = ref(false),
  storageError = ref(false);
const busy = ref(false);
const showProcess = ref(false);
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
const value = computed(
  () => Object.entries(selected.value?.rows?.[0] || {})[0] || [],
);
const scope = computed(() => {
  const t = selected.value;
  if (!t) return p.context;
  const saved = t.scope || { dt: t.link?.dt || "历史记录" };
  if (!t.trace?.path?.includes("本地规则查询")) return saved;
  const regions = (t.trace.params || []).filter(
    (v) => typeof v === "string" && v.endsWith("区"),
  );
  return {
    dt: t.rows?.[0]?.dt ? "全部日期" : saved.dt,
    district: regions.join("、"),
  };
});
const summaryText = computed(() => {
  const a = selected.value;
  if (
    !a?.trace?.path?.includes("本地规则查询") ||
    !a.rows?.length ||
    a.chart_type !== "bar_horizontal"
  )
    return a?.conclusion;
  const entries = Object.keys(a.rows[0]);
  const unit = entries.at(-1);
  const metric = {
    kWh: "日充电量",
    kW: a.sql?.includes("capacity_kw") ? "额定容量" : "充电负荷",
    桩数: "充电桩数量",
  }[unit];
  if (!metric || a.rows.length < 2) return a.conclusion;
  const list = a.rows
    .slice(0, 3)
    .map(
      (row) =>
        row[entries[0]] +
        "（" +
        fmt(row[unit], unit === "桩数" ? 0 : 1) +
        (unit === "桩数" ? " 根" : " " + unit) +
        "）",
    );
  return (
    metric +
    "前" +
    (list.length === 3 ? "三" : "两") +
    "名依次为" +
    list.join("、") +
    "。"
  );
});
let disposed = false;
onBeforeUnmount(() => {
  disposed = true;
});

const examples = [
  "充电桩数量最多的5个区",
  "日充电量最高的5个街道",
  "杨浦区全天充电负荷曲线",
  "负载率超过1%的网格有几个",
  "哪一天的电量最高",
  "17:45负荷最高的网格",
];
const simple = computed(() =>
  ["single", "card"].includes(selected.value?.chart_type),
);
const stats = computed(() => {
  const a = selected.value;
  if (!a) return "";
  return [
    showProcess.value ? a.trace?.path || a.path : "",
    a.rows?.length != null ? a.rows.length + " 行" : "",
    (a.trace?.query_ms ?? a.trace?.duration_ms) != null
      ? (a.trace.query_ms ?? a.trace.duration_ms) + " ms"
      : "",
  ]
    .filter(Boolean)
    .join("  ·  ");
});
const drafts = new Map();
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
  if (currentId.value !== t?.turnId) showProcess.value = false;
  currentId.value = t?.turnId || "";
  sessionStorage.cpwActiveTurn = currentId.value;
  table.value = t?.chart_type === "table";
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
  try {
    await navigator.clipboard.writeText(selected.value.sql);
    copied.value = true;
    setTimeout(() => (copied.value = false), 1800);
  } catch {
    const r = document.createRange();
    r.selectNodeContents(feed.value.querySelector(".activeTurn pre"));
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(r);
  }
}
async function ask(text) {
  const q = text.trim().slice(0, 500);
  if (!q || busy.value) return;
  const context = nextContext(p.context, selected.value);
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
      { question: q, message: q, stream: false, context },
    );
    Object.assign(item, res, {
      q,
      thread: id,
      turnId,
      scope: context,
      conclusion: res.conclusion || res.answer || "没有找到相关数据",
    });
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
  table.value = selected.value?.chart_type === "table";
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
      <small class="chatDate"
        ><CalendarDays />{{ scope.dt }}
        <span>{{ scope.district || "上海市" }}</span></small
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
                  <div class="step">
                    <Check /><b>查询范围</b>
                    <p>{{ scope.dt }}　{{ scope.district || "上海市" }}</p>
                  </div>
                  <div class="step" v-if="t.sql">
                    <Check /><b>生成 SQL</b>
                    <button class="copySQL" @click="copySQL">
                      <Copy />{{ copied ? "已复制" : "复制" }}
                    </button>
                    <pre>{{ t.sql }}</pre>
                  </div>
                  <div class="step" v-if="t.pending">
                    <LoaderCircle class="spin" />查询中
                  </div>
                  <div v-else-if="t.failed" class="step failed">
                    <X />查询失败
                    <button @click="ask(t.q)"><RotateCcw />重试</button>
                  </div>
                  <div v-else class="step">
                    <Check /><b>查询完成</b>
                    <p>已返回 {{ t.rows?.length || 0 }} 行数据</p>
                  </div>
                  <div class="step" v-if="t.rows?.length">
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
            <div class="examples">
              <button
                v-for="q in examples"
                :key="q"
                :disabled="busy"
                @click="ask(q)"
              >
                {{ q }}
              </button>
            </div>
            <form @submit.prevent="ask(question)">
              <textarea
                ref="input"
                v-model="question"
                maxlength="500"
                rows="2"
                aria-label="输入问题"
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
                :disabled="busy || !question.trim()"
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
              v-if="selected?.link"
              class="tool"
              @click="emit('locate', selected.link)"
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
              <h3>{{ selected.q }}</h3>
              <p>{{ summaryText }}</p>
              <em
                v-if="
                  selected.meta?.placeholder ||
                  selected.meta?.source_mode === 'fixture'
                "
                >开发测试数据</em
              >
              <small v-for="warning in selected.warnings">{{ warning }}</small>
            </div>
            <template v-if="selected.rows?.length">
              <div class="plotHead">
                <span>{{ selected.rows.length }} 行数据</span>
                <div v-if="selected.chart_type !== 'table'" class="switcher">
                  <button :class="{ on: !table }" @click="table = false">
                    <ChartColumn />{{ simple ? "指标" : "图表" }}</button
                  ><button :class="{ on: table }" @click="table = true">
                    <Table2 />数据
                  </button>
                </div>
              </div>
              <AnswerTable v-if="table" :turn="selected" />
              <div v-else-if="simple" class="single">
                {{ fmt(value[1], 2) }} <small>{{ value[0] }}</small>
              </div>
              <Plot
                v-else
                :rows="selected.rows"
                :chat="selected.chart_type || 'bar'"
                :big="true"
              />
            </template>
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
