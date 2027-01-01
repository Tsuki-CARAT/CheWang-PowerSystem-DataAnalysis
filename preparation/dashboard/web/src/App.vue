<script setup>
import { forecastModel } from "./forecastSelection";
import {
  ref,
  computed,
  watch,
  shallowRef,
  onBeforeUnmount,
  onMounted,
} from "vue";
import {
  LayoutDashboard,
  History,
  Radio,
  ChartNoAxesCombined,
  MessagesSquare,
  Expand,
  Shrink,
  Grid2x2,
  PlugZap,
  BatteryCharging,
  Zap,
  Gauge,
  TriangleAlert,
  CircleHelp,
  ChartBar,
  Sparkles,
  ArrowRight,
  MapPin,
  Scale,
  Database,
  ChartSpline,
  Play,
  Pause,
  StepBack,
  StepForward,
  ArrowLeft,
  CalendarDays,
} from "lucide-vue-next";
import MetricArt from "./MetricArt.vue";
import Scenes from "./Scenes.vue";
import CityMap from "./CityMap.vue";
import Plot from "./Plot.vue";
import Forecast from "./Forecast.vue";
import Realtime from "./Realtime.vue";
import Chat from "./Chat.vue";
import { readTurns } from "./conversations";
import {
  dayScenes,
  api,
  last,
  clock,
  pct,
  fmt,
  streamState,
  model,
  frameCache,
  instant,
  daily,
  pointList,
} from "./api";
const showcase = true;
const initialUrl = new URL(location.href);
if (initialUrl.searchParams.has("edition")) {
  initialUrl.searchParams.delete("edition");
  history.replaceState({}, "", initialUrl);
}
const tour = ref(false),
  loadingFrame = ref(false),
  tourTop = ref(0),
  preparing = ref(false),
  tourError = ref(false);
let beforeTour;
const nav = [
  ["/", "运行总览", LayoutDashboard],
  ["/history", "历史分析", History],
  ["/realtime", "实时监测", Radio],
  ["/forecast", "预测预警", ChartNoAxesCombined],
  ["/chat", "智能问数", MessagesSquare],
];
const path = ref(location.pathname),
  page = computed(() => path.value.slice(1) || "home"),
  scale = ref(1),
  expanded = ref(false),
  inspect = ref(-1),
  help = ref(-1),
  playing = ref(false);
const dt = ref(last),
  slot = ref(0),
  focus = ref(""),
  street = ref(""),
  grid = ref(""),
  metric = ref("energy_kwh"),
  mode = ref("grid");
const k = ref({}),
  city = shallowRef([]),
  curve = shallowRef([]),
  areas = ref([]),
  streets = ref([]),
  gap = ref({}),
  idle = ref(false),
  dataErr = ref(""),
  detail = ref(null),
  points = shallowRef([]),
  mapErr = ref(""),
  busy = ref(false),
  source = ref(""),
  forecast = shallowRef(null),
  fcError = ref(""),
  trialQueue = ref(80),
  officialQueue = ref(80),
  alertOrigin = ref(null),
  live = shallowRef(null),
  disconnected = ref(false),
  now = ref(Date.now()),
  latest = ref(null);
const rt = computed(() => page.value === "realtime"),
  pred = computed(() => page.value === "forecast"),
  home = computed(() => page.value === "home"),
  historyPage = computed(() => page.value === "history");
