<template>
  <div class="flex flex-col h-full p-3" style="overflow:hidden;">
    <div class="flex items-center mb-2 shrink-0" style="gap:8px; flex-wrap:wrap;">
      <SegmentedControl v-if="kind" v-model="activeTab" :items="tabItems" size="xs" aria-label="Comparison" />
      <SegmentedControl v-if="atOneDepth" v-model="selectedSeason" :items="seasonItems" size="xs" aria-label="Season" />
      <ChartContextBar v-if="sensorInfo" :items="contextItems" class="!mb-0" />
      <UTooltip v-if="sensorInfo" text="Sensor details">
        <UButton variant="outline" color="neutral" size="xs" icon="i-mdi-information-outline" label="Details" class="shrink-0" @click="showSensorInfo = true" />
      </UTooltip>
      <div class="grow" />
      <DownloadButton :datasets="csvDatasets" size="xs" class="shrink-0" />
    </div>

    <div v-if="!kind" class="grow flex flex-col items-center justify-center text-center px-6" style="min-height:0;">
      <UIcon name="i-mdi-compare-horizontal" class="size-[56px] text-gray-500" />
      <div class="text-gray-500 mt-2">Select a sensor, glider or Argo float on the map to compare it against the model.</div>
    </div>

    <!-- A glider or Argo float: its section against the model's, shared with Explore's Glider view. -->
    <div v-else-if="kind === 'glider'" class="grow flex flex-col" style="min-height:0;">
      <GliderSection compare :view="activeTab === 'scatter' ? 'scatter' : 'sections'" :active="active" />
    </div>

    <div v-else class="grow" style="min-height:0; overflow:hidden;">
      <!-- The pane owns the model/sensor fetch and the timeseries chart; the
           statistical views are derived from the same matched pairs, so they
           live behind tabs on this one surface instead of a second dialog.
           It stays active on those tabs too, so they have pairs to show. -->
      <div v-show="activeTab === 'overview'" style="height:100%;">
        <SensorComparison :active="active && (activeTab === 'overview' || isStatsTab)" @data="onComparisonData" />
      </div>

      <!-- A profiler's Sections and Scatter both read its depth sections. -->
      <div v-show="usesSections" style="height:100%;">
        <ComparisonSections
          v-if="kind === 'profiler'" :active="active && usesSections"
          :view="activeTab === 'scatter' ? 'scatter' : 'sections'" />
      </div>

      <div v-if="isStatsTab" class="h-full flex" style="overflow:hidden;">
        <div class="grow flex flex-col" style="min-width:0; min-height:0;">
          <div v-if="!hasChartData" class="flex flex-col items-center justify-center grow text-center">
            <UIcon name="i-mdi-chart-scatter-plot" class="size-[48px] text-gray-500" />
            <div class="text-gray-500 mt-2">No matched pairs for this season.</div>
          </div>
          <div v-else ref="chartRef" class="grow" style="min-height:0;" />
        </div>

        <div
class="adv-sidebar p-3 flex flex-col"
          style="width:240px; min-width:240px; border-left:1px solid rgba(255,255,255,0.08); overflow-y:auto;">
          <div class="ctrl-label mb-1">About</div>
          <p class="mb-4" style="line-height:1.6; color:rgba(255,255,255,0.6);">{{ tabDescription }}</p>
          <template v-if="hasChartData && currentStats.length">
            <div class="ctrl-label mb-2">Statistics</div>
            <div v-for="stat in currentStats" :key="stat.label" class="stat-row">
              <span class="stat-label">{{ stat.label }}</span>
              <span class="stat-value" :class="stat.cls || ''">{{ stat.value }}</span>
            </div>
          </template>
        </div>
      </div>
    </div>
    <SensorInfoDialog v-model:open="showSensorInfo" :sensor="sensorInfo" />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, nextTick, onBeforeUnmount } from 'vue'
