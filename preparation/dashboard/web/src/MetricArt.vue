<script setup>
import { computed } from "vue";
const p = defineProps(["index", "slot", "loads", "rows", "k"]);
const series = computed(() =>
  p.index === 3 ? p.loads : p.rows.map((d) => d.missing_count),
);
const coords = computed(() => {
  const a = series.value,
    top = Math.max(1, ...a);
  return a.map((v, i) =>
    v == null ? null : [5 + (90 * i) / 95, 61 - (44 * v) / top],
  );
});
const shape = computed(() =>
  coords.value
    .map((d, i) => (d ? (coords.value[i - 1] ? "L" : "M") + d.join(" ") : ""))
    .join(""),
);
const ratio = computed(
  () => (p.slot ? p.loads[p.slot - 1] : p.k.avg_load_kw) / p.k.capacity_kw,
);
</script>
<template>
  <svg
    viewBox="0 0 100 80"
    class="metricArt"
    :class="'art' + index"
    aria-hidden="true"
    stroke="currentColor"
    stroke-width="1.5"
    fill="none"
    stroke-linejoin="round"
    stroke-linecap="round"
  >
    <defs>
      <linearGradient :id="'tint' + index" x1="0" x2="0" y1="0" y2="1">
        <stop stop-color="currentColor" stop-opacity=".54" />
        <stop offset="1" stop-color="currentColor" stop-opacity=".04" />
      </linearGradient>
    </defs>
    <g v-if="index === 0">
      <path
        v-for="y in [23, 12, 0]"
        :transform="'translate(0,' + y + ')'"
        d="M10 28L50 9L90 28L50 47Z"
        fill="url(#tint0)"
      />
      <path d="M23 22L63 41M37 15L77 34M23 34L63 15M37 41L77 22" />
    </g>
    <g v-else-if="index === 1">
      <path d="M19 63L36 55H69L83 62L54 74Z" fill="url(#tint1)" />
      <path d="M27 60V20L45 12L69 18V56L51 66Z" fill="url(#tint1)" />
      <path
        d="M27 20L51 26L69 18M51 26V66M32 27L46 30V37L32 34ZM69 32C83 32 65 58 79 55Q85 54 84 39V28L77 21M77 22L80 19M82 26L85 23"
      />
      <path
        d="M42 40L34 48L39 49L36 57L45 47L40 46Z"
        fill="currentColor"
        stroke="none"
      />
    </g>
    <g v-else-if="index === 2">
      <path d="M15 30L63 10L87 20V49L40 70L15 59Z" fill="url(#tint2)" />
      <path
        d="M15 30L40 40L87 20M40 40V70M26 27L50 36M40 20L64 30M54 14L78 24M20 40L34 46M20 46L34 52"
      />
      <path
        v-for="i in 5"
        :transform="'translate(' + (i - 1) * 8 + ',' + -(i - 1) * 3.5 + ')'"
        d="M46 44L50 42V58L46 60Z"
        fill="currentColor"
      />
    </g>
    <g v-else-if="index === 4">
      <path
        d="M15 58A38 38 0 1 1 85 58"
        stroke-width="7"
        stroke-opacity=".35"
        stroke-dasharray="2 3"
      />
      <path
        v-if="ratio >= 0"
        d="M15 58A38 38 0 1 1 85 58"
        pathLength="100"
        stroke-width="7"
        :stroke-dasharray="Math.min(100, 100 * ratio) + ' 100'"
      />
      <path d="M26 53A26 26 0 1 1 74 53" opacity=".56" />
      <g
        v-if="ratio >= 0"
        :transform="'rotate(' + Math.min(1, ratio) * 226 + ' 50 43)'"
      >
        <path d="M50 40L21 55L52 46Z" fill="currentColor" />
      </g>
      <circle cx="50" cy="43" r="4" fill="currentColor" />
    </g>
    <g v-else-if="coords.length">
      <path d="M5 62H96M5 39H96M5 17H96" stroke-dasharray="2 4" opacity=".44" />
      <path
        v-if="coords.every(Boolean)"
        :d="shape + 'L95 62H5Z'"
        :fill="'url(#tint' + index + ')'"
        stroke="none"
      />
      <path :d="shape" stroke-width="2" />
      <circle
        v-if="coords[slot - 1]"
        :cx="coords[slot - 1][0]"
        :cy="coords[slot - 1][1]"
        r="3"
        fill="#fff"
      />
    </g>
  </svg>
</template>
