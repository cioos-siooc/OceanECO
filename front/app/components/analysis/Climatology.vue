<template>
  <div class="flex h-full" style="overflow:hidden;">
    <div class="p-2 flex flex-col shrink-0" style="width:200px; overflow-y:auto; border-right:1px solid rgba(255,255,255,0.08);">
      <div class="flex items-center justify-between">
        <div class="ctrl-label">Baseline window (± days)</div>
        <UPopover>
          <UButton variant="ghost" color="neutral" size="xs" icon="i-mdi-information-outline" aria-label="How anomalies are computed" class="-mt-1" />
          <template #content>
            <div class="p-3 text-sm" style="max-width:280px;">
              Each year's daily values are plotted as their deviation from a day-of-year climatological mean
              (pooled across all years, smoothed over the baseline window), so it's easy to see which years ran
              warmer/cooler, more/less acidic, etc. relative to the long-term average for that calendar day.
              <p class="mt-2">With the trend removed, the linear trend in the deseasonalized daily anomalies is
              subtracted first, so each year is compared with the normal for its own time rather than the
              whole-record average.</p>
            </div>
          </template>
        </UPopover>
      </div>
      <UInput v-model.number="windowDays" type="number" class="mb-3" min="1" max="30" />
      <USwitch v-model="detrend" label="Remove long-term trend" :disabled="isShortHistory" class="mb-1" />
      <div v-if="detrendResult" class="text-gray-500 mb-3">
        Trend removed: {{ formatDisplayValue(props.variable ?? '', detrendResult.slope * 10, { unit: true }) }} / decade
      </div>
      <div v-else class="mb-3" />

      <UAlert
        v-if="isShortHistory"
        color="warning"
        variant="subtle"
        icon="i-mdi-alert-outline"
        class="mt-3"
        :description="shortHistoryWarning"
      />
    </div>

    <div class="grow" style="min-width:0;">
      <div ref="chartContainerRef" class="w-full h-full" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import * as echarts from '@/utils/echarts'
import { registerEchartsDarkTheme } from '~~/composables/useEchartsTheme'
import { useVariableRegistry } from '~~/composables/useVariableRegistry'
import type { SeriesPoint } from '~~/composables/useAnalysisFetch'
import {
  filterBySeason, groupByYear, breakDataGaps, computeClimatologyBaseline, climatologyForDate, yearColor,
  distinctYearSpan, attachStickyLegendHighlight, detrendSeries,
} from '~~/composables/useAnalysisStatistics'
import { csvMeta, useCsvExport, type CsvDataset } from '~~/composables/useCsvExport'
import { useViewState, useChartZoom } from '~~/composables/useViewState'

const props = defineProps<{ series: SeriesPoint[]; season: string; variable?: string }>()

const { displayUnit, formatDisplayValue } = useVariableRegistry()
const unit = computed(() => props.variable ? displayUnit(props.variable) : '')

const VIEW_SCOPE = 'analysis.climatology'
const field = useViewState(VIEW_SCOPE)
const zoom = useChartZoom(VIEW_SCOPE)

const windowDays = field('windowDays', 5)
// Which year the user isolated by clicking the legend (see attachStickyLegendHighlight).
const stickyYear = field<string | null>('stickyYear', null)
const detrend = field('detrend', false)
const yearSpan = computed(() => distinctYearSpan(props.series))
const isShortHistory = computed(() => yearSpan.value < 2)
// Fitted on the full record before the season filter, so a season view shares the whole-year trend.
const detrendResult = computed(() =>
  detrend.value && !isShortHistory.value ? detrendSeries(props.series, windowDays.value) : null)
const baseSeries = computed(() => detrendResult.value?.series ?? props.series)
const climatology = computed(() => computeClimatologyBaseline(baseSeries.value, windowDays.value))
const shortHistoryWarning = computed(() =>
  `Only ${yearSpan.value} year${yearSpan.value === 1 ? '' : 's'} of data available. The "mean" here isn't a true `
  + `multi-year climatology — it's a local ±${windowDays.value}-day rolling average of this same record, so `
  + `anomalies reflect short-term swings rather than deviation from a stable long-term normal.`)
const seasonalSeries = computed(() => filterBySeason(baseSeries.value, props.season))

// Same synthetic-year-axis trick as the basic tab's overlay chart, so partial years
// and DJF's Dec->Jan->Feb ordering display correctly.
const REF_YEAR = 2000
function overlayTimestamp(iso: string, season: string): number {
  const month = parseInt(iso.slice(5, 7), 10)
  const day = parseInt(iso.slice(8, 10), 10)
  const year = (season === 'djf' && month === 12) ? REF_YEAR - 1 : REF_YEAR
  return Date.UTC(year, month - 1, day)
}