import * as echarts from '@/utils/echarts'
import { chart as chartPalette } from '@/config/palette'
import { registerEchartsDarkTheme } from '~~/composables/useEchartsTheme'
import { useMainStore } from '../../stores/main'
import { useModelSource } from '~~/composables/useModelSource'
import { useVariableRegistry } from '~~/composables/useVariableRegistry'
import {
  filterBySeason,
  computeMonthlyClimatology,
  computeScatterStats,
  computeSeasonalCycleStats,
  type ComparisonPoint,
  type Season,
} from '~~/composables/useComparisonFetch'
import SensorComparison from '../sensorComparison.vue'
import ComparisonSections from './ComparisonSections.vue'
import GliderSection from '../glider/GliderSection.vue'
import SegmentedControl from '../ui/SegmentedControl.vue'
import DownloadButton from '../ui/DownloadButton.vue'
import SensorInfoDialog from '../SensorInfoDialog.vue'
import { csvMeta, provideCsvExport, type CsvContext, type CsvDataset } from '~~/composables/useCsvExport'
import { sensorSourceUrl } from '~~/composables/useSensorDownloadLinks'
import ChartContextBar, { type ContextItem } from '../ChartContextBar.vue'
import { depth2txt } from '~~/composables/useSensorFormat'
const seasonItems = [{ value: 'all', label: 'All', title: 'All months' }, { value: 'mam', label: 'MAM', title: 'Spring: March, April, May' }, { value: 'jja', label: 'JJA', title: 'Summer: June, July, August' }, { value: 'son', label: 'SON', title: 'Autumn: September, October, November' }, { value: 'djf', label: 'DJF', title: 'Winter: December, January, February' }]

/**
 * Comparison pane — model vs the selected sensor, glider or Argo float, a
 * footer pane like Analysis so picking another retargets it in place. Kept
 * apart from Analysis: its lenses read matched model/observation pairs, not
 * one series. The footer's maximize button gives the sections their room.
 *
 * Tabs follow what the platform can say. Anything that samples the water
 * column (profiler, glider, float) gets Sections and a Scatter of their
 * matched cells; what stays in one place (mooring, profiler) gets a
 * Timeseries and Seasonal cycle at one depth, which a moving platform would
 * confuse with where it went.
 */

const props = defineProps<{ active?: boolean }>()

const mainStore = useMainStore()
const { sourceLabel: modelLabel } = useModelSource()
const { displayUnit, formatDisplayValue, variableLabel } = useVariableRegistry()
const varUnit = computed(() => displayUnit(mainStore.selected_variable.var))
// Chart readouts (tooltips) round to the selected variable's own precision; the
// stat cards below keep `fmt`'s 3 decimals, where the extra digits are the point.
const fmtVar = (v: number | null | undefined) => formatDisplayValue(mainStore.selected_variable.var, v)

// A glider replaces the sensor here; the store keeps the sensor selected behind it.
const sensorInfo = computed(() => mainStore.selectedGliderId ? null : mainStore.sensors.find(s => s.id === mainStore.selectedSensor?.id) ?? null)
const sensorName = computed(() => sensorInfo.value?.name ?? '')
const isVariableDepth = computed(() => sensorInfo.value?.depth === -1)
type Kind = 'glider' | 'profiler' | 'mooring'
const kind = computed<Kind | null>(() =>
  mainStore.selectedGliderId ? 'glider' : !sensorInfo.value ? null : isVariableDepth.value ? 'profiler' : 'mooring')
const showSensorInfo = ref(false)
// One item per source (see ChartContextBar): the sensor's own depth can differ
// from the model level it's compared at. Sections plot every depth, so no level.
const contextItems = computed<ContextItem[]>(() => {
  if (!sensorInfo.value) return []
  const items: ContextItem[] = [
    { label: 'Field', value: varName.value },
    { label: 'Sensor', value: `${sensorName.value} · ${depth2txt(sensorInfo.value)}` },
  ]
  const d = mainStore.selected_variable.depth_nc
  if (atOneDepth.value && d != null)
    items.push({ label: 'Model', value: d === -1 ? 'bottom' : `${+d.toFixed(1)} m` })
  return items
})
const TAB_ITEMS = {
  sections: { value: 'sections', label: 'Sections' },
  scatter: { value: 'scatter', label: 'Scatter' },
  overview: { value: 'overview', label: 'Timeseries' },
  seasonal: { value: 'seasonal', label: 'Seasonal Cycle' },
} as const
const TABS_BY_KIND: Record<Kind, Tab[]> = {
  glider: ['sections', 'scatter'],
  profiler: ['sections', 'scatter', 'overview', 'seasonal'],
  mooring: ['overview', 'scatter', 'seasonal'],
}
const tabItems = computed(() => (kind.value ? TABS_BY_KIND[kind.value] : []).map(t => TAB_ITEMS[t]))
const varName = computed(() =>
  mainStore.selected_variable.var ? variableLabel(mainStore.selected_variable.var) : 'Variable')

