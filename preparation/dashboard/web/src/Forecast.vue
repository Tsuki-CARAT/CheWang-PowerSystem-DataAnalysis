<script setup>
import { forecastModel, chooseForecast } from "./forecastSelection";
import { computed, ref, watch } from "vue";
import {
  ChartNoAxesCombined,
  SlidersHorizontal,
  Check,
  ArrowUpRight,
} from "lucide-vue-next";
import { api, fmt, pct, clock, forecastLevel } from "./api";
import Plot from "./Plot.vue";
const p = defineProps(["fc", "slot", "dt", "mini", "error", "tick"]);
const emit = defineEmits(["slot", "locate", "open", "queue"]);
const over = ref(90),
  queue = ref(80),
  rules = ref(false),
  unread = ref(false),
  list = ref([]),
  windows = ref([]),
  loading = ref(false),
  err = ref(""),
  ack = ref(JSON.parse(localStorage.cpwAck || "{}")),
  filter = ref(0);
let version = 0;

const managed = import.meta.env.VITE_P4_MANAGED === "1";
const active = ref(80),
  revision = ref(0),
  serial = ref(0),
  busy = ref(false);
const operator = ref(localStorage.getItem("cpwP4Actor") || "dashboard");
const note = ref(""),
  logView = ref(null),
  history = ref([]),
  more = ref(false);
const trial = computed(() => queue.value !== active.value);
watch([queue, active], () => emit("queue", queue.value, active.value), {
  immediate: true,
});
function actor() {
  const name = operator.value.trim();
  if (!/^[A-Za-z0-9_.一-龥-]{1,32}$/.test(name)) {
    note.value = "操作人需为 1–32 位中文、字母、数字或 ._-";
    return null;
  }
  localStorage.setItem("cpwP4Actor", name);
  return { operator: name, revision: revision.value };
}
function failure(e) {
  note.value =
    e.status === 409
      ? "规则或已读状态已变化，已重新查询"
      : e.status === 403
        ? "请使用本机预警管理入口"
        : "操作未确认，请刷新核对";
  if (e.status === 409) {
    queue.value = active.value;
    serial.value++;
  }
}
async function persist() {
  const by = actor(),
    percent = queue.value;
  if (
    !by ||
    busy.value ||
    !trial.value ||
    !Number.isInteger(percent) ||
    percent < 1 ||
    percent > 100
  )
    return;
  if (
    !window.confirm(
      "将本机 v5 和 full82 的排队阈值从 " +
        active.value +
        "% 改为 " +
        percent +
        "%？新规则的预警将重新标为未读。",
    )
  )
    return;
  busy.value = true;
  try {
    const saved = await api("forecast/policy", {}, { ...by, percent }, "PATCH");
    revision.value = saved.revision;
    queue.value = active.value = Math.round(saved.official_queue * 100);
    serial.value++;
    note.value = "已保存 " + active.value + "% · 第 " + revision.value + " 版";
  } catch (e) {
    failure(e);
  } finally {
    busy.value = false;
  }
}
function readFlag(a) {
  return managed ? !!a.confirmation?.read : !!ack.value[a.key];
}
async function updateFlag(a) {
  if (busy.value || trial.value || loading.value || !revision.value) return;
  const by = actor();
  if (!by) return;
  busy.value = true;
  try {
    const res = await api(
      "forecast/confirmations",
      {},
      {
        ...by,
        model: forecastModel.value,
        release_id: p.fc.meta.release_id,
        day: p.dt,
        origin: p.slot,
        target: a.slot,
        grid: a.grid_id,
        read: !readFlag(a),
        version: a.confirmation?.version || 0,
      },
      "PATCH",
    );
    const row = list.value.find(
      (x) => x.grid_id === a.grid_id && x.slot === a.slot,
    );
    if (
      row &&
      revision.value === by.revision &&
      alerts.value.some((x) => x.key === a.key)
    )
      row.confirmation = res;
    note.value = res.read ? "已确认 " + a.grid_id : "已恢复未读 " + a.grid_id;
  } catch (e) {
    failure(e);
  } finally {
    busy.value = false;
  }
}
async function audit(older = false) {
  try {
    const data = await api(
      "forecast/audit",
      older ? { before: history.value.at(-1).id } : {},
    );
    history.value = older ? [...history.value, ...data.items] : data.items;
    more.value = data.more;
    if (!logView.value.open) logView.value.showModal();
  } catch {
    note.value = "操作记录读取失败";
  }
}