const anomalySeries = computed(() => {
  const climByDoy = new Map(climatology.value.map(c => [c.doy, c]))
  return groupByYear(seasonalSeries.value).map(({ year, data }) => {
    // Gap-broken (not compacted) so a real multi-day data outage within the year renders
    // as a break instead of ECharts bridging it with a straight diagonal.
    const points = breakDataGaps(data).map(d => {
      const x = overlayTimestamp(d.time, props.season)
      if (d.value == null) return [x, null] as [number, number | null]
      const clim = climatologyForDate(climByDoy, d.time)
      if (!clim || Number.isNaN(clim.mean)) return [x, null] as [number, number | null]
      return [x, (d.value as number) - clim.mean] as [number, number | null]
    })
    return { year, points: points.sort((a, b) => a[0] - b[0]) }
  }).filter(s => s.points.some(p => p[1] != null))
})

// ── CSV EXPORT ──────────────────────────────────────────────────────────────
// The chart plots one line per year against a synthetic reference year, which is
// a display trick — the file keeps the real dates and carries the climatological
// mean each anomaly was measured against, so the subtraction is checkable.
const csv = useCsvExport()

const csvAnomalyRows = computed(() => {
  const climByDoy = new Map(climatology.value.map(c => [c.doy, c]))
  const out: Record<string, unknown>[] = []
  for (const d of seasonalSeries.value) {
    if (d.value == null) continue
    const clim = climatologyForDate(climByDoy, d.time)
    if (!clim || Number.isNaN(clim.mean)) continue
    out.push({
      time: d.time,
      year: Number(d.time.slice(0, 4)),
      value: d.value,
      climatology_mean: clim.mean,
      anomaly: (d.value as number) - clim.mean,
    })
  }
  return out
})

if (csv) csv.register((): CsvDataset[] => {
  if (!csvAnomalyRows.value.length) return []
  const u = unit.value || null
  const meta = csvMeta(csv.context.value, [
    ['baseline_half_window_days', windowDays.value],
    ['detrended', !!detrendResult.value],
    ...(detrendResult.value
      ? [['trend_removed_per_year', detrendResult.value.slope] as [string, unknown]]
      : []),
    ...(isShortHistory.value
      ? [['caveat', `only ${yearSpan.value} year(s) of data — the baseline is a local rolling mean, not a stable climatology`] as [string, unknown]]
      : []),
  ])
  return [
    {
      label: 'Anomalies (daily)',
      slug: 'climatology-anomalies',
      columns: [
        { header: 'time', accessorKey: 'time' },
        { header: 'year', accessorKey: 'year' },
        { header: detrendResult.value ? 'value_detrended' : 'value', unit: u, accessorKey: 'value' },
        { header: 'climatology_mean', unit: u, accessorKey: 'climatology_mean' },
        { header: 'anomaly', unit: u, accessorKey: 'anomaly' },
      ],
      rows: csvAnomalyRows.value,
      meta,
    },
    {
      label: 'Day-of-year climatology',
      slug: 'climatology-baseline',
      columns: [
        { header: 'day_of_year', accessorKey: 'doy' },
        { header: 'mean', unit: u, accessorKey: 'mean' },
        { header: 'std', unit: u, accessorKey: 'std' },
        { header: 'p10', unit: u, accessorKey: 'p10' },
        { header: 'p90', unit: u, accessorKey: 'p90' },
        { header: 'n_observations', accessorKey: 'n' },
      ],
      rows: climatology.value as unknown as Record<string, unknown>[],
      meta,
    },
  ]
})

const chartContainerRef = ref<HTMLDivElement | null>(null)
let chartInstance: echarts.ECharts | null = null
let resizeObserver: ResizeObserver | null = null
let applySticky: (() => void) | null = null

// Two things can single out a year: hovering its line (series `triggerLineEvent` makes the
// polyline hit-testable, so ECharts fires mouseover/mouseout and applies `emphasis.focus`)
// and clicking its legend entry (attachStickyLegendHighlight). Either way the axis tooltip
// itself says nothing about which year that is, and with ~20 overlaid lines the highlighted
// one can't be matched to a legend colour by eye — so the tooltip marks that row. Hover wins
// over a sticky selection; with neither, no row is marked.
const hoveredSeries = ref<string | null>(null)
const focusedSeries = computed(() => hoveredSeries.value ?? stickyYear.value)
let cursorPixel: [number, number] | null = null

const DOY_FORMAT = new Intl.DateTimeFormat('en-CA', { month: 'short', day: 'numeric', timeZone: 'UTC' })
function formatDayOfYear(ts: number | string): string {
  const d = new Date(ts)
  return Number.isNaN(d.getTime()) ? String(ts ?? '') : DOY_FORMAT.format(d)
}

