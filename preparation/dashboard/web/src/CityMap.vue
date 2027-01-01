<script setup>
import { ref, watch, onMounted, onBeforeUnmount, computed } from "vue";
import {
  Map,
  Maximize2,
  Minimize2,
  Plus,
  Minus,
  RotateCcw,
  Route,
  LocateFixed,
  Box,
  Flame,
  X,
  Mouse,
  MapPin,
} from "lucide-vue-next";
import {
  dial,
  ringHit,
  nightLand,
  nightRoads,
  nightPalette,
  pillar,
  peakLeader,
} from "./night";
import { fmt, pct } from "./api";
import GridOutlook from "./GridOutlook.vue";
const p = defineProps([
  "tourTop",
  "tour",
  "showcase",
  "loads",
  "interactiveClock",
  "points",
  "mode",
  "metric",
  "metrics",
  "slot",
  "focus",
  "street",
  "grid",
  "detail",
  "forecastPage",
  "outlookContext",
  "expanded",
  "source",
  "error",
  "busy",
]);
const emit = defineEmits([
  "mode",
  "metric",
  "seek",
  "expand",
  "focus",
  "grid",
  "clear",
]);
const predicting = ref(false);
watch(
  () => [p.grid, p.forecastPage],
  () => {
    predicting.value = !!p.forecastPage;
  },
  { immediate: true },
);
const homeTilt = p.showcase ? 0.552 : 0.72;
const horizontal = p.showcase ? 0.521 : 0.5;
const peak = ref(null);
const origin = ref(true);
const hitCtx = document.createElement("canvas").getContext("2d");
let density = 1;
const base = ref(),
  data = ref(),
  roads = ref(true),
  bars = ref(true),
  top = ref(0),
  zoom = ref(1),
  angle = ref(0),
  tilt = ref(homeTilt),
  hover = ref(),
  failed = ref(false);
const title = computed(() => p.metrics[p.metric] || ["充电负荷", "kW"]);
let atlas,
  ctx,
  w,
  h,
  scale,
  dx = 0,
  dy = 0,
  hits = [],
  districts = [],
  labels = [],
  observer,
  frame,
  drag,
  sorted = [],
  values = {};
const paints = p.showcase
  ? nightPalette
  : ["#56c6d8", "#7ef4e1", "#d4f6b3", "#ffdf70", "#ff9141", "#ff4d24"];
