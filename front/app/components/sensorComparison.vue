<template>
  <div class="comparison-panel flex flex-col h-full" style="overflow:hidden;">

    <!-- MAIN ROW: chart + stats -->
    <div class="flex grow" style="min-height:0; overflow:hidden;">

      <!-- TIME SERIES CHART -->
      <div class="grow flex flex-col" style="min-width:0; overflow:hidden; position:relative;">

        <div
v-show="hasData" ref="timeseriesContainerRef" class="w-full h-full"
          :class="{ 'chart-loading': isLoading && hasData }" />

        <div
v-if="isLoading && !hasData"
          class="flex flex-col items-center justify-center h-full">
          <UIcon name="i-mdi-loading" class="animate-spin size-[36px] text-warning mb-2" />
          <div class="text-warning">{{ loadingStep }}</div>
        </div>

        <UAlert v-else-if="!hasData && errorMessage" color="error" variant="subtle" class="m-3" :description="errorMessage" />

        <div
v-else-if="isVariableDepth && sensorInfo && !hasData"
          class="flex flex-col items-center justify-center h-full text-center px-6">
          <UIcon name="i-mdi-chart-timeline-variant" class="size-[48px] text-teal-400" />
          <div class="text-gray-400 mt-2" style="max-width:280px;">
            This sensor profiles the water column instead of sitting at one depth. Pick a depth
            via the map's depth control to compare it here, or open the Depth sections tab
            above to see its casts against the model at every depth.
          </div>
        </div>

        <div
v-else-if="!hasData && !isLoading"
          class="flex flex-col items-center justify-center h-full text-center px-6">
          <UIcon name="i-mdi-compare-horizontal" class="size-[48px] text-gray-500" />
          <div class="text-gray-500 mt-2">Select a sensor to load the comparison</div>
        </div>
      </div>

      <!-- RIGHT: Stats (the season filter is in the pane toolbar) -->
      <div
class="comparison-stats p-2 flex flex-col"
        style="width:210px; min-width:210px; border-left:1px solid rgba(255,255,255,0.08); overflow:hidden;">

        <template v-if="stats && stats.n > 0">
          <div class="ctrl-label mb-2">Summary Stats</div>

          <div class="stat-row">
            <span class="stat-label">Bias (Model−Obs)</span>
            <span class="stat-value" :class="biasColorClass">
              {{ stats.bias >= 0 ? '+' : '' }}{{ stats.bias.toFixed(3) }}
            </span>
          </div>
          <div class="stat-row">
            <span class="stat-label">RMSE</span>
            <span class="stat-value">{{ stats.rmse.toFixed(3) }}</span>
          </div>
          <div class="stat-row">
            <span class="stat-label">Pearson R</span>
            <span class="stat-value">{{ stats.pearsonR.toFixed(3) }}</span>
          </div>
          <template v-if="residualStats">
            <div class="stat-row">
              <span class="stat-label">Residual std dev</span>
              <span class="stat-value">{{ residualStats.std.toFixed(3) }}</span>
            </div>
            <div class="stat-row">
              <span class="stat-label">Max over / under</span>
              <span class="stat-value">{{ signed(residualStats.maxOver) }} / {{ signed(residualStats.maxUnder) }}</span>
            </div>
            <div class="stat-row" title="Linear drift of the residual over the record">
              <span class="stat-label">Residual trend</span>
              <span class="stat-value" :class="Math.abs(residualStats.trend) > 0.05 ? 'text-amber-lighten-2' : ''">{{ signed(residualStats.trend, 4) }} /yr</span>
            </div>
          </template>
          <div class="stat-row">
            <span class="stat-label">Matched days</span>
            <span class="stat-value">{{ stats.n }}</span>
          </div>
        </template>

        <div
v-else-if="!hasData && !isLoading"
          class="flex items-center justify-center grow">
          <div class="text-gray-500 text-center">Stats appear<br>after loading</div>
        </div>

        <div v-else-if="hasData && stats?.n === 0" class="text-gray-500 mt-2">
          No matched pairs for this season.
        </div>
      </div>
    </div>

  </div>

</template>