const labels = {
  normal: "正常",
  queue: "排队",
  overload: "过载",
  missing: "缺失",
};
watch(
  () => [p.slot, p.fc, p.dt, over.value, queue.value, p.mini, serial.value],
  async () => {
    const v = ++version;
    list.value = [];
    filter.value = 0;
    windows.value = [];
    err.value = "";
    loading.value = false;
    if (!p.fc) return;
    if (!(queue.value >= 1 && queue.value <= 100)) {
      err.value = "排队阈值应为 1% 至 100%";
      return;
    }
    loading.value = true;
    try {
      const res = await api("forecast/alerts", {
        date: p.dt,
        model: forecastModel.value,
        dt: p.dt,
        slot: p.slot,
        horizon: 4,
        mode: trial.value ? "trial" : "official",
        overload: over.value / 100,
        queue: managed && !trial.value ? undefined : queue.value / 100,
      });
      if (v !== version) return;
      if (managed) {
        const t = res.thresholds;
        if (!t?.revision || !(t.official_queue > 0 && t.official_queue <= 1))
          throw Error("规则读取失败");
        const percent = Math.round(t.official_queue * 100);
        if (trial.value && revision.value !== t.revision) {
          note.value = "规则已变化，已取消旧试算";
          queue.value = active.value = percent;
          revision.value = t.revision;
          serial.value++;
          return;
        }
        if (!trial.value) queue.value = active.value = percent;
        revision.value = t.revision;
      }
      if (
        !p.fc.placeholder &&
        (res.meta.placeholder !== false ||
          res.meta.source_mode !== p.fc.meta.source_mode ||
          res.meta.model_version !== p.fc.meta.model_version ||
          res.meta.status !== "ok" ||
          !res.meta.release_id ||
          res.meta.release_id !== p.fc.meta.release_id ||
          res.date !== p.dt ||
          res.slot !== p.slot ||
          res.windows?.length !== 4 ||
          res.thresholds?.queue !== queue.value / 100 ||
          res.thresholds?.overload !== 0.9 ||
          res.thresholds?.trial !== trial.value ||
          res.total !== res.items?.length ||
          res.windows.some(
            (w, i) => w.slot !== p.slot + i + 1 || !labels[w.level],
          ))
      ) {
        err.value = "预警来源、时段或阈值不匹配";
        return;
      }
      windows.value = res.windows || [];
      list.value = res.items || res.alerts || [];
    } catch (e) {
      if (v === version)
        err.value = e.status === 422 ? "请检查试算阈值" : "预警数据不可用";
    } finally {
      if (v === version) loading.value = false;
    }
  },
  { immediate: true },
);
const alerts = computed(() =>
  list.value
    .map((a) => {
      const level = forecastLevel(a, over.value / 100, queue.value / 100);
      return {
        ...a,
        level,
        key: [
          p.fc?.meta?.release_id || p.fc?.model_version,
          p.dt,
          p.slot,
          a.horizon,
          a.slot,
          a.grid_id,
          level,
          over.value,
          queue.value,
        ].join("-"),
      };
    })
    .filter(
      (a) =>
        a.slot > p.slot &&
        a.slot <= p.slot + 4 &&
        ["overload", "queue"].includes(a.level),
    ),
);
const shown = computed(() =>
  alerts.value.filter(
    (a) =>
      (!filter.value || a.slot === filter.value) &&
      (!unread.value || !readFlag(a)),
  ),
);
const cards = computed(() =>
  Array.from({ length: 4 }, (_, i) => {
    const slot = p.slot + i + 1;
    const row = windows.value[i];
    if (loading.value || err.value)
      return { slot, status: loading.value ? "读取中" : "不可用", count: null };
    if (slot > 96)
      return { slot, status: "缺失", count: null, reason: "超出回放日" };
    if (row)
      return {
        slot,
        status: labels[row.level],
        count: row.status === "missing" ? null : row.count,
        reason:
          row.status === "missing"
            ? "无可用数据"
            : `资料不全 ${row.incomplete ?? 0} 格，过载 ${row.overload}，排队 ${row.queue}，双命中 ${row.both}，同格去重`,
      };
    // Legacy preview returns only alert rows, never use that fallback for the official service.
    const rows = alerts.value.filter((a) => a.slot === slot);
    const missing =
      !p.fc?.placeholder ||
      p.fc?.points?.find((r) => r.slot === slot)?.pred_kw == null;
    return {
      slot,
      count: missing ? null : rows.length,
      status: missing
        ? "缺失"
        : rows.some((a) => a.level === "overload")
          ? "过载"
          : rows.length
            ? "排队"
            : "正常",
    };
  }),
);
const ackError = ref(false);
async function confirm(a) {
  if (managed) return updateFlag(a);
  ackError.value = false;
  if (!p.fc.placeholder && a.alert_id) {
    try {
      await api(
        "alerts/" + encodeURIComponent(a.alert_id) + "/ack",
        {},
        { acknowledged_by: "dashboard" },
        "PATCH",
      );
    } catch {
      ackError.value = true;
      return;
    }
  }
  ack.value[a.key] = true;
  localStorage.cpwAck = JSON.stringify(ack.value);
}
const scores = [
  ["wape", "WAPE"],
  ["mae_kw", "MAE"],
  ["rmse_kw", "RMSE"],
];
const score = (k, v) =>
  v == null ? "—" : k === "wape" ? pct(v) : fmt(v, 2) + " kW";
