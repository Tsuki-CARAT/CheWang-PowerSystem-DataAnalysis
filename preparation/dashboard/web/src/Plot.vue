<script setup>
import { onMounted, onBeforeUnmount, watch, ref } from "vue";
import { init, use } from "echarts/core";
import { LineChart, BarChart } from "echarts/charts";
import {
  GridComponent,
  TooltipComponent,
  MarkAreaComponent,
  MarkLineComponent,
} from "echarts/components";
import { CanvasRenderer, SVGRenderer } from "echarts/renderers";
import { clock, fmt, last } from "./api";
use([
  LineChart,
  BarChart,
  GridComponent,
  TooltipComponent,
  MarkAreaComponent,
  MarkLineComponent,
  CanvasRenderer,
  SVGRenderer,
]);
const p = defineProps([
  "rows",
  "slot",
  "dt",
  "forecast",
  "chat",
  "big",
  "peakSlot",
  "selectedDay",
]);
const emit = defineEmits(["slot"]);
const el = ref();
const chatPlotHeight = () => {
  if (!p.chat) return undefined;
  const count = (p.rows || []).length;
  const height = count <= 1 ? 126 : count <= 4 ? 174 : count <= 8 ? 226 : 286;
  return `${height}px`;
};
let chart, observer;
function paint() {
  if (!chart) return;
  const rows = p.rows || [],
    big = p.big,
    forecast = p.forecast,
    chat = p.chat,
    bar = chat && chat !== "line";
  const energyRank = chat && rows[0]?.kWh != null;
  const daily = chat && rows[0]?.dt && !bar;
  const formatValue = (n, digits) =>
    energyRank && Number.isFinite(n)
      ? n.toLocaleString("zh-CN", {
          minimumFractionDigits: 2,
          maximumFractionDigits: 4,
        })
      : fmt(n, digits);
  const labels = rows.map((x) =>
    chat && x.slot == null ? String(Object.values(x)[0]) : clock(x.slot),
  );
  const label = {
    color: "#a6b4c6",
    fontSize: chat ? 14 : big ? 16 : 13,
    fontFamily: "Arial,Microsoft YaHei",
  };
  const axis = {
    type: "value",
    axisLabel: {
      ...label,
      formatter: (v) => (v >= 10000 ? +(v / 10000).toFixed(2) + "万" : v),
    },
    splitNumber: forecast && !big ? 2 : 4,
    splitLine: { lineStyle: { color: "#35404d", type: "dashed" } },
  };
  const cat = {
    type: "category",
    data: labels,
    axisLabel: {
      ...label,
      ...(daily ? { formatter: (v) => v.slice(5) } : {}),
      interval: chat ? (rows[0]?.slot != null ? 15 : "auto") : big ? 11 : 15,
    },
    boundaryGap: !!bar,
    axisTick: { show: false },
    axisLine: { lineStyle: { color: "#46505c" } },
  };
  const series = [];
  function line(name, data, color, options = {}) {
    series.push({
      type: "line",
      name,
      data,
      showSymbol: false,
      itemStyle: { color },
      lineStyle: { width: big ? 3 : 2.3 },
      ...options,
    });
  }
  if (chat) {
    const ys = rows.map((x) => Object.values(x).at(-1));
    if (bar)
      series.push({
        type: "bar",
        data: ys,
        itemStyle: {
          color: (d) => (d.dataIndex === 0 ? "#64b2ff" : "#336db4"),
          borderRadius: [0, 3, 3, 0],
        },
        label: {
          show: true,
          position: "right",
          color: "#fff",
          formatter: (o) =>
            formatValue(o.value, Number.isInteger(o.value) ? 0 : 2),
        },
        barMaxWidth: 26,
      });
    else {
      const index = daily && p.selectedDay
        ? rows.findIndex((row) => row.dt === p.selectedDay)
        : p.peakSlot ? rows.findIndex((row) => row.slot === p.peakSlot) : -1;
      const selectedDay = daily && index >= 0 && energyRank;
      const peak =
        index >= 0 &&
        rows[index].kW != null &&
        rows[index].kW === Math.max(...ys.filter(Number.isFinite));
      line(
        energyRank ? "日充电量（kWh）" : peak ? "充电负荷（kW）" : "查询结果",
        ys,
        "#63b1ff",
        peak || selectedDay
          ? {
              showSymbol: true,
              symbol: "circle",
              symbolSize: (_, point) => (point.dataIndex === index ? 9 : 0),
              itemStyle: {
                color: "#ffbf73",
                borderColor: "#152239",
                borderWidth: 1.5,
              },
              lineStyle: { width: big ? 3 : 2.3, color: "#63b1ff" },
              markLine: {
                silent: true,
                symbol: ["none", "none"],
                lineStyle: { color: "#ffbf73", type: "dashed", width: 1.5 },
                label: {
                  formatter: selectedDay
                    ? (ys[index] === Math.max(...ys) ? "最高 " : "最低 ") + labels[index].slice(5)
                    : "峰值 " + labels[index],
                  color: "#ffcb8d",
                  position: "end",
                  rotate: 0,
                  distance: 7,
                  offset: [
                    index === 0 ? 32 : index === rows.length - 1 ? -32 : 0,
                    0,
                  ],
                },
                data: [{ xAxis: index }],
              },
            }
          : {},
      );
    }
  } else {
    const marks = {
      markArea:
        p.dt === last
          ? {
              silent: true,
              itemStyle: { color: "#ff563727" },
              data: [[{ xAxis: 68 }, { xAxis: 79 }]],
            }
          : undefined,
      markLine: p.slot
        ? {
            silent: true,
            animation: false,
            symbol: ["none", "circle"],
            symbolSize: 7,
            label: { show: false },
            lineStyle: { color: "#ffaf66", width: 1.5, type: "solid" },
            data: [{ xAxis: p.slot - 1 }],
          }
        : undefined,
    };
    if (forecast) {
      line(
        "下界",
        rows.map((x) => x.lower_kw),
        "transparent",
        { stack: "range", silent: true, tooltip: { show: false } },
      );
      line(
        "误差带",
        rows.map((x) =>
          x.upper_kw != null && x.lower_kw != null
            ? x.upper_kw - x.lower_kw
            : null,
        ),
        "transparent",
        {
          stack: "range",
          areaStyle: { color: "#51d9d64a" },
          silent: true,
          tooltip: { show: false },
        },
      );
      line(
        "实际",
        rows.map((x) => x.actual_kw),
        "#ff9855",
        marks,
      );
      line(
        "预测",
        rows.map((x) => x.pred_kw),
        "#75f0dc",
        { lineStyle: { type: "dashed", width: big ? 3 : 2 } },
      );
    } else {
      line(
        "充电负荷",
        rows.map((x) => x.charge_load ?? x.charge_load_kw),
        "#ff8756",
        {
          ...marks,
          areaStyle: {
            color: {
              type: "linear",
              x: 0,
              y: 0,
              x2: 0,
              y2: 1,
              colorStops: [
                { offset: 0, color: "#ff723b66" },
                { offset: 1, color: "#ff723b02" },
              ],
            },
          },
        },
      );
      line(
        "车辆",
        rows.map((x) => x.veh ?? x.vehicle_count),
        "#5edfd3",
        { yAxisIndex: 1 },
      );
    }
  }
  chart.setOption(
    {
      animation: false,
      grid: {
        containLabel: true,
        left: big ? 14 : 2,
        right: bar ? 100 : daily ? 35 : big ? 24 : 14,
        top: chat && (p.peakSlot || p.selectedDay) ? 33 : forecast && !big ? 7 : 14,
        bottom: 5,
      },
      tooltip: {
        trigger: "axis",
        confine: true,
        renderMode: "richText",
        backgroundColor: "#131e2c",
        borderColor: "#435160",
        textStyle: { color: "white" },
        valueFormatter: (v) => formatValue(v, 2),
      },
      xAxis: bar ? axis : cat,
      yAxis: bar
        ? { ...cat, inverse: true }
        : forecast || chat
          ? axis
          : [axis, { ...axis, splitLine: { show: false } }],
      series,
    },
    true,
  );
}
onMounted(() => {
  chart = init(
    el.value,
    null,
    el.value.closest(".showcase")
      ? { renderer: "svg" }
      : {
          devicePixelRatio: p.chat
            ? Math.min(3, Math.max(1.5, window.devicePixelRatio))
            : 1.5,
        },
  );
  observer = new ResizeObserver(() => chart.resize());
  observer.observe(el.value);
  chart.getZr().on("click", (e) => {
    if (!p.chat && chart.containPixel("grid", [e.offsetX, e.offsetY]))
      emit("slot", chart.convertFromPixel({ xAxisIndex: 0 }, e.offsetX) + 1);
  });
  paint();
});
watch(() => [p.rows, p.slot, p.big, p.forecast, p.chat, p.peakSlot, p.selectedDay], paint);
onBeforeUnmount(() => {
  observer.disconnect();
  chart.dispose();
});
</script>
<template>
  <div
    ref="el"
    class="plot"
    :class="{ chatPlot: !!chat }"
    :style="chat ? { '--chat-plot-height': chatPlotHeight() } : undefined"
  ></div>
</template>
