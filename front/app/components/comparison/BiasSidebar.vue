<template>
  <aside class="bias-side">
    <div class="text-xs font-semibold">Bias by depth</div>
    <div v-if="stats" class="bias-stats oe-tnum">
      bias {{ format(stats.bias) }} · r {{ stats.r.toFixed(2) }}<br>
      RMSE {{ format(stats.rmse) }} · n {{ stats.n.toLocaleString() }}
    </div>
    <div v-else class="text-xs text-muted">No cells where both have a value in this window.</div>
    <div class="bias-legend oe-tnum" aria-label="Difference colour scale">
      <span class="bias-ramp" :style="{ background: RESIDUAL_RAMP_CSS }" />
      <span class="flex justify-between"><span>{{ format(-reach) }}</span><span>0</span><span>{{ format(reach) }}</span></span>
    </div>
    <div class="grow min-h-[120px]">
      <BiasByDepthChart v-if="stats" :rows="stats.rows" :bottom="bottom" :format="format" :window="window" />
    </div>
  </aside>
</template>

<script setup lang="ts">
import { RESIDUAL_RAMP_CSS, type ResidualStats } from '@/utils/residuals'
import BiasByDepthChart from './BiasByDepthChart.vue'

/** The comparison sections' side column: window statistics, the difference scale's legend, and the bias by depth. */
withDefaults(defineProps<{
  stats: ResidualStats | null
  /** ± reach of the difference colour scale. */
  reach: number
  /** Value -> text with its unit, in the display unit. */
  format: (v: number) => string
  /** Deepest depth of the sections' sqrt scale (m). */
  bottom: number
  /** The sections' depth zoom [top, bottom] as axis fractions; null for the whole column. */
  window?: [number, number] | null
}>(), { window: null })
</script>

<style scoped>
.bias-side {
  width: 220px; flex-shrink: 0; display: flex; flex-direction: column; gap: 6px;
  border-left: 1px solid var(--ui-border); padding-left: 12px;
}
.bias-stats { font-family: var(--font-mono); font-size: 11px; line-height: 1.5; }
.bias-legend { display: flex; flex-direction: column; gap: 2px; font-size: 10px; color: var(--ui-text-muted); }
.bias-ramp { height: 6px; border-radius: 1px; }
</style>