</script>
<template>
  <section class="panel forecast" :class="{ mini }">
    <h2>
      <ChartNoAxesCombined />预测预警
      <select
        v-if="!mini"
        class="forecast-pick"
        aria-label="预测及问数模型"
        :value="forecastModel"
        @change="chooseForecast($event.target.value)"
      >
        <option value="v5">正式 v5</option>
        <option value="full82">实验 full82</option>
      </select>
      <small v-if="mini && fc && !fc.placeholder" class="mini-model"
        >{{ fc.meta.model || fc.meta.model_version }} · 输入
        {{ !slot ? "前日末窗" : clock(slot) }}</small
      >
      <em v-if="fc?.placeholder">占位预测 · placeholder</em
      ><span class="spacer"></span>
      <small
        v-if="mini && fc?.meta.generated_at && !fc.placeholder"
        title="预测归档生成时间"
        >归档
        {{
          new Date(fc.meta.generated_at).toLocaleString("zh-CN", {
            timeZone: "Asia/Shanghai",
            month: "2-digit",
            day: "2-digit",
            hour: "2-digit",
            minute: "2-digit",
          })
        }}</small
      >
      <button v-if="mini" class="link" @click="emit('open')">
        查看详情<ArrowUpRight /></button
      ><small v-else
        >{{ fc?.meta.model || fc?.meta.model_version || fc?.model_version }}　{{
          fc?.meta.generated_at
            ? new Date(fc.meta.generated_at).toLocaleString("zh-CN")
            : ""
        }}</small
      >
    </h2>
    <template v-if="fc">
      <div class="predict-body">
        <div class="forecast-chart">
          <div class="keys">
            <i></i>实际 kW <i></i>预测 kW <i></i>误差带
            <small v-if="mini && !fc.placeholder">{{
              forecastModel === "full82" ? "区间合计" : "P05–P95"
            }}</small>
            <span class="spacer"></span
            ><small v-if="!mini">全市负荷 · 提前 15 分钟</small>
          </div>
          <Plot
            :rows="fc.points"
            :slot="slot"
            :dt="dt"
            :forecast="true"
            :big="!mini"
            @slot="emit('slot', $event)"
          />
        </div>
        <div class="scores">
          <div v-if="mini" class="score-labels">
            <span>指标</span><span>模型</span
            ><span title="grid_slot_mean">基线</span>
          </div>
          <div v-for="[k, label] in scores" :key="k">
            <span>{{ label }}</span><b>{{ score(k, fc.metrics?.[k]) }}</b
            ><small
              ><template v-if="!mini">基线　</template
              >{{
                score(k, fc.baseline?.[k] ?? fc.metrics?.["baseline_" + k])
              }}</small
            >
          </div>
        </div>
      </div>
      <template v-if="!mini">
        <p>
          {{ fc.meta.interval_method }}
          <span v-if="fc.metrics?.n">
            · {{ fmt(fc.metrics.n) }} 个可评分点</span
          >
          <span v-if="!fc.placeholder"> · 基线 grid_slot_mean</span>
          {{ fc.placeholder ? " · 仅供联调" : "" }}
        </p>
        <h3>
          未来一小时
          <small
            v-if="
              forecastModel === 'full82' && windows.some((w) => w.incomplete)
            "
            title="存在缺测，仅汇总可确定的命中"
            >含缺测</small
          >
          <em v-if="trial">阈值试算 · 不修改正式规则</em
          ><em v-if="ackError">确认失败</em>
          <b>{{
            err ||
            (loading
              ? "读取中…"
              : slot === 96
                ? "超出回放日"
                : alerts.length + " 条预警")
          }}</b><span class="spacer"></span
          ><label><input type="checkbox" v-model="unread" /> 仅未读</label
          ><button class="tool" @click="rules = !rules">
            <SlidersHorizontal />规则
          </button>
        </h3>
        <div v-if="rules && !managed" class="rule">
          预测负荷 ＞ 容量 ×
          <input
            type="number"
            min="0"
            max="200"
            v-model.number.lazy="over"
            disabled
            title="正式 P0 固定为 90%"
          />%（P0 固定）　预测充电车 ＞ 桩数 ×
          <input type="number" min="1" max="100" v-model.number.lazy="queue" />%
          <small>默认 80%，调整仅用于本次试算</small>
        </div>
        <div v-else-if="rules" class="rule p4-editor">
          <label
            >过载 ＞ 容量 ×
            <input
              type="number"
              v-model.number.lazy="over"
              disabled
              title="固定 90%"
            />%</label
          >
          <label
            >排队 ＞ 桩数 ×
            <input
              aria-label="排队阈值"
              type="number"
              min="1"
              max="100"
              step="1"
              :disabled="busy"
              v-model.number.lazy="queue"
            />%</label
          >
          <template v-if="managed">
            <small>当前 {{ active }}% · v5 与 full82 共用</small>
            <div class="p4-actions">
              <label
                >操作人
                <input
                  aria-label="操作人"
                  v-model.trim="operator"
                  maxlength="32"
                  :disabled="busy"
              /></label>
              <button
                class="tool"
                :disabled="busy || !trial"
                @click="queue = active"
              >
                取消试算
              </button>
              <button
                class="tool"
                :disabled="busy || queue === 80"
                @click="queue = 80"
              >
                默认 80%
              </button>
              <button
                class="tool p4-save"
                :disabled="
                  busy ||
                  loading ||
                  !revision ||
                  !trial ||
                  !!err ||
                  !Number.isInteger(queue)
                "
                @click="persist"
              >
                保存规则
              </button>
              <button class="link" @click="audit(false)">操作记录</button>
            </div>
          </template>
        </div>
        <dialog ref="logView" class="p4-log" v-if="managed">
          <header>
            预测预警 · 本机操作记录
            <button class="link" @click="logView.close()">关闭</button>
          </header>
          <p v-if="!history.length">暂无操作记录</p>
          <div v-for="r in history" :key="r.id">
            <small
              >{{ new Date(r.at).toLocaleString("zh-CN") }}　{{
                r.operator
              }}　规则版本 {{ r.revision }}</small
            >
            <strong v-if="r.action === 'threshold'"
              >排队阈值　{{ r.previous }} → {{ r.current }}</strong
            >
            <strong v-else
              >{{ r.action === "confirm" ? "确认已读" : "恢复未读" }} ·
              {{ r.model }} · {{ r.day }} · 网格 {{ r.grid }} · slot{{
                r.origin
              }}
              → {{ r.target }}</strong
            >
          </div>
          <button v-if="more" class="link" @click="audit(true)">
            更早记录
          </button>
        </dialog>
      </template>
      <div v-if="managed && note" role="status" class="p4-status">
        {{ note }}
      </div>
      <div class="windows" aria-label="未来四时段预警">
        <button
          v-for="a in cards"
          :key="a.slot"
          :title="err || a.reason || a.status"
          :disabled="a.count == null"
          :class="[a.status, { active: !mini && filter === a.slot }]"
          @click="
            mini ? emit('open') : (filter = filter === a.slot ? 0 : a.slot)
          "
        >
          <span>{{ a.slot <= 96 ? clock(a.slot) : "次日" }}</span>
          <strong>{{ a.status }}</strong>
          <span v-if="a.count != null">{{ a.count }} 条</span>
        </button>
      </div>
      <template v-if="!mini">
        <div class="tablehead">
          <span>时段</span><span>类型</span><span>网格 ID</span><span>街道</span
          ><span>预测值 / {{ over }}% 容量或 {{ queue }}% 桩数</span
          ><span>状态</span>
        </div>
        <div class="tablebody">
          <div v-if="!shown.length" class="empty">
            {{
              err ||
              (loading
                ? "正在读取预警…"
                : slot === 96
                  ? "已到回放日末，暂无次日预测"
                  : "当前筛选下无预警")
            }}
          </div>
          <div
            v-for="a in shown"
            :key="a.key"
            class="alertrow"
            @click="emit('locate', a)"
          >
            <b>{{ clock(a.slot) }}</b><span :class="a.level">{{
              a.overload && a.queue
                ? "双重风险"
                : a.level === "overload"
                  ? "● 过载"
                  : "● 排队"
            }}</span
            ><span>{{ a.grid_id }}</span
            ><span>{{ a.jd_name || "—" }}</span
            ><b>{{
              a.level === "overload"
                ? fmt(a.pred_kw, 1) +
                  " / " +
                  fmt((a.capacity_kw * over) / 100, 1) +
                  " kW"
                : fmt(a.pred_veh, 1) +
                  " / " +
                  fmt((a.pile_cnt * queue) / 100, 1) +
                  " 辆"
            }}</b
            ><button
              class="link"
              :disabled="managed ? trial || busy : ack[a.key]"
              :title="
                managed
                  ? trial
                    ? '试算预警不能确认'
                    : readFlag(a)
                      ? a.confirmation.operator + ' 已确认，点击恢复未读'
                      : '确认此预警'
                  : ''
              "
              @click.stop="confirm(a)"
            >
              {{ managed && trial ? "试算" : readFlag(a) ? "已读" : "确认" }}
            </button>
          </div>
        </div>
      </template>
    </template>
    <div v-else class="empty">
      {{ error || "正在读取预测…" }}
    </div>
  </section>