const ramp = Array.from({ length: 256 }, (_, i) => {
  const t = (i / 255) * 5,
    j = Math.min(4, Math.floor(t));
  return (
    "rgb(" +
    [1, 3, 5]
      .map((k) =>
        Math.round(
          parseInt(paints[j].slice(k, k + 2), 16) * (1 - t + j) +
            parseInt(paints[j + 1].slice(k, k + 2), 16) * (t - j),
        ),
      )
      .join(",") +
    ")"
  );
});
function pos(x, y) {
  const a = angle.value,
    c = Math.cos(a),
    s = Math.sin(a);
  return [
    w * horizontal + dx + scale * ((x - 450) * c - (y + 180) * s),
    h * 0.51 + dy + scale * tilt.value * ((y + 180) * c + (x - 450) * s),
  ];
}
function project(c) {
  c.translate(w * horizontal + dx, h * 0.51 + dy);
  c.scale(scale, scale * tilt.value);
  c.rotate(angle.value);
  c.translate(-450, 180);
}
let riseFrame;
function refresh(redraw = true) {
  const previous = p.tour ? values : {};
  values = {};
  const range = [];
  sorted = p.points.map((x) => {
    const v =
      x.value == null ? null : x.value * (title.value[1] === "%" ? 100 : 1);
    if (v != null && v >= 0) range.push(v);
    values[x.id] = v;
    return {
      raw: x,
      prev: previous[x.id],
      v,
      x: (x.lon - 121.5045) * 9520,
      y: (31.258 - x.lat) * 11090,
    };
  });
  range.sort((a, b) => a - b);
  top.value =
    (p.tour && p.tourTop) ||
    range[Math.floor(range.length * 0.99)] ||
    range.at(-1) ||
    1;
  cancelAnimationFrame(riseFrame);
  if (
    p.tour &&
    atlas &&
    p.points.length &&
    !matchMedia("(prefers-reduced-motion: reduce)").matches
  ) {
    const start = performance.now();
    function rise() {
      const t = Math.min(1, (performance.now() - start) / 740);
      draw(false, 1 - (1 - t) ** 3);
      if (t < 1) riseFrame = requestAnimationFrame(rise);
    }
    draw(redraw, 0);
    riseFrame = requestAnimationFrame(rise);
  } else draw(redraw);
}
function draw(redraw = true, progress = 1) {
  if (!atlas || !w || !data.value) return;
  scale =
    Math.min(
      (w - 96) / 13300,
      (h - (p.showcase ? 125 : 104)) /
        (13300 * (p.showcase ? 0.615 : homeTilt)),
    ) * zoom.value;
  origin.value =
    zoom.value === 1 && !dx && !dy && !angle.value && tilt.value === homeTilt;
  if (redraw) ground();
  const c = data.value.getContext("2d");
  c.clearRect(0, 0, w, h);
  hits = [];
  labels = [];
  let focusPoint, highest;
  if (p.mode === "grid") {
    const width = Math.max(1.45, Math.min(scale * (p.showcase ? 32 : 34), 8)),
      length =
        Math.min(h * (p.showcase ? 0.171 : 0.144), p.showcase ? 171 : 135) *
        Math.sqrt(zoom.value);
    const view = sorted
      .map((d) => ({
        ...d,
        v:
          progress === 1 || d.v == null
            ? d.v
            : (d.prev ?? 0) * (1 - progress) + d.v * progress,
        xy: pos(d.x, d.y),
      }))
      .filter(
        (d) =>
          d.xy[0] > -10 &&
          d.xy[0] < w + 10 &&
          d.xy[1] > 0 &&
          d.xy[1] < h + length,
      );
    view.sort((a, b) => a.xy[1] - b.xy[1]);
    if (p.showcase && bars.value) {
      // Use a faint halo only on high readings.
      c.save();
      c.globalCompositeOperation = "lighter";
      for (const {
        xy: [x, y],
        v,
        raw,
      } of view) {
        if (
          v == null ||
          v < top.value * 0.5 ||
          (p.focus && raw.xzq_name !== p.focus) ||
          (p.street && raw.jd_name !== p.street)
        )
          continue;
        const tip =
          y -
          length *
            Math.sqrt(Math.min(1, v / top.value)) *
            (0.66 + 0.34 * Math.min(2.25, Math.sqrt(v / top.value)));
        const r = Math.max(6, Math.min(18, width * 6));
        const g = c.createRadialGradient(x, tip, 0, x, tip, r);
        g.addColorStop(0, "#ff761519");
        g.addColorStop(1, "#ff450000");
        c.fillStyle = g;
        c.fillRect(x - r, tip - r, 2 * r, 2 * r);
      }
      c.restore();
    }
    c.globalCompositeOperation = "source-over";
    for (const {
      v,
      xy: [x, y],
      raw,
    } of view) {
      const on =
        (!p.focus || p.focus === raw.xzq_name) &&
        (!p.street || p.street === raw.jd_name);
      const t = Math.sqrt(Math.min(1, Math.max(0, v) / top.value)),
        color = ramp[Math.round(t * 255)];
      const height =
        bars.value && v > 0
          ? Math.max(
              width,
              t *
                length *
                (0.66 + 0.34 * Math.min(2.25, Math.sqrt(v / top.value))),
            )
          : 0;
      if (raw.id === p.grid) focusPoint = [x, y - height];
      hits.push({ x, y, height, raw, v });
      if (p.showcase && on && v > 0 && (!highest || highest.v < v))
        highest = { x, y, height, raw, v };
      if (!height && bars.value) {
        c.globalAlpha = on
          ? v == null
            ? 0.85
            : p.showcase
              ? 0.09
              : 0.24
          : 0.1;
        c.fillStyle = v == null ? "#a9aaba" : v < 0 ? "#dba5ff" : "#8ee3ed";
        const b = v == null ? width * 0.92 : Math.max(1, width * 0.46);
        c.fillRect(x - b / 2, y - b / 2, b, b);
      } else if (p.showcase && bars.value) {
        pillar(c, x, y, width, height, color, t, on);
      } else if (bars.value) {
        c.globalAlpha = on ? 0.91 : 0.12;
        c.fillStyle = color;
        c.fillRect(x - width / 2, y - height, width, height);
        if (height > 10) {
          c.fillStyle = "rgba(20,45,55,.16)";
          c.fillRect(x - width / 2, y - height * 0.4, width, height * 0.4);
        }
        c.fillStyle = "rgba(15,33,46,.34)";
        c.fillRect(x - width / 2, y - height, width * 0.29, height);
        c.fillStyle = "#ffffffab";
        c.fillRect(x - width / 2, y - height, width, 1.25);
      } else {
        c.globalAlpha = on ? (v > 0 ? 0.8 : 0.26) : 0.1;
        c.fillStyle = v == null ? "#999baa" : color;
        c.beginPath();
        c.arc(x, y, width * (v > 0 ? 0.85 : 0.32), 0, Math.PI * 2);
        c.fill();
      }
    }
    c.globalAlpha = 1;
  }
  peak.value =
    p.showcase && highest && !p.grid && origin.value && progress === 1
      ? highest
      : null;
  if (peak.value) peakLeader(c, highest, p.expanded);
  c.textAlign = "center";
  c.lineJoin = "round";
  const selected = atlas.districts.find((d) => d.name === p.focus);
  for (const d of atlas.districts) {
    const inner = atlas.districts.indexOf(d) < 7;
    if (inner && zoom.value < 2.15 && p.mode === "grid" && d !== selected)
      continue;
    const anchors = {
      嘉定区: [-2990, -1860],
      宝山区: [-1050, -2060],
      闵行区: [-750, 2230],
      浦东新区: [2720, 1900],
      崇明区: [440, -4490],
      青浦区: [-4490, 1470],
      奉贤区: [890, 4180],
    };
    let [x, y] = pos(...(anchors[d.name] || d.center));
    if (inner && zoom.value < 2.15 && p.mode === "district") {
      const i = atlas.districts.indexOf(d),
        sx = x,
        sy = y;
      x = w / 2 + (i < 4 ? 1 : -1) * w * 0.37;
      y = h * 0.38 + (i % 4) * 42;
      c.strokeStyle = "#d1e8ed99";
      c.lineWidth = 1;
      c.beginPath();
      c.moveTo(sx, sy);
      c.lineTo(x, y);
      c.stroke();
    }
    if (
      p.showcase &&
      origin.value &&
      p.mode === "grid" &&
      d.name === "宝山区"
    ) {
      x -= 58;
      y -= 29;
    }
    if (
      peak.value &&
      Math.abs(peak.value.x - x) < 54 &&
      Math.abs(peak.value.y - peak.value.height - y) < 31
    ) {
      x += x >= peak.value.x ? 74 : -74;
    }
    c.font =
      "bold " +
      (p.showcase ? (p.expanded ? 19 : 16) : p.expanded ? 17 : 15) +
      "px Microsoft YaHei";
    c.lineWidth = 4;
    c.strokeStyle = "#132630e0";
    c.fillStyle = d === selected ? "#ffac75" : "#f4fafb";
    c.strokeText(d.name, x, y);
    c.fillText(d.name, x, y);
    labels.push({ x, y, name: d.name });
    if (p.mode === "district") {
      c.font = "bold 14px Arial";
      const v = fmt(values[d.name], title.value[1] === "%" ? 2 : 0);
      c.strokeText(v, x, y + 17);
      c.fillText(v, x, y + 17);
    }
  }
  if (focusPoint) {
    const [x, y] = focusPoint;
    c.lineWidth = 2.5;
    c.strokeStyle = "#ff6435";
    c.beginPath();
    c.arc(x, y, 14, 0, 7);
    c.stroke();
    c.strokeStyle = "white";
    c.beginPath();
    c.arc(x, y, 9, 0, 7);
    c.stroke();
    c.fillStyle = "#fc6334";
    c.fillRect(x - 46, y - 48, 92, 26);
    c.fillStyle = "white";
    c.font = "bold 16px Consolas";
    c.fillText(p.grid, x, y - 30);
  }
}
function ground() {
  const c = ctx;
  c.clearRect(0, 0, w, h);
  if (p.showcase) {
    if (origin.value && p.interactiveClock) dial(c, w, h, p.loads, p.slot);
    nightLand(c, atlas, project, scale);
  } else {
    const a = pos(450, -180),
      radius = scale * 7600;
    c.save();
    c.translate(...a);
    c.scale(1, 0.81);
    for (const r of [radius, radius + 11, radius * 0.68]) {
      c.strokeStyle = "#9dcae332";
      c.lineWidth = 1;
      c.beginPath();
      c.arc(0, 0, r, 0, 7);
      c.stroke();
    }
    for (let i = 0; i < 360; i++) {
      c.rotate(Math.PI / 180);
      c.strokeStyle = i % 30 ? "#99bdd154" : "#bcdae3bd";
      c.beginPath();
      c.moveTo(radius + 11, 0);
      c.lineTo(radius + (i % 30 ? (i % 5 ? 14 : 19) : 25), 0);
      c.stroke();
    }
    for (let i = 0; i < 2; i++) {
      c.rotate(Math.PI);
      c.strokeStyle = "#ff733c";
      c.lineWidth = 3;
      c.beginPath();
      c.arc(0, 0, radius + 11, -0.42, -0.2);
      c.stroke();
    }
    c.restore();

    for (const off of [13, 9, 5, 0]) {
      c.save();
      c.translate(0, off);
      project(c);
      c.lineWidth = (off ? 0.9 : 1.65) / scale;
      c.strokeStyle = off ? "#71929f" : "#cee9ee";
      c.fillStyle = "#172934";
      if (!off) {
        const fill = c.createLinearGradient(-5500, 2200, 6000, -4000);
        fill.addColorStop(0, "#293b49");
        fill.addColorStop(1, "#587683");
        c.fillStyle = fill;
      }
      c.fill(atlas.whole);
      c.stroke(atlas.whole);
      c.restore();
    }
  }
  c.save();
  project(c);
  districts = [];
  for (const d of atlas.districts) {
    const v = values[d.name];
    if (p.mode === "district" || p.focus === d.name) {
      c.fillStyle =
        p.mode === "district"
          ? v == null
            ? "#576774"
            : ramp[
                Math.round(
                  255 * Math.sqrt(Math.max(0, v) / Math.max(top.value, v)),
                )
              ]
          : "#ff8c504d";
      c.globalAlpha = 0.8;
      c.fill(d.shape);
      c.globalAlpha = 1;
    }
    c.lineWidth = (p.focus === d.name ? 2.6 : 1.05) / scale;
    c.strokeStyle =
      p.focus === d.name ? "#ff9669" : p.showcase ? "#8dc4ecab" : "#d6f1fcbb";
    c.stroke(d.shape);
    const region = new Path2D();
    region.addPath(d.shape, c.getTransform());
    districts.push([region, d.name]);
  }
  c.clip(atlas.whole);
  if (roads.value && p.showcase) nightRoads(c, atlas, scale, zoom.value);
  else if (roads.value) {
    for (const [kind, color, b] of [
      ["local", "#c7dae438", 0.62],
      ["second", "#d1e5e478", 0.72],
      ["major", "#dcebeea2", 0.96],
      ["freeway", "#fff3d6be", 1.18],
      ["suzhou", "#0f3546", 1.5],
      ["huangpu", "#123949", 3.2],
    ]) {
      c.strokeStyle = color;
      c.lineWidth = b / scale;
      c.stroke(atlas[kind]);
    }
  }
  c.restore();
}
function reset() {
  dx = dy = angle.value = 0;
  tilt.value = homeTilt;
  zoom.value = 1;
  draw();
}
function changeZoom(mult, x = w / 2, y = h * 0.51) {
  const next = Math.min(12, Math.max(0.68, zoom.value * mult)),
    ratio = next / zoom.value;
  dx = (dx + w * horizontal - x) * ratio + x - w * horizontal;
  dy = (dy + h * 0.51 - y) * ratio + y - h * 0.51;
  zoom.value = next;
  draw();
}
function locate() {
  const d = sorted.find((x) => x.raw.id === p.grid);
  const center = d
    ? [d.x, d.y]
    : atlas?.districts.find((x) => x.name === p.focus)?.center || [-500, 280];
  if (!w) return;
  changeZoom((d ? 6 : 2.5) / zoom.value);
  const [x, y] = pos(...center);
  dx += w / 2 - x;
  dy += h * 0.54 - y;
  draw();
}
function xy(e) {
  const r = data.value.getBoundingClientRect();
  return [
    ((e.clientX - r.left) * w) / r.width,
    ((e.clientY - r.top) * h) / r.height,
  ];
}
function pick(x, y) {
  if (!p.tour && p.showcase && origin.value && p.interactiveClock) {
    const tick = ringHit(x, y, w, h, p.loads);
    if (tick) return tick;
  }
  const label = labels.find(
    (a) => Math.abs(x - a.x) < 28 && Math.abs(y - a.y + 5) < 11,
  );
  if (label) return { x, y, name: label.name, v: values[label.name] };
  let near,
    dist = Math.max(4, scale * 25);
  for (let i = hits.length - 1; i >= 0; i--) {
    const d = hits[i],
      bx = Math.abs(d.x - x);
    if (bx > dist) continue;
    const score = bx + Math.max(0, y - d.y, d.y - d.height - y);
    if (score < dist) {
      dist = score;
      near = d;
    }
  }
  if (near)
    return {
      x,
      y,
      name: near.raw.jd_name + " · " + near.raw.id,
      id: near.raw.id,
      v: near.v,
    };
  for (const [path, name] of districts)
    if (hitCtx.isPointInPath(path, x * density, y * density))
      return { x, y, name, v: values[name] };
}
function down(e) {
  if (p.tour) return;
  const [x, y] = xy(e);
  drag = { x, y, dx, dy, a: angle.value, t: tilt.value, right: e.button === 2 };
  hover.value = null;
  data.value.setPointerCapture(e.pointerId);
}
function move(e) {
  const [x, y] = xy(e);
  if (!drag) {
    hover.value = pick(x, y);
    return;
  }
  const u = x - drag.x,
    v = y - drag.y;
  if (Math.abs(u) + Math.abs(v) < 3) return;
  drag.moved = true;
  if (drag.right) {
    angle.value = drag.a + u / 220;
    tilt.value = Math.max(0.36, Math.min(1, drag.t + v / 360));
  } else {
    dx = drag.dx + u;
    dy = drag.dy + v;
  }
  cancelAnimationFrame(frame);
  frame = requestAnimationFrame(() => draw());
}
function up(e) {
  if (drag && !drag.moved && !drag.right) {
    const d = pick(...xy(e));
    if (d?.slot) emit("seek", d.slot);
    else if (d?.id) emit("grid", d.id);
    else if (d) emit("focus", d.name);
  }
  drag = null;
}
const scaleText = computed(() =>
  zoom.value > 4 ? 2 : zoom.value > 2 ? 5 : 10,
);
const size = ref(0);
watch(
  () => [p.points, p.mode, p.metric, p.focus, p.street, p.grid],
  (current, prev) => {
    hover.value = null;
    refresh(
      (p.showcase && p.interactiveClock) ||
        p.mode === "district" ||
        prev[1] !== p.mode ||
        prev[3] !== p.focus,
    );
  },
);
watch([roads, bars], () => draw());
watch(
  () => [p.loads, p.interactiveClock],
  () => {
    if (p.showcase) draw();
  },
);
function resize() {
  if (!base.value) return;
  w = base.value.clientWidth;
  h = base.value.clientHeight;
  if (!w || !h) return;
  density = p.showcase
    ? Math.min(
        3,
        Math.max(
          1.5,
          (devicePixelRatio * base.value.getBoundingClientRect().width) / w,
        ),
      )
    : 1;
  for (const el of [base.value, data.value]) {
    el.width = Math.ceil(w * density);
    el.height = Math.ceil(h * density);
    el.getContext("2d").setTransform(density, 0, 0, density, 0, 0);
  }
  size.value = Math.min(
    (w - 96) / 13300,
    (h - (p.showcase ? 125 : 104)) / (13300 * (p.showcase ? 0.615 : homeTilt)),
  );
  draw();
}
function nextResize() {
  cancelAnimationFrame(frame);
  frame = requestAnimationFrame(resize);
}
onMounted(async () => {
  ctx = base.value.getContext("2d");
  if (p.showcase) window.addEventListener("resize", nextResize);
  observer = new ResizeObserver(resize);
  observer.observe(base.value);
  try {
    atlas = await (await fetch("/atlas.json")).json();
    if (!base.value) return;
    atlas.whole = new Path2D(atlas.districts.map((d) => d.path).join(""));
    for (const d of atlas.districts) d.shape = new Path2D(d.path);
    for (const k of [
      "major",
      "second",
      "freeway",
      "local",
      "huangpu",
      "suzhou",
    ])
      atlas[k] = new Path2D(atlas[k]);
    refresh();
  } catch {
    failed.value = true;
  }
});
onBeforeUnmount(() => {
  window.removeEventListener("resize", nextResize);
  cancelAnimationFrame(riseFrame);
  observer.disconnect();
  cancelAnimationFrame(frame);
});
</script>
<template>
  <section class="map" :class="{ expanded }">
    <canvas ref="base"></canvas
    ><canvas
      ref="data"
      data-map
      :data-count="points.length"
      :data-zoom="zoom"
      @contextmenu.prevent
      @pointerdown="down"
      @pointerup="up"
      @pointercancel="drag = null"
      @pointermove="move"
      @pointerleave="hover = null"
      @wheel.prevent="
        changeZoom($event.deltaY > 0 ? 0.86 : 1.16, ...xy($event))
      "
    ></canvas>
    <div class="maphead">
      <h2><Map />{{ showcase ? "上海充电地图" : "空间分布" }}</h2>
      <button v-if="focus" class="chip" @click="emit('clear')">
        {{ street || focus }} <X />
      </button>
      <div class="spacer"></div>
      <div class="seg">
        <button
          v-for="m in ['grid', 'district']"
          :class="{ chosen: mode === m }"
          @click="emit('mode', m)"
        >
          {{ m === "grid" ? "网格" : "区划" }}
        </button>
      </div>
      <select
        v-if="Object.keys(metrics).length > 1"
        :value="metric"
        @change="emit('metric', $event.target.value)"
      >
        <option v-for="(m, key) in metrics" :value="key">{{ m[0] }}</option>
      </select>
      <button class="tool" @click="roads = !roads">
        <Route />路网<i :class="{ on: roads }"></i>
      </button>
      <button
        class="tool"
        :title="expanded ? '返回大屏' : '展开地图'"
        @click="emit('expand')"
      >
        <Minimize2 v-if="expanded" /><Maximize2 v-else />
      </button>
    </div>
    <template v-if="showcase">
      <div class="mapmeta">
        {{ fmt(points.length) }}
        {{ mode === "grid" ? "网格" : "行政区" }}　·　{{ title[0] }}
      </div>
      <button
        class="peakbox"
        v-if="peak && !busy && !error"
        :disabled="tour"
        @click="emit('grid', peak.raw.id)"
        title="查看峰值网格详情"
      >
        <small
          ><MapPin />{{
            street ? "街道" : focus ? "区内" : "全市"
          }}最高值网格</small
        >
        <b>{{ peak.raw.jd_name || peak.raw.id }}</b>
        <strong
          >{{ fmt(peak.v, 2) }} <small>{{ title[1] }}</small></strong
        >
      </button>
    </template>
    <div class="geo" v-else>
      SHANGHAI<small>31°14′ N　121°29′ E</small
      ><small v-if="points.length"
        >{{ fmt(points.length) }}
        {{ mode === "grid" ? "网格" : "行政区" }}</small
      >
    </div>
    <div class="north" :style="{ transform: 'rotate(' + angle + 'rad)' }">
      N<b></b>
    </div>
    <div class="tools">
      <button @click="changeZoom(1.24)" title="放大"><Plus /></button
      ><button @click="changeZoom(0.8)" title="缩小"><Minus /></button>
      <button
        v-if="mode === 'grid'"
        @click="bars = !bars"
        :title="bars ? '切换热力点' : '切换立体柱'"
      >
        <Flame v-if="bars" /><Box v-else /></button
      ><button @click="locate" title="聚焦"><LocateFixed /></button
      ><button @click="reset" title="复位"><RotateCcw /></button>
    </div>
    <div class="legend" v-if="points.length">
      <strong
        >{{ title[0] }} <small>{{ title[1] }}</small></strong
      ><span>{{ tour ? "统一 P99" : "√ P99" }}</span>
      <div
        class="gradient"
        :style="
          showcase
            ? { background: 'linear-gradient(90deg,' + paints.join(',') + ')' }
            : null
        "
      ></div>
      <span>0</span><span>{{ fmt(top, 1) }}+</span
      ><small>灰色为缺测或无定义</small>
    </div>
    <div class="mapbottom">
      <Mouse />{{
        showcase && interactiveClock && origin
          ? "点击外环切换时段　·　右键旋转　·　滚轮缩放"
          : "拖动平移　右键旋转 / 倾斜　滚轮缩放"
      }}
    </div>
    <div class="credit">
      <span :style="{ width: scaleText * 100 * size * zoom + 'px' }"></span>
      {{ scaleText }} km<br />© OpenStreetMap 贡献者
    </div>
    <div class="mapstate" v-if="failed || error || busy || source">
      {{
        failed ? "地图资源加载失败" : error || (busy ? "正在读取网格…" : source)
      }}
    </div>
    <div
      class="hover"
      v-if="hover"
      :style="{
        left: Math.max(10, Math.min(hover.x + 15, w - 240)) + 'px',
        top: Math.max(60, hover.y - 65) + 'px',
      }"
    >
      {{ hover.name }}<b v-if="hover.slot">{{ hover.readout }}</b
      ><b v-else-if="hover.id || mode === 'district'">{{
        hover.v == null ? "缺测或无定义" : fmt(hover.v, 2) + " " + title[1]
      }}</b>
    </div>
    <article v-if="grid" class="detail" :class="{ predicting }">
      <h2>
        <MapPin />{{ grid
        }}<button aria-label="关闭网格详情" @click="emit('grid', '')">
          <X />
        </button>
      </h2>
      <section v-if="outlookContext" class="grid-tabs" aria-label="网格数据">
        <button :aria-pressed="!predicting" @click="predicting = false">
          全天快照
        </button>
        <button :aria-pressed="predicting" @click="predicting = true">
          四步预测
        </button>
      </section>
      <GridOutlook
        v-if="predicting && outlookContext"
        :key="grid"
        :grid="grid"
        :context="outlookContext"
      />
      <template v-else-if="detail?.grid_id"
        ><p>{{ detail.xzq_name }}　{{ detail.jd_name }}　·　全天</p>
        <div
          v-for="[key, label, unit] in [
            ['energy_kwh', '日充电量', 'kWh'],
            ['avg_load_kw', '日均功率', 'kW'],
            ['capacity_kw', '装机容量', 'kW'],
            ['load_ratio', '平均负载率', '%'],
            ['pile_cnt', '充电桩数', '根'],
            ['veh_avg', '日均车流', '辆'],
            ['chg_avg', '日均充电车', '辆'],
            ['veh_pile_ratio', '车桩比', '辆/根'],
          ]"
        >
          <span>{{ label }}</span><b>{{
            unit === "%"
              ? pct(detail[key])
              : fmt(detail[key], unit === "根" ? 0 : 2) + " " + unit
          }}</b>
        </div>
      </template>
      <p v-else>{{ detail?.error || "读取中…" }}</p>
      <button v-if="detail?.grid_id" class="link" @click="locate">
        聚焦此网格 <LocateFixed />
      </button>
    </article>
  </section>
</template>
