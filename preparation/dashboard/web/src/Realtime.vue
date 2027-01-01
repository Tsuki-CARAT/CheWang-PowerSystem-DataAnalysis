<script setup>
import { ref, watch, computed } from "vue";
import { Radio, ArrowUpRight } from "lucide-vue-next";
import { api, fmt, pct } from "./api";
const p = defineProps(["live", "status", "mini", "error"]);
const emit = defineEmits(["open", "refresh", "locate"]);
const rules = ref([]),
  msg = ref(""),
  read = ref({});
const fields = [
  ["charge_load", "充电负荷", "kW"],
  ["veh", "车辆总数", "辆"],
  ["chg_veh", "充电车辆", "辆"],
];
const origin = computed(() => {
  const key = p.live?.meta?.source_mode || p.live?.source_mode;
  if (key === "continuous_demo")
    return p.live.demo?.ingest?.target_seconds ? "快速演示" : "完整回放";
  return key === "ods_replay" ? "正式回放" : mode.value;
});
const displayDelta = (key) => {
  if (p.live?.offline?.[key] == null || p.live?.realtime?.[key] == null)
    return "—";
  const n = p.live.delta?.[key];
  if (n == null || !Number.isFinite(n)) return "—";
  return (
    (n > 0 ? "+" : "") +
    (n !== 0 && Math.abs(n) < 0.01 ? n.toPrecision(2) : fmt(n, n === 0 ? 0 : 2))
  );
};
const time = (s) => s?.replace("T", " ").slice(11, 19) || "—";
const mode = computed(
  () =>
    ({
      production: "生产实时",
      replay: "ODS 派生回放",
      ods_replay: "ODS 派生回放",
      continuous_demo: "隔离循环演示 · ODS 派生数据 · 非当前真实采集",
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
  <section
    class="panel realtime"
    :class="{ mini, stale: status === '断流' || error }"
  >
    <h2>
      <Radio />实时监测
      <em :class="{ ok: !error && status === '实时运行中' }">{{
        error ? "接口离线" : status
      }}</em>
      <small v-if="mini" :title="mode"
        >{{ origin }} · {{ live?.window_start?.slice(5, 10) || "—" }}</small
      ><span class="spacer"></span
      ><button v-if="mini" class="link" @click="emit('open')">
        查看详情<ArrowUpRight /></button
      ><small v-else>{{ mode }}</small>
    </h2>
    <div class="rtcontent">
      <div class="rtline">
        <span
          >{{ error ? "上次窗口" : "窗口" }}　{{ time(live?.window_start) }} –
          {{ time(live?.window_end) }}</span
        >
        <span>最后更新　{{ time(live?.last_update) }}</span>
        <span v-if="!mini && live?.demo"
          >循环轮次　{{ live.demo.cycle + 1 }} · 原始 slot {{ live.slot }}</span
        >
      </div>
      <div
        v-if="!mini && live?.demo?.ingest"
        class="demoProgress"
        style="
          margin: 8px 0 12px;
          padding: 8px 10px;
          background: #102731;
          border: 1px solid #225163;
          font-size: 12px;
        "
      >
        <div style="display: flex; justify-content: space-between; gap: 12px">
          <span>{{
            live.demo.ingest.target_seconds
              ? live.demo.ingest.target_seconds +
                " 秒快速演示 · 每窗 1 次等值采样"
              : "完整采样回放 · 每窗 " +
                900 / live.demo.ingest.sample_interval +
                " 次采样"
          }}</span>
          <span
            >{{
              error
                ? "上次消费快照"
                : status === "断流"
                  ? "消费已停止更新"
                  : live.demo.ingest.phase === "complete"
                    ? "已落库，等待下一窗口"
                    : "Flink 正在消费"
            }}
            · slot {{ live.demo.ingest.source_slot }}</span
          >
        </div>
        <div style="height: 4px; margin: 7px 0; background: #1a3b47">
          <div
            :style="{
              width: live.demo.ingest.percent + '%',
              height: '100%',
              background: '#35d2d0',
            }"
          ></div>
        </div>
        <div style="display: flex; justify-content: space-between">
          <span
            >实际消费 {{ fmt(live.demo.ingest.received_records) }} /
            {{ fmt(live.demo.ingest.expected_records) }} 条 ·
            {{ live.demo.ingest.percent }}%</span
          >
          <span>完成序号 {{ live.demo.sequence_no }} · 进度来自消费者计数</span>
        </div>
      </div>
      <div v-if="mini" class="rtgrid compact-live">
        <span
          >在线桩
          <b>{{
            fmt(live?.realtime?.online_piles ?? live?.realtime?.pile_cnt)
          }}</b>
          根</span
        >
        <span
          >告警
          <b>{{ fmt(live?.realtime?.alert_count ?? live?.alerts?.length) }}</b>
          条</span
        >
        <span>{{
          live?.offline?.grids
            ? fmt(live.offline.grids) + " 格同窗对比"
            : "离线参照缺失"
        }}</span>
      </div>
      <div v-else class="rtgrid">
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
      </p>
      <template v-if="!mini || live?.realtime">
        <h3 v-if="!mini">
          同窗口对比
          <small>{{
            live?.offline?.grids
              ? fmt(live.offline.grids) + " 个有桩网格"
              : "离线参照缺失"
          }}</small>
        </h3>
        <div class="compare pair-head">
          <span>运行指标</span><span>实时聚合</span><span>离线统计</span>
          <span title="实时聚合减去同窗口离线统计">差值</span>
        </div>
        <div v-for="[k, n, u] in fields" :key="k" class="compare pair-row">
          <span>{{ n }} / {{ u }}</span
          ><b>{{ fmt(live?.realtime?.[k], k === "charge_load" ? 1 : 0) }}</b>
          <b>{{ fmt(live?.offline?.[k], k === "charge_load" ? 1 : 0) }}</b>
          <b :class="{ different: !!live?.delta?.[k] }">{{
            displayDelta(k)
          }}</b>
        </div>
      </template>
      <template v-if="!mini">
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
          窗口告警
          <small
            >{{ live?.realtime ? fmt(live?.alerts?.length) : "—" }} 条</small
          >
        </h3>
        <div class="tablebody">
          <div v-if="!live?.alerts?.length" class="empty">
            {{
              error
                ? "告警接口不可用"
                : live?.realtime
                  ? "暂无窗口告警"
                  : "等待完整窗口"
            }}
          </div>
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