function tooltipFormatter(params: any): string {
  const list: any[] = Array.isArray(params) ? params : [params]
  if (!list.length) return ''
  // The x axis is a synthetic reference year (see overlayTimestamp) — printing it would
  // suggest the data is from 2000, so the header is day-of-year only.
  const header = `<div style="margin-bottom:4px;font-weight:600;">${formatDayOfYear(list[0].axisValue)}</div>`
  const rows = list.map((p) => {
    const v = Array.isArray(p.value) ? p.value[1] : p.value
    const text = v == null ? '-' : formatDisplayValue(props.variable ?? '', v)
    const isFocused = focusedSeries.value != null && p.seriesName === focusedSeries.value
    // The tooltip surface follows the ECharts theme, so the focused row is called out with a
    // neutral translucent wash plus the series' own colour as a left rule (readable on either
    // background). The other rows stay at full contrast — they're still there to be read.
    const rowStyle = 'display:flex;align-items:center;gap:6px;padding:1px 6px;margin:0 -4px;'
      + 'border-left:3px solid ' + (isFocused ? p.color : 'transparent') + ';'
      + (isFocused ? 'background:rgba(127,127,127,0.25);border-radius:3px;font-weight:700;' : '')
    return `<div style="${rowStyle}">${p.marker}<span>${p.seriesName}</span>`
      + `<span style="margin-left:auto;">${text}</span></div>`
  }).join('')
  return header + rows
}

// The tooltip only re-renders when the axis value changes, so moving on/off a line without
// moving along x would otherwise leave the previous row bolded.
function refreshTooltip() {
  if (!chartInstance || !cursorPixel) return
  chartInstance.dispatchAction({ type: 'showTip', x: cursorPixel[0], y: cursorPixel[1] })
}

function render() {
  if (!chartContainerRef.value) return
  registerEchartsDarkTheme()
  if (!chartInstance) {
    chartInstance = echarts.init(chartContainerRef.value, 'dark', { renderer: 'canvas' })
    zoom.track(chartInstance)
    chartInstance.getZr().on('mousemove', (e: any) => { cursorPixel = [e.offsetX, e.offsetY] })
    chartInstance.getZr().on('globalout', () => { cursorPixel = null; hoveredSeries.value = null })
    chartInstance.on('mouseover', (p: any) => {
      if (p.componentType !== 'series' || hoveredSeries.value === p.seriesName) return
      hoveredSeries.value = p.seriesName
      refreshTooltip()
    })
    chartInstance.on('mouseout', (p: any) => {
      if (p.componentType !== 'series' || hoveredSeries.value == null) return
      hoveredSeries.value = null
      refreshTooltip()
    })
    applySticky = attachStickyLegendHighlight(chartInstance, {
      initial: stickyYear.value,
      onChange: (name) => { stickyYear.value = name },
    })
  }

  const total = anomalySeries.value.length
  const series = anomalySeries.value.map((s, idx) => ({
    name: String(s.year),
    type: 'line',
    smooth: true,
    symbol: 'none',
    connectNulls: false,
    lineStyle: { width: 1 + (total <= 1 ? 1 : idx / (total - 1)) * 1.5, color: yearColor(idx, total) },
    itemStyle: { color: yearColor(idx, total) },
    data: s.points,
    // Disables the legend's own mouseover/mouseout highlight so it doesn't fight with
    // attachStickyLegendHighlight's click-driven, persistent highlight below.
    legendHoverLink: false,
    // Without this the polyline is silent, so hovering a line neither emphasises it nor
    // fires the mouseover the tooltip's focus marker reads.
    triggerLineEvent: true,
    emphasis: { focus: 'series' },
  }))
  if (series.length) (series[0] as any).markLine = { silent: true, symbol: 'none', lineStyle: { color: '#fff', opacity: 0.4, type: 'solid', width: 1 }, data: [{ yAxis: 0 }] }

  chartInstance.setOption({
    tooltip: { trigger: 'axis', formatter: tooltipFormatter, confine: true },
    legend: { top: 4, type: 'scroll', textStyle: { fontSize: 10 } },
    grid: { left: '4%', right: '3%', bottom: '12%', top: '18%', containLabel: true },
    // Label days, not dates: the axis year is the synthetic REF_YEAR.
    xAxis: { type: 'time', axisLabel: { fontSize: 9, color: '#ccc', formatter: (v: number) => formatDayOfYear(v) } },
    yAxis: {
      type: 'value', name: unit.value ? `Anomaly (${unit.value})` : 'Anomaly',
      nameLocation: 'middle', nameGap: 40, axisLabel: { fontSize: 10, color: '#ccc' }, scale: true,
    },
    dataZoom: [{ type: 'inside', ...zoom.current() }, { type: 'slider', bottom: 4, height: 14, ...zoom.current() }],
    series,
  }, true)
  applySticky?.()
  chartInstance.resize()
}

watch(anomalySeries, () => nextTick(render))

onMounted(() => {
  registerEchartsDarkTheme()
  nextTick(render)
  if (chartContainerRef.value && typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver(() => chartInstance?.resize())
    resizeObserver.observe(chartContainerRef.value)
  }
})

onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  chartInstance?.dispose()
  chartInstance = null
})
</script>

<style scoped>
.ctrl-label {
  margin-bottom: 4px;
}
</style>
