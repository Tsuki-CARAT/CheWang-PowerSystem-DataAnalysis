<script setup>
import {
  computed,
  ref,
  shallowRef,
  watch,
  onBeforeUnmount,
  onMounted,
} from "vue";
import { api, clock, fmt, last } from "./api";
import { checkOutlook, pointLabel, pointReason } from "./outlook.js";

const props = defineProps(["grid", "context"]);
import { forecastModel as model, chooseForecast } from "./forecastSelection";
const report = shallowRef(null);
const message = ref("");
const retry = ref(0);
let refreshTimer;
onMounted(() => {
  refreshTimer = setInterval(() => {
    if (report.value) retry.value++;
  }, 30000);
});
onBeforeUnmount(() => clearInterval(refreshTimer));
const query = computed(() => {
  const { dt, slot, queue, release } = props.context;
  return {
    dt,
    slot,
    model: model.value,
    queue: queue / 100,
    mode: queue === (props.context.official ?? 80) ? "official" : "trial",
    release_id: release,
  };
});
const errors = {
  404: "该网格没有四步预测，仅覆盖有桩网格",
  409: "发布版本不一致，请刷新后重试",
  422: "输入时段或阈值无效",
  503: "所选预测存档暂不可用",
};
// Refresh on each selection; never reuse a previous grid, release or trial response.
watch(
  [
    () => JSON.stringify(query.value),
    () => props.grid,
    () => props.context.preview,
    retry,
  ],
  async ([, grid], _, invalidate) => {
    const params = query.value;
    let obsolete = false;
    invalidate(() => {
      obsolete = true;
    });
    report.value = null;
    message.value = "";
    if (props.context.preview) {
      message.value = "预览数据不提供正式四步预测";
      return;
    }
    if (params.dt !== last) {
      message.value = "仅提供 2026-09-07 的四步预测";
      return;
    }
    if (!(params.queue > 0 && params.queue <= 1)) {
      message.value = "请检查排队阈值";
      return;
    }
    try {
      const data = await api(
        "forecast/grids/" + encodeURIComponent(grid) + "/outlook",
        params,
      );
      if (obsolete) return;
      if (!checkOutlook(data, grid, params)) {
        message.value = "来源、版本、时段或阈值未通过核对";
        return;
      }
      report.value = data;
    } catch (e) {
      if (!obsolete)
        message.value =
          errors[e.status] ||
          (e.name === "TimeoutError" ? "预测请求超时" : "四步预测读取失败");
    }
  },
  { immediate: true },
);
</script>

<template>
  <section class="grid-outlook">
    <div class="model-switch">
      <button
        v-for="[key, title] in [
          ['v5', '正式 v5'],
          ['full82', '实验 full82'],
        ]"
        :key="key"
        :aria-pressed="model === key"
        @click="chooseForecast(key)"
        title="同步切换大屏与智能问数"
      >
        {{ title }}
      </button>
      <span>{{ context.dt }}</span>
    </div>
    <div v-if="report" class="trajectory">
      <div class="input-label">
        输入 {{ report.slot ? clock(report.slot) : "前日 23:45" }}（slot{{
          report.slot
        }}）· 起报 {{ report.issued_at.slice(11, 16) }}
        <b>{{ report.thresholds.trial ? "阈值试算 · 未保存" : "正式阈值" }}</b>
      </div>
      <div class="thresholds">
        过载 ＞ {{ fmt(report.thresholds.overload_kw, 2) }} kW（容量 90%）　
        排队 ＞ {{ fmt(report.thresholds.queue_vehicles, 2) }} 辆（桩数
        {{ fmt(report.thresholds.queue * 100, 2) }}%）
      </div>
      <div class="step-row step-head">
        <span>目标时间</span><span>负荷 kW</span><span>充电车辆</span
        ><span>预警</span>
      </div>
      <div class="step-row" v-for="point in report.points" :key="point.horizon">
        <b>{{ point.slot == null ? "次日" : clock(point.slot) }}</b>
        <b>{{ fmt(point.pred_kw, 2) }}</b>
        <b>{{ fmt(point.pred_veh, 2) }}</b>
        <strong :class="point.level">{{ pointLabel(point) }}</strong>
        <small>{{ pointReason(point) }}</small>
      </div>
      <small
        v-if="
          report.points[0].lower_kw != null && report.points[0].upper_kw != null
        "
      >
        首步误差带　{{ fmt(report.points[0].lower_kw, 2) }} –
        {{ fmt(report.points[0].upper_kw, 2) }} kW · P05–P95
      </small>
      <code :title="report.meta.generated_at || report.meta.served_at"
        >{{ report.meta.release_id
        }}<template v-if="report.meta.generated_at || report.meta.served_at">
          · {{ report.meta.generated_at ? "归档" : "查询" }}
          {{
            new Date(
              report.meta.generated_at || report.meta.served_at,
            ).toLocaleString("zh-CN", {
              timeZone: "Asia/Shanghai",
              month: "2-digit",
              day: "2-digit",
              hour: "2-digit",
              minute: "2-digit",
            })
          }}</template
        ></code
      >
    </div>
    <div v-else class="outlook-message" role="status">
      {{ message || "读取四步预测…" }}
      <button
        v-if="message && context.dt === last && !context.preview"
        class="link"
        @click="retry++"
      >
        重试
      </button>
    </div>
  </section>
</template>