type Tab = 'overview' | 'sections' | 'scatter' | 'seasonal'
// On the store, not a local ref: a share link restores which comparison tab
// was open (see useShareState.ts).
const activeTab = computed<Tab>({
  // 'residuals' was folded into Timeseries; old share links land there.
  get: () => (mainStore.comparisonTab === 'residuals' ? 'overview' : mainStore.comparisonTab) as Tab,
  set: (t) => mainStore.setComparisonTab(t),
})
// The pane's own chart: the seasonal cycle, and a mooring's scatter of daily pairs.
const isStatsTab = computed(() => activeTab.value === 'seasonal' || (activeTab.value === 'scatter' && kind.value === 'mooring'))
// A profiler's Sections and Scatter tabs, both drawn by ComparisonSections.
const usesSections = computed(() => kind.value === 'profiler' && (activeTab.value === 'sections' || activeTab.value === 'scatter'))
// Tabs that compare at the map's one model level, where the season filter and that level apply.
const atOneDepth = computed(() => kind.value !== null && kind.value !== 'glider' && !usesSections.value)

// The store opens each kind of platform on its first tab (selectSensor/selectGlider);
// this only catches a tab that doesn't apply, e.g. from an old share link.
watch([kind, activeTab], ([k, t]) => {
  if (k && !TABS_BY_KIND[k].includes(t)) activeTab.value = TABS_BY_KIND[k][0]!
}, { immediate: true })

// ── MATCHED PAIRS — produced by the overview pane's own fetch and handed up,
// so the statistical tabs never duplicate that request. ──────────────────────
const rawData = ref<ComparisonPoint[]>([])
function onComparisonData(points: ComparisonPoint[]) { rawData.value = points }

const selectedSeason = computed<Season>({
  get: () => mainStore.comparisonSeason as Season,
  set: (v) => mainStore.setComparisonSeason(v),
})
const MONTH_LABELS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

const filteredData = computed(() =>
  filterBySeason(rawData.value, selectedSeason.value).filter(p => p.model != null && p.sensor != null))
const allMatchedData = computed(() => rawData.value.filter(p => p.model != null && p.sensor != null))

const hasChartData = computed(() =>
  activeTab.value === 'seasonal' ? allMatchedData.value.length > 0 : filteredData.value.length > 0)

const scatterStats = computed(() => computeScatterStats(filteredData.value))
const monthlyClim = computed(() => computeMonthlyClimatology(allMatchedData.value))
const seasCycStats = computed(() => computeSeasonalCycleStats(monthlyClim.value))

const fmt = (v: number, d = 3) => v.toFixed(d)
const sign = (v: number, d = 3) => `${v >= 0 ? '+' : ''}${v.toFixed(d)}`

const tabDescription = computed(() => {
  if (activeTab.value === 'scatter')
    return 'Each point is a matched model–observation daily pair. The dashed line is the 1:1 reference; the solid line is the linear best fit. Points above the 1:1 line indicate model overestimation.'
  return 'Climatological monthly means over the full sensor record. Reveals whether the model correctly captures the amplitude and timing of the annual cycle — regardless of the season filter above.'
})

interface StatRow { label: string; value: string; cls?: string }



const currentStats = computed((): StatRow[] => {
  if (activeTab.value === 'scatter') {
    const s = scatterStats.value
    if (!s.n) return []
    return [
      { label: 'R²', value: fmt(s.r2) },
      { label: 'Slope', value: fmt(s.slope), cls: Math.abs(s.slope - 1) > 0.1 ? 'text-amber-lighten-2' : '' },
      { label: 'Intercept', value: sign(s.intercept) },
      { label: 'Pairs', value: String(s.n) },
    ]
  }
  const s = seasCycStats.value
  if (!s) return []
  return [
    { label: 'Model peak', value: MONTH_LABELS[s.modelPeakMonth - 1]! },
    { label: 'Sensor peak', value: MONTH_LABELS[s.sensorPeakMonth - 1]! },
    { label: 'Phase', value: s.phaseOffset === 0 ? 'In phase' : `${sign(s.phaseOffset, 0)} mo` },
    { label: 'Model amplitude', value: fmt(s.modelAmplitude) },
    { label: 'Sensor amplitude', value: fmt(s.sensorAmplitude) },
  ]
})