const status = computed(() => streamState(live.value, now.value));
const liveSlot = computed(() => {
  const d = live.value?.window_start?.slice(11, 16);
  return d
    ? Number(d.slice(0, 2)) * 4 + Math.floor(Number(d.slice(-2)) / 15) + 1
    : 0;
});
// A slot-zero outlook starts at the previous midnight boundary. The map needs a real target.
const at = computed(() =>
  rt.value ? liveSlot.value : pred.value && !slot.value ? 1 : slot.value,
);
const origin = computed(() => {
  const selected = alertOrigin.value;
  if (
    pred.value &&
    selected &&
    selected.grid === grid.value &&
    selected.target === slot.value &&
    selected.dt === dt.value
  )
    return selected.input;
  return rt.value ? liveSlot.value : slot.value;
});
const metrics = computed(() =>
  pred.value
    ? { charge_load: ["预测负荷", "kW"] }
    : rt.value
      ? { charge_load: ["实时负荷", "kW"] }
      : slot.value
        ? instant
        : daily,
);
const mapMetric = computed(() =>
  pred.value || rt.value
    ? "charge_load"
    : metrics.value[metric.value]
      ? metric.value
      : Object.keys(metrics.value)[0],
);
const dateList = Array.from({ length: 7 }, (_, i) => "2026-09-0" + (i + 1));
const trend = computed(() =>
  focus.value || street.value ? curve.value : city.value,
);
const loads = computed(() =>
  city.value.map((d) => d.charge_load ?? d.charge_load_kw ?? null),
);
const scenes = computed(() => dayScenes(loads.value));
async function startTour() {
  if (preparing.value || !scenes.value.length) return;
  const date = dt.value;
  preparing.value = true;
  tourError.value = false;
  playing.value = false;
  try {
    const frames = await Promise.all(
      scenes.value.map(({ slot }) =>
        getFrame({
          dt: date,
          mode: "grid",
          metric: "charge_load",
          slot,
          source: "history",
        }),
      ),
    );
    if (
      !home.value ||
      date !== dt.value ||
      expanded.value ||
      selection.value ||
      !showcase
    )
      return;
    // One P99 ceiling across the tour, so the same kW always has the same height.
    tourTop.value = Math.max(
      ...frames.map((points) => {
        const values = points
          .map((row) => row.value)
          .filter((v) => v != null && v >= 0)
          .sort((a, b) => a - b);
        return values[Math.floor(values.length * 0.99)] || values.at(-1) || 1;
      }),
    );
    beforeTour = state();
    clear();
    mode.value = "grid";
    metric.value = "charge_load";
    tour.value = expanded.value = true;
    seek(scenes.value[0].slot);
  } catch {
    tourError.value = true;
  } finally {
    preparing.value = false;
  }
}
function endTour() {
  if (!tour.value) return;
  tour.value = expanded.value = false;
  const a = beforeTour;
  focus.value = a.focus;
  street.value = a.street;
  grid.value = a.grid;
  metric.value = a.metric;
  mode.value = a.mode;
  seek(a.slot);
}
function sceneJump(s) {
  metric.value = "charge_load";
  if (!tour.value) clear();
  seek(s);
}
const snapshot = computed(() => city.value[slot.value - 1]);
const load = computed(
  () => snapshot.value?.charge_load ?? snapshot.value?.charge_load_kw,
);
const scope = computed(() => street.value || focus.value || "上海市");
const outages = computed(() => dt.value === last);
const missing = computed(() =>
  slot.value ? snapshot.value?.missing_count : k.value.missing,
);
const ratio = (a, b) => (a == null || !b ? null : a / b);
const cards = computed(() => {
  const s = slot.value,
    d = k.value,
    n = s ? 1 : 12;
  return [
    [
      Grid2x2,
      "陆域网格",
      fmt(d.grid_count),
      "格",
      "有桩网格　" + fmt(d.grid_with_pile_count),
      "grid_count",
      "sh_grid_500m · 按 grid_id 计数，有桩指 pile_cnt > 0。",
    ],
    [
      PlugZap,
      "充电桩总数",
      fmt(d.pile_count),
      "根",
      "正常桩　" + fmt(d.normal_pile_count),
      "pile_count",
      "pile_info · 按 pile_id 计数，正常桩按 status 筛选。",
    ],
    [
      BatteryCharging,
      "额定容量",
      fmt(d.capacity_kw),
      "kW",
      "正常容量　" + fmt(d.normal_capacity_kw),
      "capacity_kw",
      "pile_info · Σ rated_power_kw，全量与正常口径相差 " +
        pct(ratio(d.capacity_kw - d.normal_capacity_kw, d.capacity_kw)) +
        "。",
    ],
    [
      Zap,
      s ? "充电负荷" : "日充电量",
      fmt(s ? load.value : d.energy_kwh),
      s ? "kW" : "kWh",
      "峰值　" + fmt(d.peak_load_kw) + " kW　" + clock(d.peak_slot),
      s ? "charge_load" : "energy_kwh",
      "power_15min · 分时功率按网格求和，日电量为 96 段功率之和 × 0.25 h。",
    ],
    [
      Gauge,
      s ? "当前负载率" : "日均负载率",
      pct(
        s
          ? ratio(load.value, d.capacity_kw)
          : ratio(d.avg_load_kw, d.capacity_kw),
      ),
      "",
      "峰值负载率　" + pct(d.peak_load_ratio),
      s ? "current_ratio" : "load_ratio",
      "power_15min / pile_info · 当前或日均功率 ÷ 总额定容量，日均功率按 96 段折算。",
    ],
    [
      TriangleAlert,
      s ? "时段缺测率" : outages.value ? "故障窗口缺测率" : "晚高峰缺测率",
      pct(ratio(missing.value, n * d.grid_count)),
      "",
      "有桩口径　" + pct(ratio(missing.value, n * d.grid_with_pile_count)),
      s ? "holes" : "missing",
      "power_15min · 有桩缺测格次 ÷ 全量或有桩应报格次。" +
        (s ? clock(s) : "17:00–19:45，共 12 个时段。"),
    ],
  ];
});
const lineage = computed(() => {
  const series = slot.value ? "ads_region_series" : "ads_kpi";
  return [
    ["ads_kpi", "dim_grid_capacity → ads_grid_heatmap → ads_district_supply"],
    ["ads_kpi", "dim_grid_capacity → ads_grid_heatmap → ads_district_supply"],
    ["ads_kpi", "dim_grid_capacity → ads_grid_heatmap → ads_district_supply"],
    [
      series,
      "dws_source → ads_grid_15min → ads_street_series → ads_region_series",
    ],
    [series, "ads_street_series → ads_region_series · 按容量加权"],
    [
      slot.value ? "ads_region_series" : "ads_quality",
      "dws_panel → ads_grid_15min → ads_street_series → ads_region_series",
    ],
  ];
});
const selection = computed(() =>
  inspect.value >= 0 ? cards.value[inspect.value] : null,
);
const options = ref([]);
watch(
  [dt, page, street],
  async () => {
    if (!historyPage.value && (!street.value || focus.value)) return;
    try {
      const r = await api("rankings/streets", { dt: dt.value, limit: 226 });
      options.value = r.items;
      if (street.value && !focus.value)
        focus.value =
          r.items.find((i) => i.jd_name === street.value)?.xzq_name || "";
    } catch {
      options.value = [];
    }
  },
  { immediate: true },
);
function filterStreet(event) {
  const name = event.target.value;
  const entry = options.value.find(
    (d) => d.jd_name === name && (!focus.value || d.xzq_name === focus.value),
  );
  if (entry) chooseStreet(entry);
  else street.value = "";
}
const supply = computed(() => (idle.value ? gap.value.idle : gap.value.items));
const state = () => ({
  dt: dt.value,
  focus: focus.value,
  street: street.value,
  grid: grid.value,
  metric: metric.value,
  mode: mode.value,
  slot: slot.value,
  view: expanded.value ? "map" : selection.value?.[5] || "",
});
function restore() {
  tour.value = false;
  path.value = location.pathname;
  expanded.value = false;
  inspect.value = -1;
  playing.value = false;
  const a = Object.fromEntries(new URLSearchParams(location.search));
  alertOrigin.value = null;
  trialQueue.value = 80;
  if (location.pathname === "/forecast" && a.slot == null) a.slot = 17;
  dt.value = dateList.includes(a.dt) ? a.dt : last;
  slot.value = Math.min(96, Math.max(0, parseInt(a.slot) || 0));
  focus.value = a.focus || "";
  street.value = a.street || "";
  grid.value = a.grid || "";
  mode.value = a.mode === "district" && !grid.value ? "district" : "grid";
  metric.value = a.metric || "energy_kwh";
  expanded.value = a.view === "map";
  if (path.value === "/")
    inspect.value = cards.value.findIndex((x) => x[5] === a.view);
  latest.value = readTurns(localStorage).at(-1);
}
restore();
function url(route, params) {
  const q = new URLSearchParams(
    Object.entries(params).filter(([, v]) => v !== "" && v != null),
  );
  return route + "?" + q;
}
function go(route, params = state()) {
  if (route === "/chat") sessionStorage.cpwReturn = path.value;
  else if (page.value !== "chat") delete params.view;
  if (route === "/forecast" && params.slot == null) params.slot = 17;
  window.history.pushState({}, "", url(route, params));
  restore();
}
function returnToBoard() {
  go(sessionStorage.cpwReturn || "/");
}
function chatLocate(a) {
  go("/", {
    dt: a.dt || dt.value,
    focus: a.focus || a.region || "",
    grid: a.grid,
    street: a.street,
    slot: a.slot ?? slot.value,
    metric: a.metric || metric.value,
  });
}
watch(state, () => {
  if (page.value !== "chat")
    window.history.replaceState({}, "", url(path.value, state()));
});
function chooseArea(name) {
  focus.value = focus.value === name ? "" : name;
  street.value = "";
  grid.value = "";
}
function clear() {
  focus.value = street.value = grid.value = "";
}
function chooseGrid(id) {
  alertOrigin.value = null;
  grid.value = id;
  mode.value = "grid";
}
function chooseStreet(d) {
  focus.value = d.xzq_name || focus.value;
  street.value = street.value === d.jd_name ? "" : d.jd_name;
  grid.value = "";
}
function locate(a) {
  if (rt.value) {
    go("/", {
      dt: live.value?.window_start?.slice(0, 10),
      slot: a.slot || liveSlot.value,
      grid: a.grid_id,
    });
    return;
  }
  if (a.slot) seek(a.slot);
  else if (!a.pile_cnt) seek(0);
  chooseGrid(a.grid_id);
  // Alert rows locate the target on the map but all four predictions share the original input.
  if (pred.value && a.horizon && a.grid_id) {
    alertOrigin.value = {
      dt: dt.value,
      grid: a.grid_id,
      input: a.slot - a.horizon,
      target: a.slot,
    };
  }
}
function seek(s) {
  alertOrigin.value = null;
  playing.value = false;
  slot.value = Math.min(96, Math.max(0, Math.round(+s)));
}
function selectMetric(i) {
  if (!home.value) go("/");
  inspect.value = inspect.value === i ? -1 : i;
  expanded.value = false;
}
function updateScale() {
  scale.value = Math.min(innerWidth / 1920, innerHeight / 1080);
}
function full() {
  document.fullscreenElement
    ? document.exitFullscreen()
    : document.documentElement.requestFullscreen();
}
function keydown(e) {
  if (e.key === "Escape") {
    if (tour.value) {
      endTour();
      return;
    }
    expanded.value = false;
    inspect.value = -1;
    grid.value = "";
    help.value = -1;
  }
}
updateScale();
let timer, heartbeat, fcTimer;
onMounted(() => {
  window.addEventListener("resize", updateScale);
  window.addEventListener("popstate", restore);
  window.addEventListener("keydown", keydown);
  timer = setInterval(
    refreshLive,
    window.location.port === "8198" ? 1000 : 4000,
  );
  heartbeat = setInterval(() => (now.value = Date.now()), 500);
  fcTimer = setInterval(refreshModel, 30000);
});
onBeforeUnmount(() => {
  clearInterval(timer);
  clearInterval(heartbeat);
  clearInterval(fcTimer);
});
let rtPending = false,
  fcSeq = 0;
