<template>
  <div ref="chartRef" class="w-full h-full" />
</template>

<script setup lang="ts">
import { ref, watch, onMounted, onBeforeUnmount } from 'vue'
import * as echarts from '@/utils/echarts'
import { chart as palette } from '@/config/palette'
import { registerEchartsDarkTheme } from '~~/composables/useEchartsTheme'
import type { BiasRow } from '@/utils/residuals'

/**
 * Mean model − observation per depth row, with ±1 SD either side, on the
 * sections' sqrt depth scale so it lines up with the panels beside it.
 */

const props = defineProps<{
  rows: BiasRow[]
  /** Deepest depth of the section (m): the bottom of the sqrt scale. */
  bottom: number
  /** Value -> text, in the display unit. */
  format: (v: number) => string
  /** The sections' depth zoom [top, bottom] as axis fractions; null for the whole column. */
  window?: [number, number] | null
}>()

const chartRef = ref<HTMLDivElement | null>(null)
let chart: echarts.ECharts | null = null

const toFrac = (d: number) => Math.sqrt(Math.max(0, d) / props.bottom)
const depthLabel = (f: number) => { const d = f * f * props.bottom; return d.toFixed(d < 10 ? 1 : 0) + 'm' }

function option(): echarts.EChartsOption {
  const line = (pick: (r: BiasRow) => number) => props.rows.map(r => [pick(r), toFrac(r.depth)])
  // A model − obs difference, not model data: neutral, off the model/sensor hues.
  const band = { type: 'line' as const, symbol: 'none', silent: true, lineStyle: { color: palette.muted, width: 1, type: 'dashed' as const }, itemStyle: { color: palette.muted } }
  const reach = Math.max(1e-9, ...props.rows.map(r => Math.abs(r.mean) + r.sd))
  return {
    animation: false,
    grid: { left: 40, right: 10, top: 6, bottom: 28 },
    xAxis: {
      type: 'value', min: -reach, max: reach, splitNumber: 2,
      axisLabel: { fontSize: 9, formatter: (v: number) => props.format(v), hideOverlap: true },
      splitLine: { lineStyle: { color: palette.grid } },
    },
    yAxis: { type: 'value', min: props.window?.[0] ?? 0, max: props.window?.[1] ?? 1, inverse: true, axisLabel: { fontSize: 9, formatter: depthLabel }, splitLine: { show: false } },
    tooltip: {
      trigger: 'axis', axisPointer: { type: 'line', axis: 'y' },
      formatter: (ps) => {
        const r = props.rows[(Array.isArray(ps) ? ps[0]?.dataIndex : ps.dataIndex) ?? -1]
        return r ? `${r.depth.toFixed(0)} m<br>bias <b>${props.format(r.mean)}</b> · SD ${props.format(r.sd)}` : ''
      },
    },
    series: [
      { ...band, name: '−1 SD', data: line(r => r.mean - r.sd) },
      { ...band, name: '+1 SD', data: line(r => r.mean + r.sd) },
      {
        name: 'Bias', type: 'line', symbol: 'none', data: line(r => r.mean),
        lineStyle: { color: palette.accent, width: 1.5 }, itemStyle: { color: palette.accent },
        markLine: { silent: true, symbol: 'none', label: { show: false }, lineStyle: { color: palette.axis, type: 'solid' }, data: [{ xAxis: 0 }] },
      },
    ],
  }
}

watch(() => [props.rows, props.bottom, props.format, props.window], () => chart?.setOption(option(), true))

let resizeObs: ResizeObserver | null = null
onMounted(() => {
  registerEchartsDarkTheme()
  if (!chartRef.value) return
  chart = echarts.init(chartRef.value, 'dark', { renderer: 'canvas' })
  chart.setOption(option())
  resizeObs = new ResizeObserver(() => chart?.resize())
  resizeObs.observe(chartRef.value)
})
onBeforeUnmount(() => { resizeObs?.disconnect(); chart?.dispose(); chart = null })
</script>
