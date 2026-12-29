<script setup>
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
const emit = defineEmits(["slot", "locate", "open"]);
const over = ref(90),
  queue = ref(80),
  rules = ref(false),
  unread = ref(false),
  list = ref([]),
  err = ref(false),
  ack = ref(JSON.parse(localStorage.cpwAck || "{}")),
  filter = ref(0);
let version = 0;
watch(
  () => [p.slot, p.fc, p.dt, over.value, queue.value, p.mini],
  async () => {
    const v = ++version;
    list.value = [];
    filter.value = 0;
    err.value = false;
    if (!p.fc || p.mini) return;
    try {
      const res = await api("forecast/alerts", {
        date: p.dt,
        dt: p.dt,
        slot: p.slot,
        horizon: 4,
        mode: queue.value === 80 ? "official" : "trial",
        overload: over.value / 100,
        queue: queue.value / 100,
      });
      if (v === version) list.value = res.items || res.alerts || [];
    } catch {
      if (v === version) {
        err.value = true;
      }
    }
  },
  { immediate: true },
);
const trial = computed(() => queue.value !== 80);
const alerts = computed(() =>
  list.value
    .map((a) => {
      const level = forecastLevel(a, over.value / 100, queue.value / 100);
      return { ...a, level, key: [p.fc?.meta?.release_id || p.fc?.model_version, p.dt, p.slot, a.horizon, a.slot, a.grid_id, level, over.value, queue.value].join("-") };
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
      (!unread.value || !ack.value[a.key]),
  ),
);
const cards = computed(() =>
  Array.from({ length: 4 }, (_, i) => {
    const slot = p.slot + i + 1,
      rows = alerts.value.filter((a) => a.slot === slot),
      missing =
        err.value ||
        p.fc?.points?.find((r) => r.slot === slot)?.pred_kw == null;
    return {
      slot,
      count: rows.length,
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
      <ChartNoAxesCombined />预测预警 <em v-if="fc?.placeholder">占位预测</em
      ><span class="spacer"></span
      ><button v-if="mini" class="link" @click="emit('open')">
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
      <div class="keys">
        <i></i>实际 kW <i></i>预测 kW <i></i>误差带 <span class="spacer"></span
        ><small v-if="mini">{{ fc.meta.model || fc.meta.model_version }}</small
        ><small v-else>全市负荷 · 提前 15 分钟</small>
      </div>
      <Plot
        :rows="fc.points"
        :slot="slot"
        :dt="dt"
        :forecast="true"
        :big="!mini"
        @slot="emit('slot', $event)"
      />
      <div class="scores">
        <div v-for="[k, label] in scores">
          {{ label }} <b>{{ score(k, fc.metrics?.[k]) }}</b><small v-if="!mini"
            >基线　{{
              score(k, fc.baseline?.[k] ?? fc.metrics?.["baseline_" + k])
            }}</small
          >
        </div>
      </div>
      <template v-if="!mini">
        <p>
          {{ fc.meta.interval_method }}
          {{ fc.placeholder ? " · 仅供联调" : "" }}
        </p>
        <h3>
          未来一小时 <em v-if="trial">阈值试算 · 不修改正式规则</em><em v-if="ackError">确认失败</em>
          <b>{{ alerts.length }} 条预警</b><span class="spacer"></span
          ><label><input type="checkbox" v-model="unread" /> 仅未读</label
          ><button class="tool" @click="rules = !rules">
            <SlidersHorizontal />规则
          </button>
        </h3>
        <div v-if="rules" class="rule">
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
        <div class="windows">
          <button
            v-for="a in cards"
            :class="[a.status, { active: filter === a.slot }]"
            @click="filter = filter === a.slot ? 0 : a.slot"
          >
            {{ a.slot <= 96 ? clock(a.slot) : "次日" }}　{{ a.status }}
            {{ a.status === "缺失" ? "" : a.count + " 条" }}
          </button>
        </div>
        <div class="tablehead">
          <span>时段</span><span>类型</span><span>网格 ID</span><span>街道</span
          ><span>预测值 / {{ over }}% 容量或 {{ queue }}% 桩数</span
          ><span>状态</span>
        </div>
        <div class="tablebody">
          <div v-if="!shown.length" class="empty">
            {{ err ? "预警数据不可用" : "当前筛选下无预警" }}
          </div>
          <div
            v-for="a in shown"
            :key="a.key"
            class="alertrow"
            @click="emit('locate', a)"
          >
            <b>{{ clock(a.slot) }}</b><span :class="a.level">{{
              a.level === "overload" ? "● 过载" : "● 排队"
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
              :disabled="ack[a.key]"
              @click.stop="confirm(a)"
            >
              {{ ack[a.key] ? "已读" : "确认" }}
            </button>
          </div>
        </div>
      </template>
    </template>
    <div v-else class="empty">
      {{ error ? "预测数据不可用" : "正在读取预测…" }}
    </div>
  </section>
</template>