async function refreshLive() {
  if (rtPending || page.value === "chat") return;
  rtPending = true;
  try {
    const d = await api("realtime/current");
    disconnected.value = false;
    live.value = d;
  } catch {
    disconnected.value = true;
  } finally {
    rtPending = false;
  }
}
async function refreshModel() {
  const seq = ++fcSeq;
  if (!home.value && !pred.value) return;
  try {
    const d = await model(dt.value, forecastModel.value);
    if (seq === fcSeq) {
      forecast.value = d;
      fcError.value = "";
    }
  } catch {
    if (seq === fcSeq) {
      forecast.value = null;
      fcError.value =
        dt.value === last
          ? "预测数据不可用，请检查服务"
          : "该日暂无预测，回放仅覆盖 9 月 7 日";
    }
  }
}
watch(
  [dt, page, forecastModel],
  () => {
    forecast.value = null;
    fcError.value = "";
    refreshModel();
    refreshLive();
  },
  { immediate: true },
);
function resource(deps, load, apply, clearValue) {
  let id = 0;
  watch(
    deps,
    async () => {
      const v = ++id;
      if (page.value === "chat") return;
      if (clearValue) clearValue();
      try {
        const d = await load();
        if (id === v) apply(d);
      } catch {
        if (id === v) apply(null);
      }
    },
    { immediate: true },
  );
}
resource(
  [dt, page],
  () => api("kpi", { dt: dt.value, slot: 0, mode: "history" }),
  (d) => {
    k.value = d || {};
    source.value =
      d?.meta?.source_mode === "fixture"
        ? "开发测试数据"
        : d?.meta?.source === "local_csv"
          ? "本地 ODS"
          : d?.meta?.source || "未连接";
    if (d?.meta?.fallback_count)
      source.value += " 回落 " + d.meta.fallback_count;
    dataErr.value = d ? "" : "历史数据不可用";
  },
  () => {
    k.value = {};
    dataErr.value = "";
  },
);
resource(
  [dt, page],
  () =>
    api("timeseries", {
      dt: dt.value,
      scope: "city",
      metrics: "charge_load,veh",
    }),
  (d) => (city.value = d ? pointList(d) : []),
  () => (city.value = []),
);
resource(
  [dt, page, focus, street],
  () =>
    scope.value === "上海市"
      ? null
      : api("timeseries", {
          dt: dt.value,
          scope: street.value ? "street" : "district",
          id: scope.value,
          metrics: "charge_load,veh",
        }),
  (d) => (curve.value = d ? pointList(d) : []),
  () => (curve.value = []),
);
resource(
  [dt, page, inspect, () => (inspect.value >= 3 ? slot.value : 0)],
  () =>
    api("rankings/districts", {
      dt: dt.value,
      metric: selection.value?.[5] || "energy_kwh",
      slot: slot.value,
      limit: 16,
    }),
  (d) => (areas.value = d?.items || []),
);
resource(
  [dt, page, focus],
  () =>
    api("rankings/streets", {
      dt: dt.value,
      district: focus.value,
      metric: "energy_kwh",
      limit: 10,
    }),
  (d) => (streets.value = d?.items || []),
  () => (streets.value = []),
);
resource(
  [dt, page],
  () => api("supply-demand/gaps", { dt: dt.value, limit: 50 }),
  (d) => (gap.value = d || {}),
  () => (gap.value = {}),
);
resource(
  [dt, page, grid],
  () =>
    grid.value
      ? api("grids/" + encodeURIComponent(grid.value), {
          dt: dt.value,
          slot: 0,
        })
      : null,
  (d) => {
    detail.value = d || { error: "网格数据不可用" };
    if (d) {
      focus.value = d.xzq_name;
      if (street.value !== d.jd_name) street.value = "";
    }
  },
  () => (detail.value = null),
);
let getFrame = frameCache(),
  playID = 0;