// ── CSV EXPORT ──────────────────────────────────────────────────────────────
// Every tab here reads the same matched model/observation pairs, so the export
// follows the tab rather than the chart: the pairs as plotted, plus whichever
// derived table the current tab is actually about. The sidebar's statistics go
// into the preamble — they're one result per file, not per row, and `currentStats`
// is already exactly the label/value list the sidebar shows.
const csvContext = computed<CsvContext | null>(() => {
  if (!sensorInfo.value || !mainStore.selected_variable.var) return null
  const dates = rawData.value.map(p => p.date)
  return {
    source: 'comparison',
    sourceLabel: `${modelLabel()} model vs sensor — ${sensorName.value}`,
    sourceUrl: sensorSourceUrl(sensorInfo.value),
    variable: mainStore.selected_variable.var,
    variableName: varName.value,
    unit: varUnit.value,
    depth: isVariableDepth.value ? -1 : (mainStore.selectedSensor?.depth ?? null),
    locationLabel: sensorName.value,
    latitude: sensorInfo.value?.latitude,
    longitude: sensorInfo.value?.longitude,
    timeRange: dates.length ? [dates[0]!, dates[dates.length - 1]!] : null,
    season: isStatsTab.value ? selectedSeason.value : undefined,
  }
})

const csvExport = provideCsvExport(csvContext)
const csvDatasets = csvExport.datasets

const statsMeta = computed(() => currentStats.value.map(s => [s.label, s.value] as [string, unknown]))

csvExport.register((): CsvDataset[] => {
  // Sections and the depth scatter register their own file.
  if (!atOneDepth.value) return []
  const u = varUnit.value || null
  const pairColumns = [
    { header: 'date', accessorKey: 'date' },
    { header: 'model', unit: u, accessorKey: 'model' },
    { header: 'sensor', unit: u, accessorKey: 'sensor' },
    { header: 'difference', unit: u, accessorKey: 'difference' },
  ]
  const withDifference = (points: typeof rawData.value) => points.map(p => ({
    date: p.date,
    model: p.model,
    sensor: p.sensor,
    difference: (p.model != null && p.sensor != null) ? p.model - p.sensor : null,
  }))

  if (activeTab.value === 'overview') {
    if (!rawData.value.length) return []
    return [{
      label: 'Model vs sensor (daily)',
      slug: 'comparison-daily',
      columns: pairColumns,
      rows: withDifference(rawData.value),
      meta: csvMeta(csvContext.value, [
        ['note', 'the full daily record, including days where only one of the two has a value'],
      ]),
    }]
  }

  if (activeTab.value === 'seasonal') {
    if (!monthlyClim.value.length) return []
    return [{
      label: 'Monthly climatology',
      slug: 'comparison-monthly-climatology',
      columns: [
        { header: 'month', accessorKey: 'month' },
        { header: 'model', unit: u, accessorKey: 'model' },
        { header: 'sensor', unit: u, accessorKey: 'sensor' },
        { header: 'difference', unit: u, accessorKey: 'difference' },
      ],
      rows: monthlyClim.value.map(m => ({
        month: MONTH_LABELS[m.month - 1],
        model: m.model,
        sensor: m.sensor,
        difference: (m.model != null && m.sensor != null) ? m.model - m.sensor : null,
      })),
      meta: csvMeta(csvContext.value, [
        ['season', 'full record — the seasonal cycle deliberately ignores the season filter'],
        ...statsMeta.value,
      ]),
    }]
  }

  if (activeTab.value === 'scatter') {
    if (!filteredData.value.length) return []
    return [{
      label: 'Matched pairs',
      slug: 'comparison-scatter',
      columns: pairColumns,
      rows: withDifference(filteredData.value),
      meta: csvMeta(csvContext.value, [
        ['note', 'days where both the model and the sensor have a value'],
        ...statsMeta.value,
      ]),
    }]
  }

  return []
})

// ── CHART ────────────────────────────────────────────────────────────────────
const chartRef = ref<HTMLDivElement | null>(null)
let chart: echarts.ECharts | null = null

