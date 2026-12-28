<script setup>
import { computed } from "vue";
import { describe } from "./answerData.js";
import { Table2, ChartNoAxesCombined, Sparkles } from "lucide-vue-next";
const p = defineProps(["turn", "inline"]);
const data = computed(() => describe(p.turn));
</script>
<template>
  <div :class="inline ? 'inlineReport' : 'tablebody'">
    <template v-if="inline">
      <div class="replyLead">
        <Sparkles />
        <p>
          {{ data.lead
          }}<strong v-if="data.highlight">{{ data.highlight }}</strong
          >{{ data.highlight ? "。" : "" }}
        </p>
      </div>
      <div class="dataHeading">
        <Table2 />查询数据 <small>共 {{ turn.rows.length }} 行</small>
      </div>
    </template>
    <div class="dataScroll" tabindex="0" aria-label="查询数据表">
      <table>
        <thead>
          <tr>
            <th v-if="data.ranked">排名</th>
            <th
              v-for="c in data.columns"
              :key="c.key"
              :class="{ num: c.numeric }"
            >
              {{ c.title }}
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(row, i) in data.values" :key="i">
            <td v-if="data.ranked" class="rankNumber">{{ data.ranks[i] }}</td>
            <td
              v-for="(value, j) in row"
              :key="j"
              :class="{ num: data.columns[j].numeric }"
              :title="String(turn.rows[i][data.columns[j].key] ?? '缺测')"
            >
              {{ value }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-if="inline" class="insight">
      <h3><ChartNoAxesCombined />重点分析</h3>
      <p>{{ data.analysis }}</p>
      <small v-for="warning in turn.warnings" :key="warning">{{
        warning
      }}</small>
    </div>
  </div>
</template>