function params(s) {
  const fc = pred.value;
  const m =
    fc || rt.value
      ? "charge_load"
      : (s ? instant : daily)[metric.value]
        ? metric.value
        : s
          ? "charge_load"
          : "energy_kwh";
  return {
    dt: rt.value ? live.value?.window_start?.slice(0, 10) : dt.value,
    mode: mode.value,
    metric: m,
    slot: s,
    source: rt.value ? "realtime" : fc && s ? "forecast" : "history",
    ...(fc && s
      ? {
          model: forecastModel.value,
          release_id: forecast.value?.meta.release_id,
        }
      : {}),
  };
}
watch(
  [
    dt,
    page,
    mode,
    mapMetric,
    at,
    () =>
      rt.value
        ? live.value?.window_updated_at || live.value?.last_update
        : null,
    () => (pred.value ? forecast.value : null),
    fcError,
  ],
  async (_, old, onCleanup) => {
    let cancelled = false;
    onCleanup(() => (cancelled = true));
    mapErr.value = "";
    busy.value = false;
    loadingFrame.value = false;
    if (page.value === "chat") return;
    if (
      (rt.value && !live.value?.last_update) ||
      (pred.value && (!forecast.value || !at.value))
    ) {
      points.value = [];
      mapErr.value = rt.value
        ? "等待实时网格数据"
        : fcError.value
          ? "预测数据不可用"
          : !at.value
            ? "请选择预测时段"
            : "读取预测网格…";
      return;
    }
    if (rt.value || (pred.value && old?.[6] !== forecast.value))
      getFrame = frameCache();
    if (
      old?.[0] !== dt.value ||
      old?.[1] !== page.value ||
      old?.[2] !== mode.value
    )
      points.value = [];
    loadingFrame.value = true;
    const t = setTimeout(() => {
      if (!cancelled) busy.value = true;
    }, 250);
    try {
      const rows = await getFrame(params(at.value));
      if (!cancelled) points.value = rows;
    } catch {
      if (!cancelled) {
        if (!rt.value) points.value = [];
        mapErr.value = "地图数据不可用";
      }
    } finally {
      clearTimeout(t);
      if (!cancelled) {
        busy.value = false;
        loadingFrame.value = false;
      }
    }
  },
  { immediate: true },
);
watch([playing, dt, page, mode, metric], async () => {
  const v = ++playID;
  if (playing.value) alertOrigin.value = null;
  while (playing.value && v === playID) {
    const s = (slot.value % 96) + 1;
    try {
      await Promise.all([
        getFrame(params(s)),
        new Promise((resolve) => setTimeout(resolve, 800)),
      ]);
    } catch {
      if (v === playID) {
        mapErr.value = "下一帧不可用，播放已暂停";
        playing.value = false;
      }
      break;
    }
    if (v === playID && playing.value) slot.value = s;
  }
});
const rankValue = (v) =>
  selection.value && [4, 5].includes(inspect.value) ? pct(v) : fmt(v);
