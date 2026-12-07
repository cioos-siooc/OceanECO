<template>
  <div class="flex flex-col h-full min-h-0">
    <div class="scatter-stats oe-tnum">
      <template v-if="stats">
        bias {{ format(stats.bias) }} · r {{ stats.r.toFixed(2) }} · RMSE {{ format(stats.rmse) }} · n {{ stats.n.toLocaleString() }}
        <span class="text-muted"> · every cell where both have a value in the window{{ points.length < stats.n ? `, ${points.length.toLocaleString()} drawn` : '' }}</span>
      </template>
      <span v-else class="text-muted">No cells where both have a value in this window.</span>
    </div>
    <div ref="chartRef" class="grow min-h-0" />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import * as echarts from '@/utils/echarts'
import { chart as palette } from '@/config/palette'
import { registerEchartsDarkTheme } from '~~/composables/useEchartsTheme'
import { resolveColormap } from '~~/composables/useColormapResolver'
import { useMainStore } from '~/stores/main'
import { residualStats } from '@/utils/residuals'

/**
 * Model against observation for every matched cell of a comparison section
 * (profiler, glider or Argo), coloured by depth, with the 1:1 line and the
 * least-squares fit: which depths carry the misfit, which the sections'
 * bias-by-depth line can only average.
 */

type Grid = (number | null | undefined)[][]

const props = withDefaults(defineProps<{
  depths: number[]
  model: Grid
  obs: Grid
  /** Columns to use; all of them when null. */
  cols?: number[] | null
  /** Value -> text with its unit, in the display unit. */
  format: (v: number) => string
  /** Axis names, e.g. 'Glider (°C)'. */
  obsName: string
  modelName: string
}>(), { cols: null })

// Past this many, every k-th cell is drawn (stats still use all of them).
const MAX_POINTS = 20_000

const mainStore = useMainStore()
const stats = computed(() => residualStats(props.depths, props.model, props.obs, props.cols ?? undefined))

const points = computed(() => {
  const all: [number, number, number][] = []
  props.depths.forEach((depth, r) => {
    const mRow = props.model[r] ?? [], oRow = props.obs[r] ?? []
    for (const c of props.cols ?? mRow.keys()) {
      const m = mRow[c], o = oRow[c]
      if (m != null && o != null) all.push([o, m, depth])
    }
  })
  const k = Math.ceil(all.length / MAX_POINTS)
  return k > 1 ? all.filter((_, i) => i % k === 0) : all
})

/** Least-squares model = slope * obs + intercept over the drawn points. */
const fit = computed(() => {
  const p = points.value
  if (p.length < 2) return null
  let sx = 0, sy = 0, sxx = 0, sxy = 0
  for (const [x, y] of p) { sx += x; sy += y; sxx += x * x; sxy += x * y }
  const n = p.length, den = n * sxx - sx * sx
  if (!den) return null
  const slope = (n * sxy - sx * sy) / den
  return { slope, intercept: (sy - slope * sx) / n }
})

const chartRef = ref<HTMLDivElement | null>(null)
let chart: echarts.ECharts | null = null

function option(): echarts.EChartsOption {
  const p = points.value
  const lo = Math.min(...p.map(q => Math.min(q[0], q[1])))
  const hi = Math.max(...p.map(q => Math.max(q[0], q[1])))
  const maxDepth = Math.max(1, ...p.map(q => q[2]))
  const deep = resolveColormap(mainStore.colormaps, 'deep')?.stops.map(s => s[1]) ?? [palette.sensor, '#13161a']
  const f = fit.value
  return {
    animation: false,
    grid: { left: 56, right: 90, top: 10, bottom: 44 },
    tooltip: {
      trigger: 'item',
      formatter: (q) => {
        const [o, m, d] = (Array.isArray(q) ? q[0] : q)!.value as number[]
        return `${d!.toFixed(0)} m<br>${props.obsName}: <b>${props.format(o!)}</b><br>${props.modelName}: <b>${props.format(m!)}</b>`
      },
    },
    // lo/hi are raw extremes: their labels would print full-precision floats.
    xAxis: { type: 'value', name: props.obsName, nameLocation: 'middle', nameGap: 28, min: lo, max: hi, axisLabel: { fontSize: 10, showMinLabel: false, showMaxLabel: false }, splitLine: { lineStyle: { color: palette.grid } } },
    yAxis: { type: 'value', name: props.modelName, nameLocation: 'middle', nameGap: 40, min: lo, max: hi, axisLabel: { fontSize: 10, showMinLabel: false, showMaxLabel: false }, splitLine: { lineStyle: { color: palette.grid } } },
    visualMap: {
      type: 'continuous', dimension: 2, min: 0, max: maxDepth, inverse: true, calculable: false,
      right: 8, top: 'middle', itemHeight: 140, itemWidth: 10, text: [`${maxDepth.toFixed(0)} m`, '0 m'],
      textStyle: { color: palette.text, fontSize: 10 }, inRange: { color: deep }, seriesIndex: 0,
    },
    series: [
      { type: 'scatter', data: p, symbolSize: 3, itemStyle: { opacity: 0.6 }, progressive: 0 },
      { type: 'line', data: [[lo, lo], [hi, hi]], symbol: 'none', silent: true, lineStyle: { type: 'dashed', color: palette.muted } },
      ...(f ? [{ type: 'line' as const, symbol: 'none', silent: true, lineStyle: { color: palette.model, width: 2 }, data: [[lo, f.slope * lo + f.intercept], [hi, f.slope * hi + f.intercept]] }] : []),
    ],
  }
}

function render() {
  if (!chart) return
  if (!points.value.length) { chart.clear(); return }
  chart.setOption(option(), true)
}
watch(points, render)

let resizeObs: ResizeObserver | null = null
onMounted(() => {
  registerEchartsDarkTheme()
  if (!chartRef.value) return
  chart = echarts.init(chartRef.value, 'dark', { renderer: 'canvas' })
  render()
  resizeObs = new ResizeObserver(() => chart?.resize())
  resizeObs.observe(chartRef.value)
})
onBeforeUnmount(() => { resizeObs?.disconnect(); chart?.dispose(); chart = null })
</script>

<style scoped>
.scatter-stats { font-family: var(--font-mono); font-size: 11px; padding: 2px 0 6px; }
</style>
