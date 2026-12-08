<template>
  <aside class="oe-side oe-side--right bias-side">
    <div class="ctrl-label mb-1">Statistics</div>
    <template v-if="stats">
      <div class="stat-row"><span class="stat-label">Bias (model − obs)</span><span class="stat-value">{{ format(stats.bias) }}</span></div>
      <div class="stat-row"><span class="stat-label">RMSE</span><span class="stat-value">{{ format(stats.rmse) }}</span></div>
      <div class="stat-row"><span class="stat-label">r</span><span class="stat-value">{{ stats.r.toFixed(2) }}</span></div>
      <div class="stat-row"><span class="stat-label">n (cells)</span><span class="stat-value">{{ stats.n.toLocaleString() }}</span></div>
    </template>
    <div v-else class="text-xs text-muted">No cells where both have a value in this window.</div>
    <div class="ctrl-label mt-2">Bias by depth</div>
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
.bias-side { gap: 4px; }
.bias-legend { display: flex; flex-direction: column; gap: 2px; font-size: 10px; color: var(--ui-text-muted); }
.bias-ramp { height: 6px; border-radius: 1px; }
</style>