const swatches = ["#52dcca", "#ff8756", "#95adfa", "#ded6a0"];
</script>
<template>
  <Chat
    v-if="page === 'chat'"
    :context="{
      dt,
      district: focus,
      street,
      grid,
      slot,
      metric,
      forecast_model: forecastModel,
    }"
    @back="returnToBoard"
    @locate="chatLocate"
  />
  <div
    v-else
    class="stage"
    :class="{ showcase, touring: tour }"
    :style="{ transform: 'translate(-50%,-50%) scale(' + scale + ')' }"
    @click="help = -1"
  >
    <header>
      <div class="brand">
        <svg viewBox="0 0 48 48" aria-hidden="true">
          <path fill="#ffb46c" d="M6 13L25 3H43L33 14H22L14 24H2Z" />
          <path fill="#ff7036" d="M20 18H39L9 46L18 29H10Z" />
          <path fill="#ffad6b" d="M35 26L46 16L42 28L24 40Z" />
        </svg>
        <div>上海车桩网<small>充电服务运行监测</small></div>
      </div>
      <nav>
        <button
          v-for="[route, name, icon] in nav"
          :class="{ active: route === path }"
          @click="
            go(
              route,
              route === '/forecast' && !slot
                ? { ...state(), slot: 17 }
                : state(),
            )
          "
        >
          <component :is="icon" />{{ name }}
        </button>
      </nav>
      <span class="spacer"></span
      ><span class="state"
        ><i :class="{ waiting: disconnected || status !== '实时运行中' }"></i
        >{{ rt ? "实时流" : dataErr || source }} ·
        {{ disconnected ? "实时服务离线" : status }}</span
      >
      <label v-if="!rt" class="date"
        ><CalendarDays /><select v-model="dt" @change="playing = false">
          <option v-for="d in dateList">{{ d }}</option></select
        >{{ pred && !slot ? "前日末窗" : clock(slot) }}</label
      >
      <small v-else>{{ live?.window_start?.slice(0, 16) || "等待窗口" }}</small>
      <span v-if="tour" class="tourDate"
        >{{ dt }}　峰谷巡演　·　四时段统一色阶</span
      >
      <button
        class="tourLiveStart"
        v-if="
          home && showcase && live?.realtime && !tour && !selection && !expanded
        "
        @click="startTour"
        :disabled="preparing"
      >
        {{ preparing ? "载入中" : tourError ? "重试巡演" : "峰谷巡演" }}
      </button>
      <button class="full" @click="full" title="浏览器全屏"><Expand /></button>
    </header>
    <div class="kpis" v-if="!expanded && !rt && !pred">
      <div
        v-for="([icon, label, value, unit, sub, key, tip], i) in cards"
        :class="{ highlight: i === 3, selected: inspect === i }"
        @click="selectMetric(i)"
      >
        <MetricArt
          v-if="showcase"
          :index="i"
          :loads="loads"
          :slot="slot"
          :rows="city"
          :k="k"
        />
        <span
          ><component :is="icon" />{{ label
          }}<button
            class="help"
            :aria-label="label + '计算口径'"
            :aria-expanded="help === i"
            @click.stop="help = help === i ? -1 : i"
          >
            <CircleHelp /></button
        ></span>
        <strong
          >{{ value }} <small>{{ unit }}</small></strong
        ><small>{{ sub }}</small>
        <article v-if="help === i" class="tip">
          <b>{{ label }} · 计算口径</b>
          <p>{{ tip }}</p>
          <template v-if="k.meta?.source_mode === 'historical_ads'">
            <small>MySQL 结果表</small>
            <code>cpw_app.{{ lineage[i][0] }}</code>
            <small>Hive 上游</small>
            <code>{{ lineage[i][1] }}</code>
            <code
              >dt={{ dt.replaceAll("-", "")
              }}{{ slot && i >= 3 ? " · slot=" + slot : "" }}</code
            >
          </template>
          <small v-else>{{ dt }} · {{ source || "等待数据来源" }}</small>
        </article>
      </div>
    </div>
    <div
      class="workspace"
      :class="{ split: selection || rt || pred || historyPage, wide: expanded }"
    >
      <aside v-if="home && !selection && !expanded">
        <section class="panel rank">
          <h2><ChartBar />行政区排名 <small>日充电量 · kWh</small></h2>
          <button
            v-for="(d, i) in areas"
            class="rankrow"
            :class="{ picked: focus === d.xzq_name }"
            @click="chooseArea(d.xzq_name)"
          >
            <i>{{ String(i + 1).padStart(2, "0") }}</i>{{ d.xzq_name
            }}<span
              ><b
                :style="{ width: (100 * d.value) / areas[0].value + '%' }"
              ></b></span
            ><strong>{{ fmt(d.value) }}</strong>
          </button>
          <p v-if="!areas.length">暂无区排名</p>
        </section>
        <section class="panel structure">
          <h2><Layers3 />桩型结构 <small>数量 / 容量占比</small></h2>
          <div class="types">
            <span v-for="(d, i) in k.structure"
              ><i :style="{ background: swatches[i] }"></i>{{ d.kind }}</span
            >
          </div>
          <div
            class="stack"
            v-for="[key, label, total] in [
              ['n', '数量', k.pile_count],
              ['kw', '容量', k.capacity_kw],
            ]"
          >
            <small>{{ label }}</small><span
              v-for="(d, i) in k.structure"
              :title="d.kind + ' ' + pct(d[key] / total)"
              :style="{
                background: swatches[i],
                width: (100 * d[key]) / total + '%',
              }"
            ></span>
          </div>
          <p v-if="k.structure">
            交流桩数量占
            {{
              pct(
                k.structure.find((x) => x.kind === "交流")?.n / k.pile_count,
                1,
              )
            }}，容量占
            {{
              pct(
                k.structure.find((x) => x.kind === "交流")?.kw / k.capacity_kw,
                1,
              )
            }}
          </p>
        </section>
        <button class="ask panel" @click="go('/chat')">
          <Sparkles />
          <div>
            <b>智能问数</b
            ><small>{{
              latest?.conclusion || "查询区域、负荷与充电设施"
            }}</small>
          </div>
          <ArrowRight />
        </button>
      </aside>
      <CityMap
        :key="tour ? 'tour' : 'dashboard'"
        :showcase="showcase"
        :interactiveClock="home && (!selection || expanded) && mode === 'grid'"
        :loads="loads"
        :tour="tour"
        :tourTop="tourTop"
        @seek="seek"
        :class="{ stale: rt && (disconnected || status === '断流') }"
        :points="points"
        :mode="mode"
        :metric="mapMetric"
        :metrics="metrics"
        :focus="focus"
        :street="street"
        :grid="grid"
        :detail="detail"
        :forecast-page="pred"
        :outlook-context="{
          dt: rt ? live?.window_start?.slice(0, 10) : dt,
          slot: origin,
          queue: pred ? trialQueue : 80,
          official: pred ? officialQueue : 80,
          release: forecast?.meta?.release_id,
          preview: !!forecast?.placeholder,
        }"
        :slot="at"
        :expanded="expanded"
        :error="mapErr"
        :busy="busy"
        :source="
          pred
            ? forecast?.placeholder
              ? '占位预测'
              : !slot
                ? '首个目标窗 · 00:00 预测负荷'
                : '预测负荷'
            : rt
              ? disconnected
                ? '实时接口离线'
                : status
              : ''
        "
        @focus="chooseArea"
        @clear="clear"
        @grid="chooseGrid"
        @expand="tour ? endTour() : (expanded = !expanded)"
        @mode="
          (m) => {
            mode = m;
            grid = '';
          }
        "
        @metric="metric = $event"
      />
      <Scenes
        v-if="tour"
        :scenes="scenes"
        :slot="slot"
        :dt="dt"
        :load="load"
        :tour="true"
        :busy="loadingFrame"
        :error="mapErr"
        @jump="sceneJump"
        @end="endTour"
      />
      <template v-if="!expanded">
        <section class="panel inspect" v-if="selection">
          <h2>
            <component :is="selection[0]" />{{ selection[1]
            }}<span class="spacer"></span
            ><small
              >上海市　/　{{ dt }}　{{
                pred && !slot ? "前日末窗" : clock(slot)
              }}</small
            ><button class="tool" @click="inspect = -1">
              <ArrowLeft />返回大屏
            </button>
          </h2>
          <div class="summary">
            <strong>{{ selection[2] }} {{ selection[3] }}</strong
            ><b>{{ selection[4] }}</b>
            <p>{{ selection[6] }}</p>
          </div>
          <h3>
            行政区对比 <small>16 区　/　{{ selection[3] || "%" }}</small>
          </h3>
          <button
            class="rankrow"
            v-for="(d, i) in areas"
            :class="{ picked: focus === d.xzq_name }"
            @click="chooseArea(d.xzq_name)"
          >
            <i>{{ String(i + 1).padStart(2, "0") }}</i>{{ d.xzq_name
            }}<span
              ><b
                :style="{ width: (100 * d.value) / areas[0].value + '%' }"
              ></b></span
            ><strong>{{ rankValue(d.value) }} {{ selection[3] }}</strong>
          </button>
        </section>
        <Realtime
          v-else-if="rt"
          :live="live"
          :status="status"
          :error="disconnected"
          @locate="locate"
          @refresh="refreshLive"
        />
        <Forecast
          v-else-if="pred"
          :fc="forecast"
          :dt="dt"
          :slot="slot"
          :error="fcError"
          @queue="
            (q, base) => {
              trialQueue = q;
              officialQueue = base;
            }
          "
          @locate="locate"
          @slot="seek"
        />
        <aside v-else class="right">
          <section v-if="historyPage" class="panel week">
            <h2>
              <History />七日充电量<small>kWh</small>
              <div class="historyfilter">
                <select
                  :value="focus"
                  @change="chooseArea($event.target.value)"
                  aria-label="行政区筛选"
                >
                  <option value="">全市</option>
                  <option v-for="d in areas">{{ d.xzq_name }}</option></select
                ><select
                  :value="street"
                  @change="filterStreet"
                  aria-label="街道筛选"
                >
                  <option value="">全部街道</option>
                  <option
                    v-for="d in options.filter(
                      (x) => !focus || x.xzq_name === focus,
                    )"
                  >
                    {{ d.jd_name }}
                  </option>
                </select>
              </div>
            </h2>
            <div>
              <button
                v-for="d in k.week"
                @click="dt = d.dt"
                :class="{ picked: dt === d.dt }"
              >
                {{ fmt(d.kwh)
                }}<b
                  :style="{
                    height:
                      (d.kwh / Math.max(...k.week.map((x) => x.kwh))) * 86 +
                      'px',
                  }"
                ></b
                >{{ d.dt.slice(-5) }}
              </button>
            </div>
          </section>
          <section class="panel ranks">
            <h2>
              <MapPin />街道 TOP 10 <small>{{ focus || "全市" }} · kWh</small>
            </h2>
            <button
              v-for="(d, i) in streets"
              class="rankrow"
              :class="{ picked: street === d.jd_name }"
              @click="chooseStreet(d)"
            >
              <i>{{ String(i + 1).padStart(2, "0") }}</i>{{ d.jd_name
              }}<span
                ><b
                  :style="{ width: (100 * d.value) / streets[0].value + '%' }"
                ></b></span
              ><strong>{{ fmt(d.value) }}</strong>
            </button>
            <p v-if="!streets.length">暂无街道记录</p>
          </section>
          <section class="panel supply">
            <h2>
              <Scale />供需匹配
              <div class="seg">
                <button :class="{ chosen: !idle }" @click="idle = false">
                  缺口 50</button
                ><button :class="{ chosen: idle }" @click="idle = true">
                  空闲桩
                </button>
              </div>
            </h2>
            <div class="srow">
              <span>网格 ID</span><span>街道</span><span>桩数</span
              ><span>{{ idle ? "负载率" : "缺口分" }}</span>
            </div>
            <div class="tablebody">
              <button v-for="a in supply" class="srow" @click="locate(a)">
                <span>{{ a.grid_id }}</span><span>{{ a.jd_name }}</span
                ><span>{{ a.pile_cnt }}</span
                ><b>{{ idle ? pct(a.load_ratio) : fmt(a.gap_score, 2) }}</b>
              </button>
              <p v-if="!supply?.length">供需数据不可用</p>
            </div>
            <small>{{
              idle
                ? "日均负载率低于 1% 的有桩网格"
                : "无桩格充电车为零，改用车流计需求，压力取零。"
            }}</small>
          </section>
          <section class="panel quality">
            <h2>
              <Database />数据质量
              <small>{{
                k.meta?.source_mode === "historical_ads"
                  ? "ads_quality · ads_kpi"
                  : source
              }}</small>
            </h2>
            <p>
              {{ outages ? "故障窗口" : "晚高峰" }} 17:00–19:45　缺测 ≠ 实测零
            </p>
            <small
              >{{ dt }} · 全量与正常桩容量差
              {{
                pct(ratio(k.capacity_kw - k.normal_capacity_kw, k.capacity_kw))
              }}</small
            >
          </section>
        </aside></template
      >
    </div>
    <div
      class="footcharts"
      v-if="!expanded && !selection && !rt && !pred"
      :class="{ historyPage }"
    >
      <section class="panel curve">
        <h2>
          <ChartSpline />日内曲线 <small>{{ scope }}</small>
          <div class="keys"><i></i>负荷 kW<i></i>车辆 辆</div>
        </h2>
        <Plot
          v-if="trend.length"
          :dt="dt"
          :slot="slot"
          :rows="trend"
          @slot="seek"
        />
        <div v-else class="empty">暂无曲线数据</div>
      </section>
      <Scenes
        v-if="home && showcase && !live?.realtime"
        :preparing="preparing"
        :tourError="tourError"
        :scenes="scenes"
        :slot="slot"
        :dt="dt"
        :status="disconnected ? '接口离线' : status"
        @open="go('/realtime')"
        @start="startTour"
        @jump="sceneJump"
      />
      <Realtime
        v-else-if="home"
        :mini="true"
        :live="live"
        :status="status"
        :error="disconnected"
        @open="go('/realtime')"
      />
      <Forecast
        v-if="home"
        :mini="true"
        :fc="forecast"
        :slot="slot"
        :dt="dt"
        :error="fcError"
        @open="go('/forecast')"
        @slot="seek"
      />
      <section class="panel rank" v-if="historyPage">
        <h2><ChartBar />行政区日充电量 <small>kWh</small></h2>
        <div class="districts">
          <button
            v-for="d in areas"
            @click="chooseArea(d.xzq_name)"
            :class="{ picked: d.xzq_name === focus }"
          >
            {{ d.xzq_name }} <strong>{{ fmt(d.value) }}</strong>
          </button>
        </div>
      </section>
    </div>
    <footer v-if="!rt && !tour">
      <button class="tool" :class="{ picked: !slot }" @click="seek(0)">
        {{ pred ? "前日末窗" : "全天" }}
      </button>
      <button @click="seek(slot > 1 ? slot - 1 : 96)" title="上一时段">
        <StepBack /></button
      ><button
        class="play"
        @click="playing = !playing"
        :title="playing ? '暂停' : '播放'"
      >
        <Pause v-if="playing" /><Play v-else /></button
      ><button @click="seek((slot % 96) + 1)" title="下一时段">
        <StepForward />
      </button>
      <b>{{ pred && !slot ? "前日末窗" : clock(slot) }}</b>
      <div class="timeline">
        <div v-if="showcase && home && !selection" class="cuePoints">
          <button
            v-for="d in scenes"
            @click="sceneJump(d.slot)"
            :style="{ left: (100 * (d.slot - 1)) / 95 + '%' }"
            :title="d.name + ' ' + clock(d.slot) + ' · ' + fmt(d.v) + ' kW'"
          ></button>
        </div>
        <div
          class="track"
          :style="{ '--pos': Math.max(0, ((slot - 1) / 95) * 100) + '%' }"
        >
          <div v-if="outages"></div>
        </div>
        <input
          type="range"
          min="1"
          max="96"
          :value="slot || 1"
          @click="!slot && seek(1)"
          @input="seek($event.target.value)"
          @pointerdown="playing = false"
          aria-label="时间轴"
        />
        <div class="ticks">
          <button v-for="i in 13" @click="seek(Math.min(96, (i - 1) * 8 + 1))">
            {{ i === 13 ? "24:00" : clock((i - 1) * 8 + 1) }}
          </button>
        </div>
      </div>
      <button v-if="outages" class="outage" @click="seek(69)">
        <i></i>故障窗口　17:00 – 19:45</button
      ><small v-else>15 分钟 / 帧</small>
    </footer>
  </div>
</template>
