<script setup>
import { computed, ref, watch, onBeforeUnmount } from "vue";
import {
  Play,
  Pause,
  X,
  Radio,
  Sunrise,
  Sun,
  Moon,
  Sunset,
  Clapperboard,
  ArrowUpRight,
} from "lucide-vue-next";
import { clock, fmt, last, pct } from "./api";
const p = defineProps([
  "preparing",
  "tourError",
  "scenes",
  "status",
  "dt",
  "tour",
  "slot",
  "load",
  "busy",
  "error",
]);
const emit = defineEmits(["jump", "open", "start", "end"]);
const icons = [Moon, Sunrise, Sun, Sunset];
const active = computed(() => p.scenes.findIndex((d) => d.slot === p.slot));
const paused = ref(false);
let timer;
watch(
  [active, paused, () => p.tour, () => p.busy, () => p.error],
  () => {
    clearTimeout(timer);
    if (!p.tour || paused.value || p.busy || p.error) return;
    timer = setTimeout(() => {
      if (active.value === p.scenes.length - 1) paused.value = true;
      else emit("jump", p.scenes[active.value + 1].slot);
    }, 5100);
  },
  { immediate: true },
);
onBeforeUnmount(() => clearTimeout(timer));
function toggle() {
  if (paused.value && active.value === p.scenes.length - 1)
    emit("jump", p.scenes[0].slot);
  paused.value = !paused.value;
}
</script>
<template>
  <section :class="tour ? 'theater' : 'panel scenes'">
    <h2 v-if="!tour">
      <Clapperboard />全市峰谷
      <button
        class="tourStart"
        :disabled="scenes.length < 2 || preparing"
        @click="emit('start')"
      >
        <Play />{{ preparing ? "载入中" : tourError ? "重试巡演" : "峰谷巡演" }}
      </button>
    </h2>
    <template v-else>
      <div class="sceneNav">
        <span>全市负荷巡演</span>
        <button @click="toggle" :title="paused ? '继续巡演' : '暂停巡演'">
          <Play v-if="paused" /><Pause v-else />
        </button>
        <button @click="emit('end')" title="退出巡演"><X /></button>
      </div>
      <h3>{{ scenes[active]?.name }}　{{ clock(slot) }}</h3>
      <strong>{{ fmt(load) }} <small>kW</small></strong>
      <p v-if="slot >= 69 && slot <= 80 && dt === last" class="notice">
        故障窗口 · 缺测记录未参与求和
      </p>
      <p v-else>
        占当日观测峰值
        {{ pct(load / Math.max(...scenes.map((s) => s.peak)), 1) }}
      </p>
    </template>
    <div class="sceneList" v-if="scenes.length">
      <button
        v-for="scene in scenes"
        :key="scene.slot"
        :class="{ current: scene.slot === slot }"
        @click="emit('jump', scene.slot)"
        :title="scene.bounds + ' · ' + fmt(scene.v) + ' kW'"
      >
        <span><component :is="icons[scene.i]" />{{ scene.name }}</span>
        <b>{{ clock(scene.slot) }}</b>
        <small>{{ fmt(scene.v / 1000, 1) }} MW</small>
        <i
          :style="{ width: Math.max(1, (100 * scene.v) / scene.peak) + '%' }"
        ></i>
      </button>
    </div>
    <p v-else>等待全市负荷数据</p>
    <button v-if="!tour" class="streamLink" @click="emit('open')">
      <Radio />实时监测 <span>{{ status }}</span><ArrowUpRight />
    </button>
    <small v-else class="tourHint">选择时段切换画面　·　Esc 返回</small>
  </section>
</template>
<style scoped>
.scenes {
  justify-content: space-between;
}
.scenes h2 {
  margin-bottom: 0;
}
.tourStart {
  margin-left: auto;
  background: linear-gradient(100deg, #ff6832, #ffa358);
  color: #1d120f;
  font-size: 15px;
  font-weight: 700;
  padding: 6px 12px;
  border-radius: 5px;
}
.tourStart:hover {
  filter: brightness(1.2);
}
.tourStart svg {
  fill: currentColor;
  width: 14px;
  height: 16px;
}
.sceneList {
  display: flex;
  align-items: stretch;
  gap: 8px;
}
.sceneList button {
  display: flex;
  flex: 1;
  min-width: 0;
  align-items: flex-start;
  flex-direction: column;
  gap: 4px;
  padding: 9px 10px 11px;
  background: #152337;
  position: relative;
  border-radius: 5px;
  --hue: #7cd5ff;
}
.sceneList button:nth-child(even) {
  --hue: #ff995e;
}
.sceneList button:hover,
.sceneList button.current {
  background: #263347;
  box-shadow: inset 0 0 0 1px var(--hue);
}
.sceneList span,
.streamLink,
.sceneNav {
  display: flex;
  align-items: center;
  gap: 7px;
}
.sceneList span {
  font-size: 14px;
  color: var(--hue);
}
.sceneList svg,
.streamLink svg {
  width: 16px;
  height: 16px;
}
.sceneList b {
  font-size: 20px;
  line-height: 21px;
}
.sceneList small {
  font-size: 13px;
  color: #bfd1e2;
}
.sceneList i {
  position: absolute;
  bottom: 0;
  left: 0;
  height: 3px;
  background: var(--hue);
  border-radius: 2px;
}
.streamLink {
  justify-content: flex-start;
  font-size: 14px;
  color: #cedded;
}
.streamLink span {
  margin-left: auto;
  color: #ffbb84;
}
.theater {
  position: absolute;
  right: 19px;
  bottom: 72px;
  width: 281px;
  background: linear-gradient(145deg, #17273afc, #0c1726f5);
  box-shadow: 0 10px 50px #020711aa;
  border: 1px solid #57708c;
  border-radius: 12px;
  padding: 16px;
}
.sceneNav span {
  flex: 1;
  font-weight: 600;
  color: #ff985b;
  letter-spacing: 2px;
}
.sceneNav button {
  padding: 6px;
}
.theater h3 {
  font-size: 22px;
  margin: 19px 0 6px;
}
.theater strong {
  font-size: 38px;
}
.theater strong small {
  font-size: 18px;
}
.theater p {
  margin: 10px 0 19px;
}
.theater .sceneList {
  display: grid;
  grid-template-columns: 1fr 1fr;
}
.tourHint {
  display: block;
  margin-top: 20px;
  text-align: center;
}
.notice {
  color: #ffb582;
}
</style>
