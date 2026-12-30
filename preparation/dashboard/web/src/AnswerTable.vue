<script setup>
import { computed } from "vue";
import AnswerParts from "./AnswerParts.vue";
import { describe, resultMarker } from "./answerData.js";
import { Table2, ChartNoAxesCombined, Sparkles } from "lucide-vue-next";
const p = defineProps(["turn", "inline"]);
const data = computed(() => describe(p.turn));
const marker = computed(() => resultMarker(p.turn));
</script>
<template>
  <div :class="inline ? 'inlineReport' : 'tablebody'">
    <template v-if="inline">
      <AnswerParts
        v-if="turn.answer_parts?.length"
        :parts="turn.answer_parts"
      />
      <div v-else class="replyLead">
        <Sparkles />
        <p>
          {{ data.lead
          }}<strong v-if="data.highlight">{{ data.highlight }}</strong
          >{{ data.highlight ? "。" : "" }}
        </p>
      </div>
      <div v-if="turn.insights?.length" class="insight">
        <h3><ChartNoAxesCombined />重点分析</h3>
        <p v-for="note in turn.insights" :key="note">{{ note }}</p>
      </div>
      <div class="dataHeading">
        <Table2 />{{
          turn.answer_parts?.length
            ? turn.answer_parts.find(
                (part) => part.step_id === turn.result_step_id,
              )?.title || "查询数据"
            : "查询数据"
        }}
        <small>共 {{ turn.rows.length }} 行</small>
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
          <tr
            v-for="(row, i) in data.values"
            :key="i"
            :class="{ peakRow: marker?.index === i }"
          >
            <td v-if="data.ranked" class="rankNumber">{{ data.ranks[i] }}</td>
            <td
              v-for="(value, j) in row"
              :key="j"
              :class="{
                num: data.columns[j].numeric,
                longAnswer: ['结果', '结论'].includes(data.columns[j].key),
              }"
              :title="String(turn.rows[i][data.columns[j].key] ?? '缺测')"
            >
              {{ value }}
              <span v-if="j === 0 && marker?.index === i" class="resultMarker">{{ marker.label }}</span>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div
      v-if="inline && data.analysis && !turn.answer_parts?.length && !turn.insights?.length"
      class="insight"
    >
      <h3><ChartNoAxesCombined />重点分析</h3>
      <p>{{ data.analysis }}</p>
    </div>
    <template v-if="inline">
      <small v-for="warning in turn.warnings" :key="warning">{{ warning }}</small>
    </template>
  </div>
</template>