function ensureChart() {
  // The stats pane is v-if'd, so leaving it (or hitting "no matched pairs")
  // replaces the chart div; an instance still bound to the old one draws offscreen.
  if (chart && chart.getDom() !== chartRef.value) { chart.dispose(); chart = null }
  if (chart || !chartRef.value) return
  registerEchartsDarkTheme()
  chart = echarts.init(chartRef.value, 'dark', { renderer: 'canvas' })
}

function renderChart() {
  ensureChart()
  if (!chart || !hasChartData.value) return

  if (activeTab.value === 'scatter') {
    const pts = filteredData.value.map(p => [p.sensor as number, p.model as number])
    const lo = Math.min(...pts.map(p => Math.min(p[0]!, p[1]!)))
    const hi = Math.max(...pts.map(p => Math.max(p[0]!, p[1]!)))
    const s = scatterStats.value
    // lo/hi are raw data extremes: hide their labels, or they print full-precision floats.
    chart.setOption({
      tooltip: { trigger: 'item', formatter: (p: any) => `obs ${fmtVar(p.value[0])}<br/>model ${fmtVar(p.value[1])}` },
      grid: { left: 60, right: 30, top: 20, bottom: 50 },
      xAxis: { type: 'value', name: varUnit.value ? `Observed (${varUnit.value})` : 'Observed', nameLocation: 'middle', nameGap: 28, min: lo, max: hi, axisLabel: { fontSize: 10, showMinLabel: false, showMaxLabel: false } },
      yAxis: { type: 'value', name: varUnit.value ? `Model (${varUnit.value})` : 'Model', nameLocation: 'middle', nameGap: 42, min: lo, max: hi, axisLabel: { fontSize: 10, showMinLabel: false, showMaxLabel: false } },
      series: [
        { type: 'scatter', data: pts, symbolSize: 4, itemStyle: { color: chartPalette.model, opacity: 0.55 } },
        { type: 'line', data: [[lo, lo], [hi, hi]], symbol: 'none', lineStyle: { type: 'dashed', color: 'rgba(255,255,255,0.4)' } },
        { type: 'line', symbol: 'none', lineStyle: { color: '#35c2c9', width: 2 },
          data: [[lo, s.slope * lo + s.intercept], [hi, s.slope * hi + s.intercept]] },
      ],
    }, true)
  } else {
    const clim = monthlyClim.value
    chart.setOption({
      tooltip: { trigger: 'axis', valueFormatter: (v: any) => fmtVar(v) },
      legend: { data: ['Model', 'Sensor'], top: 0, textStyle: { fontSize: 10 } },
      grid: { left: 60, right: 30, top: 30, bottom: 50 },
      xAxis: { type: 'category', data: MONTH_LABELS, axisLabel: { fontSize: 10 } },
      yAxis: { type: 'value', name: varUnit.value, nameLocation: 'middle', nameGap: 42, scale: true, axisLabel: { fontSize: 10 } },
      series: [
        { name: 'Model', type: 'line', data: clim.map(m => m.model), symbol: 'circle', symbolSize: 5, lineStyle: { color: chartPalette.model }, itemStyle: { color: chartPalette.model } },
        { name: 'Sensor', type: 'line', data: clim.map(m => m.sensor), symbol: 'circle', symbolSize: 5, lineStyle: { color: chartPalette.sensor }, itemStyle: { color: chartPalette.sensor } },
      ],
    }, true)
  }
  chart.resize()
}

watch([activeTab, selectedSeason, rawData, () => props.active], () => {
  if (!props.active || !isStatsTab.value) return
  nextTick().then(renderChart)
})

// The footer is drag-resizable, so the chart follows its box, not the window.
const resizeObserver = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(() => chart?.resize()) : null
watch(chartRef, (el) => { resizeObserver?.disconnect(); if (el) resizeObserver?.observe(el) })

onBeforeUnmount(() => { resizeObserver?.disconnect(); chart?.dispose(); chart = null })
</script>

<style scoped>

.stat-row {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  padding: 3px 0;
  font-size: 11.5px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.05);
}

.stat-label { color: rgba(255, 255, 255, 0.55); }
.stat-value { font-weight: 700; font-variant-numeric: tabular-nums; }
</style>