</template>

<style scoped>
.p4-editor {
  flex-wrap: wrap;
  font-size: 14px;
  gap: 6px 14px;
}
.p4-editor label {
  white-space: nowrap;
}
.p4-editor input[type="number"] {
  width: 60px;
}
.p4-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  flex-wrap: wrap;
}
.p4-actions .tool {
  padding: 5px 10px;
  border: 1px solid #385675;
  border-radius: 5px;
}
.p4-actions .p4-save:not(:disabled) {
  background: #2363aa;
  color: white;
}
.p4-actions button:disabled {
  opacity: 0.48;
  cursor: default;
}
.p4-status {
  font-size: 13px;
  color: #89dec9;
  line-height: 1.6;
}
.p4-log {
  width: min(580px, 90vw);
  max-height: 68vh;
  overflow: auto;
  background: #101e32;
  color: #edf4ff;
  border: 1px solid #35597c;
  border-radius: 12px;
  padding: 0 22px 20px;
  margin: auto;
}
.p4-log::backdrop {
  background: #030a19ad;
}
.p4-log header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 18px 12px;
  font-size: 18px;
  position: sticky;
  top: 0;
  background: #101e32;
}
.p4-log div {
  padding: 12px;
  border-top: 1px solid #284460;
}
.p4-log strong {
  display: block;
  margin-top: 5px;
  font-size: 15px;
}
.p4-log small {
  color: #a6c2dc;
}
</style>