<script setup lang="ts">
import { ref, computed, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import * as echarts from '@/utils/echarts'
import { chart as chartPalette } from '@/config/palette'
import moment from 'moment-timezone'
import { registerEchartsDarkTheme } from '~~/composables/useEchartsTheme'
import { useMainStore } from '../stores/main'
import { fetchAnalysisSeries } from '~~/composables/useAnalysisFetch'
import { getSensorTimeseries } from '~~/composables/useSensorTimeseries'
import { availableVariables } from '~~/composables/useAnalysisStatistics'
import { useVariableRegistry } from '~~/composables/useVariableRegistry'
import { useChartZoom } from '~~/composables/useViewState'
import {

  aggregateSensorToDaily,
  buildComparisonSeries,
  filterBySeason,
  maskBySeason,
  computeResidualStats,
  computeComparisonStats,
  type ComparisonPoint,
  type Season,
} from '~~/composables/useComparisonFetch'

const props = defineProps<{ active?: boolean }>()
// The workspace's Scatter/Residuals/Seasonal tabs are derived from exactly these
// pairs — emitting them keeps this component the single fetch owner.
const emit = defineEmits<{ data: [ComparisonPoint[]] }>()
const mainStore = useMainStore()
const { displayUnit, formatDisplayValue } = useVariableRegistry()

// --- STORE-DERIVED STATE ---
const variable = computed(() => mainStore.selected_variable.var)
const depth = computed(() => mainStore.selected_variable.depth_nc)
const selectedSensor = computed(() => mainStore.selectedSensor)

const sensorInfo = computed(() => {
  if (!selectedSensor.value?.id) return null
  return mainStore.sensors.find(s => s.id === selectedSensor.value!.id) ?? null
})

// Registry convention (see process/sensors/erddapTable_to_nc.py): depth === -1 means the
// sensor profiles the water column instead of sitting at one fixed depth. The daily
// single-depth chart below can't represent that — see the Depth Profile tab instead.
const isVariableDepth = computed(() => sensorInfo.value?.depth === -1)

const varName = computed(() =>
  availableVariables.find(v => v.id === variable.value)?.name || variable.value || 'Variable'
)


// --- SEASON FILTER ---
// Store-backed so a shared link reopens with the same zoom on the timeseries
// — see composables/useViewState.ts.
const VIEW_SCOPE = 'comparison.timeseries'
const zoom = useChartZoom(VIEW_SCOPE)

// Shared with the pane's other tabs, which own the toolbar control.
const selectedSeason = computed(() => mainStore.comparisonSeason as Season)

const seasonalData = computed(() => filterBySeason(rawComparisonData.value, selectedSeason.value))

const stats = computed(() =>
  rawComparisonData.value.length ? computeComparisonStats(seasonalData.value) : null
)
// Spread and drift of model − obs; bias (its mean) is already the row above.
const residualStats = computed(() => {
  const pairs = seasonalData.value.filter(p => p.model != null && p.sensor != null)
  return pairs.length ? computeResidualStats(pairs) : null
})
const signed = (v: number, d = 3) => `${v >= 0 ? '+' : ''}${v.toFixed(d)}`

const biasColorClass = computed(() => {
  if (!stats.value) return ''
  return stats.value.bias > 0 ? 'text-red-lighten-2' : 'text-blue-lighten-2'
})

// --- STATE ---
const isLoading = ref(false)
const loadingStep = ref('')
const hasData = ref(false)
const errorMessage = ref<string | null>(null)


const rawComparisonData = ref<ComparisonPoint[]>([])

// Masked (not filtered) so out-of-season stretches show as gaps, not joined lines.
const chartData = computed(() => maskBySeason(rawComparisonData.value, selectedSeason.value))

watch(selectedSeason, () => renderTimeseriesChart())

// --- CHART REFS ---
const timeseriesContainerRef = ref<HTMLDivElement | null>(null)
let tsChart: echarts.ECharts | null = null

// --- SIGNATURE (prevents redundant reloads) ---
function currentSignature(): string {
  return JSON.stringify({ id: selectedSensor.value?.id, variable: variable.value, depth: depth.value, source: mainStore.selected_variable.source })
}
let lastLoadedSig: string | null = null

// --- CHART ---
function initChart() {
  registerEchartsDarkTheme()
  if (tsChart) { tsChart.dispose(); tsChart = null }
  if (timeseriesContainerRef.value)
    tsChart = echarts.init(timeseriesContainerRef.value, 'dark', { renderer: 'canvas' })
    zoom.track(tsChart)
}

const RESID_UNDER = 'Model − obs (under)'

function renderTimeseriesChart() {
  if (!tsChart || !chartData.value.length) return

  const data = chartData.value
  const modelMean = data.map(p => [p.date, p.model])
  const modelMin  = data.map(p => [p.date, p.modelMin])
  const modelMax  = data.map(p => [p.date, p.modelMax])
  const sensor    = data.map(p => [p.date, p.sensor])
  // Split by sign into two clipped series so each fills in its own colour
  // (a piecewise visualMap did this but throws on some gappy data). The raw
  // residual rides along as value[2] for the tooltip.
  const resid = data.map(p => (p.model != null && p.sensor != null ? p.model - p.sensor : null))
  const clip = (r: number | null, keep: boolean) => (r == null ? null : keep ? r : 0)
  const residOver  = data.map((p, i) => [p.date, clip(resid[i]!, resid[i]! >= 0), resid[i]])
  const residUnder = data.map((p, i) => [p.date, clip(resid[i]!, resid[i]! < 0)])
  const unit = displayUnit(variable.value)

  tsChart.setOption({
    tooltip: {
      trigger: 'axis',
      confine: true,
      formatter: (params: any) => {
        const items = (Array.isArray(params) ? params : [params])
          .filter((p: any) => !['Model min', 'Model max', RESID_UNDER].includes(p.seriesName) && p.value?.[1] != null)
        if (!items.length) return ''
        const rawDate = items[0]?.axisValue ?? items[0]?.value?.[0]
        const date = rawDate != null ? new Date(rawDate).toISOString().slice(0, 10) : ''
        let s = `<strong>${date}</strong><br/>`
        for (const p of items) {
          s += `${p.marker} ${p.seriesName}: <strong>${formatDisplayValue(variable.value, Number(p.value[2] ?? p.value[1]))}</strong><br/>`
        }
        return s
      },
    },
    legend: { data: ['Model (mean)', 'Sensor'], top: 4, textStyle: { fontSize: 10 } },
    // Values on top, model − obs underneath on the same time axis (fixed left
    // edge, not containLabel, so the two plots line up).
    grid: [
      { left: 70, right: 16, top: 30, bottom: '42%' },
      { left: 70, right: 16, top: '64%', bottom: 48 },
    ],
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    xAxis: [
      { type: 'time', boundaryGap: false, gridIndex: 0, axisLabel: { show: false } },
      { type: 'time', boundaryGap: false, gridIndex: 1, axisLabel: { fontSize: 9, color: '#ccc' } },
    ],
    yAxis: [
      {
        type: 'value',
        gridIndex: 0,
        name: unit ? `${varName.value} (${unit})` : varName.value,
        nameLocation: 'middle',
        nameGap: 50,
        axisLabel: { fontSize: 10, color: '#ccc' },
        // Fit the data on rounded ticks; 'dataMin'/'dataMax' printed the raw extremes as labels.
        scale: true,
      },
      {
        type: 'value',
        gridIndex: 1,
        name: 'Model − obs',
        nameLocation: 'middle',
        nameGap: 50,
        splitNumber: 2,
        axisLabel: { fontSize: 10, color: '#ccc' },
      },
    ],
    dataZoom: [
      { type: 'inside', xAxisIndex: [0, 1], ...zoom.current() },
      { type: 'slider', xAxisIndex: [0, 1], bottom: 4, height: 16, ...zoom.current() },
    ],
    series: [
      {
        name: 'Model min',
        type: 'line',
        data: modelMin,
        symbol: 'none',
        lineStyle: { color: chartPalette.model, width: 0.8, type: 'dashed', opacity: 0.45 },
        itemStyle: { color: chartPalette.model },
        emphasis: { disabled: true },
        legendHoverLink: false,
        silent: true,
      },
      {
        name: 'Model max',
        type: 'line',
        data: modelMax,
        symbol: 'none',
        lineStyle: { color: chartPalette.model, width: 0.8, type: 'dashed', opacity: 0.45 },
        itemStyle: { color: chartPalette.model },
        emphasis: { disabled: true },
        legendHoverLink: false,
        silent: true,
      },
      {
        name: 'Model (mean)',
        type: 'line',
        data: modelMean,
        symbol: 'none',
        lineStyle: { color: chartPalette.model, width: 1.5 },
        itemStyle: { color: chartPalette.model },
      },
      {
        name: 'Sensor',
        type: 'line',
        data: sensor,
        symbol: 'none',
        connectNulls: false,
        lineStyle: { color: chartPalette.sensor, width: 1.5 },
        itemStyle: { color: chartPalette.sensor },
      },
      ...[[residOver, chartPalette.residualOver, 'Model − obs'], [residUnder, chartPalette.residualUnder, RESID_UNDER]].map(([d, color, name], k) => ({
        name,
        type: 'line',
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: d,
        symbol: 'none',
        connectNulls: false,
        lineStyle: { color, width: 1 },
        itemStyle: { color },
        areaStyle: { color, origin: 0, opacity: 0.45 },
        ...(k === 0 ? { markLine: { symbol: 'none', silent: true, data: [{ yAxis: 0 }], lineStyle: { color: 'rgba(255,255,255,0.35)', type: 'dashed' } } } : {}),
      })),
    ],
  }, true)
  tsChart.resize()
}

// --- DATA LOAD ---
async function loadData() {
  if (!sensorInfo.value || !selectedSensor.value || depth.value == null) return

  const sig = currentSignature()
  isLoading.value = true
  errorMessage.value = null

  try {
    loadingStep.value = 'Fetching sensor data…'
    const toDateStr = moment.utc().format('YYYY-MM-DDTHHmmss')
    // Profilers have no fixed depth of their own (selectedSensor.depth === -1) — use the
    // shared global depth instead, same as Timeseries/Sensor Analysis, so this stays in
    // sync with whatever depth the user picked via the map control or Depth Profile.
    const sensorResp = await getSensorTimeseries(
      selectedSensor.value.id,
      variable.value,
      '2000-01-01T000000',
      toDateStr,
      depth.value,
      isVariableDepth.value ? mainStore.selected_variable.source : null
    )

    const sensorTimes: string[] = sensorResp?.data?.time ?? []
    const sensorValues: (number | null)[] = sensorResp?.data?.value ?? []

    if (!sensorTimes.length) throw new Error('No sensor data found for this variable.')

    const firstYear = parseInt(sensorTimes[0].slice(0, 4), 10)
    const lastYear  = parseInt(sensorTimes[sensorTimes.length - 1].slice(0, 4), 10)

    loadingStep.value = 'Fetching model data…'
    const location = { lat: sensorInfo.value.latitude, lon: sensorInfo.value.longitude }
    const base = { variable: variable.value, depth: depth.value, location, yearRange: [firstYear, lastYear] as [number, number] }

    const [meanData, minData, maxData] = await Promise.all([
      fetchAnalysisSeries({ ...base, stat: 'mean' }),
      fetchAnalysisSeries({ ...base, stat: 'min' }),
      fetchAnalysisSeries({ ...base, stat: 'max' }),
    ])

    loadingStep.value = 'Processing…'
    const sensorDaily = aggregateSensorToDaily(sensorTimes, sensorValues)
    rawComparisonData.value = buildComparisonSeries(meanData, minData, maxData, sensorDaily)
    emit('data', rawComparisonData.value)
    hasData.value = true
    lastLoadedSig = sig

    await nextTick()
    initChart()
    await nextTick()
    renderTimeseriesChart()

  } catch (err: any) {
    errorMessage.value = err?.response?.data?.detail || err?.message || 'Failed to load comparison data.'
    hasData.value = false
  } finally {
    isLoading.value = false
    loadingStep.value = ''
  }
}

// --- WATCHERS ---
// mainStore.unitPreference is included so toggling the display unit
// re-fetches (a cheap cache hit — see useAnalysisFetch.ts/useSensorTimeseries.ts)
// rather than leaving the chart/stats showing stale numbers under the old unit.
watch([selectedSensor, variable, depth, () => mainStore.unitPreference[variable.value], () => mainStore.selected_variable.source], () => {
  // The old guard against reloading while the Advanced dialog was open is gone
  // with the dialog: `props.active` now covers it, since the workspace only
  // marks this tab active while it is the visible one.
  hasData.value = false
  rawComparisonData.value = []
  errorMessage.value = null
  if (tsChart) { tsChart.dispose(); tsChart = null }

  if (props.active && sensorInfo.value && depth.value != null) {
    loadData()
  }
})

// immediate: true also covers first mount — the dialog only creates this component once
// opened, so `active` is already true by then and a plain watch would never see it change.
watch(() => props.active, (active) => {
  if (!active) return
  if (!sensorInfo.value || depth.value == null) return
  const sig = currentSignature()
  if (sig !== lastLoadedSig && !isLoading.value) loadData()
}, { immediate: true })


let resizeObserver: ResizeObserver | null = null
watch(timeseriesContainerRef, (el) => {
  if (resizeObserver) { resizeObserver.disconnect(); resizeObserver = null }
  if (el && typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver(() => { if (tsChart) tsChart.resize() })
    resizeObserver.observe(el)
  }
})

function handleResize() { if (tsChart) tsChart.resize() }

onMounted(() => {
  registerEchartsDarkTheme()
  window.addEventListener('resize', handleResize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
  if (resizeObserver) { resizeObserver.disconnect(); resizeObserver = null }
  if (tsChart) { tsChart.dispose(); tsChart = null }
})
</script>


<style scoped>
.comparison-stats {
  background: rgba(255, 255, 255, 0.02);
}


.comparison-stats :deep(button) {
  font-size: 0.65rem !important;
  letter-spacing: 0.01em !important;
  min-width: 0 !important;
  padding: 0 6px !important;
}

.stat-row {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  margin-bottom: 4px;
}

.stat-label {
  font-size: 0.68rem;
  color: rgba(255, 255, 255, 0.55);
}

.stat-value {
  font-size: 0.72rem;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.chart-loading {
  filter: grayscale(1);
  opacity: 0.45;
  transition: filter 0.4s ease, opacity 0.4s ease;
}
</style>
