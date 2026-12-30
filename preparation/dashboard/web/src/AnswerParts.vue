<script setup>
import Plot from "./Plot.vue";
// Keep each value with its unit across line breaks. Render text only.
const amount = /(\d[\d,]*(?:\.\d+)?\s*(?:kWh|kW|根|%|个百分点))/g;
defineProps({ parts: { type: Array, required: true } });
</script>

<template>
  <ol class="answerParts">
    <li v-for="(part, index) in parts" :key="part.step_id">
      <span class="partNumber">{{ index + 1 }}</span>
      <div>
        <template v-for="(chunk, n) in part.text.split(amount)" :key="n"
          ><strong v-if="n % 2">{{ chunk }}</strong
          ><template v-else>{{ chunk }}</template></template
        >
        <Plot
          v-if="part.rows?.length && part.chart_type"
          :rows="part.rows"
          :chat="part.chart_type"
          :dt="part.scope?.dt"
          :big="false"
        />
      </div>
    </li>
  </ol>
</template>
