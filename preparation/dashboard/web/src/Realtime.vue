<script setup>
import { ref, watch, computed } from "vue";
import { Radio, ArrowUpRight } from "lucide-vue-next";
import { api, fmt, pct } from "./api";
const p = defineProps(["live", "status", "mini", "offline", "error"]);
const emit = defineEmits(["open", "refresh", "locate"]);
const rules = ref([]),
  msg = ref(""),
  read = ref({});
const fields = [
  ["charge_load", "充电负荷", "kW"],
  ["veh", "车辆总数", "辆"],
  ["chg_veh", "充电车辆", "辆"],
];
const time = (s) => s?.replace("T", " ").slice(11, 19) || "—";
const mode = computed(
  () =>
    ({
      production: "生产实时",
      replay: "ODS 派生回放",
      ods_replay: "ODS 派生回放",
      fixture: "开发测试数据",
    })[p.live?.meta?.source_mode || p.live?.source_mode] ||
    p.live?.source_mode ||
    "Kafka / Flink",
);
watch(
  () => p.mini,
  async (mini) => {
    if (!mini)
      try {
        const r = await api("rules");
        rules.value = r.rules || r.items || [];
        if (r.meta.source === "local_defaults") msg.value = "本地默认值 · 只读";
      } catch {
        msg.value = "规则服务未连接";
      }
  },
  { immediate: true },
);
async function patch(path, body) {
  try {
    await api(path, {}, body, "PATCH");
    emit("refresh");
    msg.value = "已提交";
    return true;
  } catch {
    msg.value = "提交失败，请检查服务";
  }
}
async function confirm(a) {
  if (
    await patch("alerts/" + encodeURIComponent(a.alert_id) + "/ack", {
      acknowledged_by: "dashboard",
    })
  )
    read.value[a.alert_id] = true;
}
</script>
<template>
  <section class="panel realtime" :class="{ mini, stale: status === '断流' }">
    <h2>
      <Radio />实时监测
      <em :class="{ ok: status === '实时运行中' }">{{ status }}</em><span
        class="spacer"
      ></span
      ><button v-if="mini" class="link" @click="emit('open')">
        查看详情<ArrowUpRight /></button
      ><small v-else>{{ mode }}</small>
    </h2>
    <div class="rtcontent">
      <div class="rtline">
        窗口　{{ time(live?.window_start) }} – {{ time(live?.window_end) }}
        <span>最后更新　{{ time(live?.last_update) }}</span>
      </div>
      <div class="rtgrid">
        <div
          v-for="[title, val, unit] in [
            ['充电负荷', live?.realtime?.charge_load, 'kW'],
            [
              '在线桩',
              live?.realtime?.online_piles ?? live?.realtime?.pile_cnt,
              '根',
            ],
            ['充电车辆', live?.realtime?.chg_veh, '辆'],
            ['告警', live?.realtime ? live?.alerts?.length : null, '条'],
          ]"
        >
          {{ title
          }}<b
            >{{ fmt(val) }} <small>{{ unit }}</small></b
          >
        </div>
      </div>
      <p v-if="!live?.realtime">
        {{ error ? "实时接口不可用" : "等待 Kafka / Flink 窗口数据" }}
        <span v-if="offline"
          >　历史参照 {{ offline.label }}　{{ fmt(offline.value) }} kW</span
        >
      </p>
      <template v-if="!mini">
        <h3>同窗口对比</h3>
        <div class="compare">
          <span>运行指标</span><span>实时聚合</span><span>离线统计</span
          ><span>差值</span>
        </div>
        <div v-for="[k, n, u] in fields" class="compare">
          {{ n }} / {{ u }}<b>{{ fmt(live?.realtime?.[k]) }}</b
          ><b>{{ fmt(live?.offline?.[k]) }}</b
          ><b>{{
            live?.realtime?.[k] != null && live?.offline?.[k] != null
              ? fmt(live.realtime[k] - live.offline[k], 1)
              : "—"
          }}</b>
        </div>
        <h3>
          告警规则 <small>{{ msg }}</small>
        </h3>
        <div v-if="!rules.length" class="rule">
          单格过载 ＞ 5%　全市峰值 ＞ 230,000 kW　缺测率 ＞ 5%（默认）
        </div>
        <div v-for="r in rules" class="rule">
          {{
            {
              "R-OVERLOAD": "单网格过载",
              "R-CITY-PEAK": "全市峰值",
              "R-MISSING": "窗口缺测",
            }[r.id]
          }}　{{ r.id
          }}<input
            type="number"
            v-model.number="r.threshold"
            :disabled="!r.adjustable"
            step="any"
          /><small>{{ r.id === "R-CITY-PEAK" ? "kW" : pct(r.threshold) }}</small
          ><button
            v-if="r.adjustable"
            class="link"
            @click="patch('rules/' + r.id, { threshold: r.threshold })"
          >
            应用并重算
          </button>
        </div>
        <h3>
          窗口告警 <small>{{ live?.alerts?.length || 0 }} 条</small>
        </h3>
        <div class="tablebody">
          <div v-if="!live?.alerts?.length" class="empty">暂无窗口告警</div>
          <div
            class="compare"
            v-for="a in live?.alerts"
            @click="emit('locate', a)"
          >
            {{ a.rule_id || a.rule }}<span>{{ a.grid_id || "全市" }}</span
            ><span>{{ a.level }}</span
            ><button
              class="link"
              :disabled="read[a.alert_id] || a.status === 'acknowledged'"
              @click.stop="confirm(a)"
            >
              {{
                read[a.alert_id] || a.status === "acknowledged"
                  ? "已读"
                  : "确认"
              }}
            </button>
          </div>
        </div>
      </template>
    </div>
  </section>
</template>
