<template>
  <div class="flex h-full" style="overflow:hidden;">
    <div class="oe-side oe-side--left">
      <div class="flex items-center mb-3" style="gap:4px;">
        <SegmentedControl v-model="view" :items="viewItems" size="xs" item-class="px-1.5 whitespace-nowrap" class="grow" aria-label="View" />
        <UPopover>
          <UButton variant="ghost" color="neutral" size="xs" icon="i-mdi-information-outline" aria-label="How events are detected" class="-mt-1" />
          <template #content>
            <div class="p-3 text-sm" style="max-width:280px;">
              Flags days past each threshold: a percentile of a day-of-year
              climatological baseline (marine-heatwave-style methodology), or a fixed value. Merges nearby runs
              and keeps events lasting at least the minimum duration.
              <p class="mt-2">Add a second variable to find compound events: only days when both conditions hold count.</p>
            </div>
          </template>
        </UPopover>
      </div>

      <template v-for="(c, i) in conds" :key="i">
        <div v-if="i > 0" class="ctrl-label text-center">and</div>
        <div class="flex items-center mb-1" style="gap:4px;">
          <UTooltip v-if="i === 0" :text="'The map\'s variable'">
            <div class="font-medium truncate grow">{{ variableLabel(c.variable) }}</div>
          </UTooltip>
          <USelectMenu
v-else :model-value="c.variable" :items="variableChoices(i)" label-key="name" value-key="id" size="xs"
            class="grow min-w-0" :aria-label="`Variable ${i + 1}`" @update:model-value="(v: string) => setCond(i, { variable: v })" />
          <UButton
v-if="i > 0" variant="ghost" color="neutral" size="xs" icon="i-mdi-close"
            :aria-label="`Remove ${variableLabel(c.variable)}`" @click="removeCond(i)" />
        </div>
        <SegmentedControl
:model-value="c.direction" :items="directionItems" size="xs" block class="mb-1"
          :aria-label="`${variableLabel(c.variable)} direction`" @update:model-value="(v: string) => setCond(i, { direction: v as Cond['direction'] })" />
        <SegmentedControl
:model-value="c.mode" :items="thresholdModeItems" size="xs" block class="mb-1"
          :aria-label="`${variableLabel(c.variable)} threshold`" @update:model-value="(v: string) => setCond(i, { mode: v as Cond['mode'] })" />
        <UInput
v-if="c.mode === 'fixed'" :model-value="c.fixed" type="number" size="xs" class="mb-1"
          :aria-label="`${variableLabel(c.variable)} fixed threshold`" @update:model-value="(v: string | number) => setCond(i, { fixed: Number(v) })">
          <template #trailing><span class="text-xs text-muted">{{ displayUnit(c.variable) }}</span></template>
        </UInput>
        <UAlert v-if="i > 0 && extraError[c.variable]" color="error" variant="subtle" class="mb-1 shrink-0" :description="extraError[c.variable]" />
        <div class="mb-2" />
      </template>
      <UTooltip v-if="conds.length < MAX_CONDITIONS" :text="variableChoices(-1).length ? 'Compound events: every condition must hold on the same day' : 'No other variable at this source'">
        <span class="inline-flex w-full"><UButton
variant="outline" color="neutral" size="xs" icon="i-mdi-plus" block class="mb-3"
        label="Add variable" :disabled="!variableChoices(-1).length"
        @click="addCond" /></span>
      </UTooltip>

      <template v-if="conds.some(c => c.mode === 'percentile')">
        <UTooltip text="10 means the 90th percentile above, the 10th below">
          <div class="ctrl-label">Percentile tail (%)</div>
        </UTooltip>
        <UInputNumber invert-wheel-change v-model="tailPct" size="xs" class="mb-3 w-full" :min="0.1" :max="50" :step="1" :step-snapping="false" />
        <div class="ctrl-label">Baseline window (± days)</div>
        <UInputNumber invert-wheel-change v-model="windowDays" size="xs" class="mb-3 w-full" :min="1" :max="30" />
      </template>

      <div class="ctrl-label">Min duration (days)</div>
      <UInputNumber invert-wheel-change v-model="minDurationDays" size="xs" class="mb-3 w-full" :min="1" />

      <div class="ctrl-label">Max merge gap (days)</div>
      <UInputNumber invert-wheel-change v-model="maxGapDays" size="xs" class="mb-3 w-full" :min="0" />

      <UAlert
        v-if="thresholdMode === 'percentile' && isShortHistory"
        color="warning"
        variant="subtle"
        icon="i-mdi-alert-outline"
        class="mt-3"
        :description="shortHistoryWarning"
      />
    </div>

    <!-- One view at a time so the chart gets the full height; a row click
         returns to the chart zoomed on that event or year. -->
    <div class="grow" style="min-width:0; position:relative;">
      <div
v-if="extrasLoading" class="flex items-center justify-center"
        style="position:absolute; inset:0; z-index:1; background:rgba(0,0,0,0.45);">
        <UIcon name="i-mdi-loading" class="animate-spin size-[40px] text-primary" />
      </div>
      <!-- Past a readable panel height the stack scrolls instead of squeezing. -->
      <div v-show="view === 'chart'" ref="chartScrollRef" class="h-full" style="overflow-y:auto;">
        <div ref="chartContainerRef" class="w-full h-full" :style="{ minHeight: `${chartMinPx}px` }" />
      </div>
      <div v-if="view === 'events'" class="h-full p-2" style="overflow-y:auto;">
        <UTable v-model:sorting="sorting1" :columns="eventHeaders" :data="eventRows" class="stats-table" @select="zoomToEvent" />
      </div>
      <div v-if="view === 'years'" class="h-full p-2" style="overflow-y:auto;">
        <UTable v-model:sorting="sorting2" :columns="yearHeaders" :data="yearRows" class="stats-table" @select="zoomToYear" />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import * as echarts from '@/utils/echarts'
import { chart as chartPalette } from '@/config/palette'
import { registerEchartsDarkTheme } from '~~/composables/useEchartsTheme'
import { useVariableRegistry } from '~~/composables/useVariableRegistry'
import type { SeriesPoint, AnalysisLocation } from '~~/composables/useAnalysisFetch'
import SegmentedControl from '../ui/SegmentedControl.vue'
import { useMainStore } from '../../stores/main'
import { csvMeta, useCsvExport, type CsvDataset } from '~~/composables/useCsvExport'
import { useViewState, useChartZoom } from '~~/composables/useViewState'
import {
  filterBySeason, maskBySeason, breakDataGaps, computeClimatologyBaseline, detectExtremeEvents,
  summarizeEventsByYear, distinctYearSpan, climatologyThresholdLookup, fixedThresholdLookup, type ThresholdLookup,
} from '~~/composables/useAnalysisStatistics'

const thresholdModeItems = [{ value: 'percentile', label: 'Percentile' }, { value: 'fixed', label: 'Fixed value' }]
const directionItems = [{ value: 'above', label: 'Above (high)' }, { value: 'below', label: 'Below (low)' }]
const MAX_CONDITIONS = 2
const LINE_COLORS = [chartPalette.accent, ...chartPalette.instruments.slice(1)]

const VIEW_SCOPE = 'analysis.extremes'

const props = defineProps<{
  series: SeriesPoint[]
  season: string
  variable: string
  depth: number
  location: AnalysisLocation
  fetchSeries: (variableId: string, depth: number, location: AnalysisLocation) => Promise<SeriesPoint[]>
  /** What can be added: the selected source's variables. */
  variables: { id: string, name: string }[]
}>()

const mainStore = useMainStore()
const { displayUnit, variableLabel, variableShort, formatDisplayValue } = useVariableRegistry()
const unit = computed(() => displayUnit(props.variable))
const unitSuffix = computed(() => unit.value ? ` (${unit.value})` : '')

const yearSpan = computed(() => distinctYearSpan(props.series))
const isShortHistory = computed(() => yearSpan.value < 2)
const shortHistoryWarning = computed(() =>
  `Only ${yearSpan.value} year${yearSpan.value === 1 ? '' : 's'} of data available. The dashed threshold isn't a `
  + `true multi-year climatology here — it's a local ±${windowDays.value}-day rolling percentile of this same `
  + `record, so it will track short-term swings rather than a stable "normal for this time of year."`)

// Every control here is store-backed so a shared link reopens this tab with the
// sender's parameters, not the defaults — see composables/useViewState.ts.
const field = useViewState(VIEW_SCOPE)

// Direction defaults: low extremes matter for OA-relevant variables, high extremes for temperature.
const LOW_EXTREME_VARS = new Set(['ph_total', 'omega_arag', 'omega_cal', 'dissolved_oxygen'])
const defaultDirection = (id: string) => LOW_EXTREME_VARS.has(id) ? 'below' as const : 'above' as const
const direction = field<'above' | 'below'>('direction', defaultDirection(props.variable))

const thresholdMode = field<'percentile' | 'fixed'>('thresholdMode', 'percentile')
const fixedThreshold = field('fixedThreshold', 0)
const windowDays = field('windowDays', 5)
// Stored as the tail size (10 = p90 above / p10 below) so flipping direction mirrors the
// percentile instead of e.g. keeping 90 and flagging nearly every day as "below".
const tailPct = field('tailPct', 10)
const tail = computed(() => Number.isFinite(tailPct.value) ? Math.min(50, Math.max(0.1, tailPct.value)) : 10)
const condPercentile = (c: { direction: 'above' | 'below' }) => c.direction === 'above' ? 100 - tail.value : tail.value
const ordinal = (n: number) => {
  const r = n % 100, s = (r >= 11 && r <= 13) ? 'th' : ({ 1: 'st', 2: 'nd', 3: 'rd' } as Record<number, string>)[n % 10] ?? 'th'
  return `${n}${s}`
}
const minDurationDays = field('minDurationDays', 5)
const maxGapDays = field('maxGapDays', 2)

// ── CONDITIONS ──────────────────────────────────────────────────────────────
// The first condition is the map's variable (its fields above predate compound
// mode and keep old share links working); the rest are added variables, all of
// which must hold on the same day.
type Cond = { variable: string; direction: 'above' | 'below'; mode: 'percentile' | 'fixed'; fixed: number }
const storedExtras = field<Cond[]>('extra', [])
// Older share links may carry more conditions than are allowed now.
const extras = computed<Cond[]>({
  get: () => storedExtras.value.slice(0, MAX_CONDITIONS - 1),
  set: (v) => { storedExtras.value = v },
})
const conds = computed<Cond[]>(() => [
  { variable: props.variable, direction: direction.value, mode: thresholdMode.value, fixed: fixedThreshold.value },
  ...extras.value,
])

function setCond(i: number, patch: Partial<Cond>) {
  if (i === 0) {
    if (patch.direction) direction.value = patch.direction
    if (patch.mode) thresholdMode.value = patch.mode
    if (patch.fixed !== undefined) fixedThreshold.value = patch.fixed
    return
  }
  extras.value = extras.value.map((c, j) => j === i - 1
    ? { ...c, ...patch, ...(patch.variable ? { direction: defaultDirection(patch.variable), fixed: 0 } : {}) }
    : c)
}
function variableChoices(i: number) {
  const taken = new Set(conds.value.filter((_, j) => j !== i).map(c => c.variable))
  return props.variables.filter(v => !taken.has(v.id))
}
function addCond() {
  const id = variableChoices(-1)[0]?.id
  if (!id || conds.value.length >= MAX_CONDITIONS) return
  extras.value = [...extras.value, { variable: id, direction: defaultDirection(id), mode: 'percentile', fixed: 0 }]
  // The new panel lands at the bottom, maybe below the fold: bring it into view.
  nextTick(() => chartScrollRef.value?.scrollTo({ top: chartScrollRef.value.scrollHeight, behavior: 'smooth' }))
}
function removeCond(i: number) { extras.value = extras.value.filter((_, j) => j !== i - 1) }

// Added variables' full records (their percentiles need every year, like the primary's).
const extraSeries = ref<Record<string, SeriesPoint[]>>({})
const extraError = ref<Record<string, string>>({})
const extrasLoading = ref(false)
let loadId = 0
async function loadExtras() {
  const ids = [...new Set(extras.value.map(c => c.variable))]
  const id = ++loadId
  if (!ids.length) { extrasLoading.value = false; return }
  extrasLoading.value = true
  const series: Record<string, SeriesPoint[]> = {}
  const errors: Record<string, string> = {}
  await Promise.all(ids.map(async v => {
    try {
      series[v] = await props.fetchSeries(v, props.depth, props.location)
      // An empty record would silently zero every compound event.
      if (!series[v].some(d => d.value != null)) errors[v] = `No ${variableLabel(v)} data here.`
    }
    catch (err: any) { errors[v] = err?.response?.data?.detail || err?.message || 'Failed to load this variable.' }
  }))
  if (id !== loadId) return
  extraSeries.value = series
  extraError.value = errors
  extrasLoading.value = false
}
// Unit preferences included so a unit toggle refetches (a cache hit — see useAnalysisFetch.ts).
watch(
  () => JSON.stringify([extras.value.map(c => c.variable), props.depth, props.location, extras.value.map(c => mainStore.unitPreference[c.variable])]),
  loadExtras, { immediate: true },
)

function lookupFor(c: Cond, series: SeriesPoint[]): ThresholdLookup {
  return c.mode === 'percentile'
    ? climatologyThresholdLookup(computeClimatologyBaseline(series, windowDays.value, tail.value), c.direction)
    : fixedThresholdLookup(c.fixed)
}
const crosses = (dir: Cond['direction'], v: number, t: number) => dir === 'above' ? v > t : v < t

const thresholdLookup = computed<ThresholdLookup>(() => lookupFor(conds.value[0]!, props.series))
const extraState = computed(() => extras.value.map((c) => {
  const series = extraSeries.value[c.variable] ?? []
  const byTime = new Map<string, number>()
  for (const d of series) if (d.value != null) byTime.set(d.time, d.value)
  return { cond: c, series, byTime, lookup: lookupFor(c, series) }
}))
// A day with no value for an added variable can't confirm it, so it breaks the run.
const alsoFlagged = computed(() => extraState.value.length
  ? (iso: string) => extraState.value.every(x => {
      const v = x.byTime.get(iso)
      const t = v == null ? undefined : x.lookup(iso)
      return v != null && !!t && crosses(x.cond.direction, v, t.threshold)
    })
  : undefined)

// Shared by the markArea fill and the 'Events' legend swatch so they can't drift apart.
const eventColor = computed(() => direction.value === 'above' ? 'rgba(255,110,118,0.18)' : 'rgba(73,146,255,0.18)')

const seasonalSeries = computed(() => filterBySeason(props.series, props.season))
const events = computed(() => detectExtremeEvents(
  seasonalSeries.value, thresholdLookup.value, direction.value, minDurationDays.value, maxGapDays.value, alsoFlagged.value))
const yearlySummary = computed(() => summarizeEventsByYear(events.value))

// Each added variable's peak departure from its own baseline within an event.
const extraPeaks = computed(() => events.value.map(e => extraState.value.map(x => {
  let peak: number | null = null
  for (const d of x.series) {
    if (d.value == null || d.time < e.startTime || d.time > e.endTime) continue
    const t = x.lookup(d.time)
    if (!t) continue
    const a = d.value - t.baseline
    if (peak == null || (x.cond.direction === 'above' ? a > peak : a < peak)) peak = a
  }
  return peak
})))

// v-data-table sorted by default; TanStack's table needs the initial state given explicitly.
const view = field<'chart' | 'events' | 'years'>('view', 'chart')
const viewItems = computed(() => [
  { value: 'chart', label: 'Chart' },
  { value: 'events', label: `Events (${events.value.length})` },
  { value: 'years', label: 'Years', title: 'Per-year summary' },
])
const sorting1 = field('sorting1', [{ id: 'peakAnomaly', desc: true }])
const sorting2 = field('sorting2', [{ id: 'year', desc: true }])

const isCompound = computed(() => conds.value.length > 1)
const withUnit = (id: string) => displayUnit(id) ? ` (${displayUnit(id)})` : ''
const eventHeaders = computed(() => [
  { header: 'Start', accessorKey: 'startTime' },
  { header: 'End', accessorKey: 'endTime' },
  { header: 'Days', accessorKey: 'durationDays' },
  { header: isCompound.value ? `Peak ${variableShort(props.variable)}${unitSuffix.value}` : `Peak${unitSuffix.value}`, accessorKey: 'peakValue' },
  { header: isCompound.value ? `Δ ${variableShort(props.variable)}${unitSuffix.value}` : `Peak Δ${unitSuffix.value}`, accessorKey: 'peakAnomaly' },
  ...extras.value.map((c, i) => ({ header: `Δ ${variableShort(c.variable)}${withUnit(c.variable)}`, accessorKey: `extra${i}` })),
])
const eventRows = computed(() => events.value.map((e, k) => ({
  startTime: e.startTime, endTime: e.endTime, durationDays: e.durationDays,
  peakValue: formatDisplayValue(props.variable, e.peakValue), peakAnomaly: formatDisplayValue(props.variable, e.peakAnomaly),
  ...Object.fromEntries(extras.value.map((c, i) => [`extra${i}`, formatDisplayValue(c.variable, extraPeaks.value[k]?.[i])])),
})))

const yearHeaders = computed(() => [
  { header: 'Year', accessorKey: 'year' },
  { header: 'Events', accessorKey: 'eventCount' },
  { header: 'Days', accessorKey: 'totalEventDays' },
  { header: `Max Δ${isCompound.value ? ` ${variableShort(props.variable)}` : ''}${unitSuffix.value}`, accessorKey: 'maxIntensity' },
])
const yearRows = computed(() => yearlySummary.value.map(y => ({
  year: y.year, eventCount: y.eventCount, totalEventDays: y.totalEventDays, maxIntensity: formatDisplayValue(props.variable, y.maxIntensity),
})))

// ── CSV EXPORT ──────────────────────────────────────────────────────────────
// Built from `events`/`yearlySummary` rather than the table rows above: those
// carry formatted strings for display, and that rounding must not be what
// lands in a file someone re-analyses. `meanIntensity` rides along too — it's
// already computed and useful, it just has no column to spare on screen.
const csv = useCsvExport()

function condText(c: Cond) {
  return c.mode === 'percentile'
    ? `${variableLabel(c.variable)} ${c.direction} its ${ordinal(condPercentile(c))} percentile of a day-of-year climatology`
    : `${variableLabel(c.variable)} ${c.direction === 'above' ? '>' : '<'} ${c.fixed}${withUnit(c.variable)}`
}
const csvCommonMeta = computed(() => [
  ...conds.value.map((c, i) => [`condition_${i + 1}`, condText(c)] as [string, unknown]),
  ...(conds.value.some(c => c.mode === 'percentile') ? [['baseline_half_window_days', windowDays.value] as [string, unknown]] : []),
  ['min_duration_days', minDurationDays.value] as [string, unknown],
  ['max_merge_gap_days', maxGapDays.value] as [string, unknown],
])

if (csv) csv.register((): CsvDataset[] => [
  {
    label: 'Extreme events',
    slug: 'extreme-events',
    columns: [
      { header: 'start_time', accessorKey: 'startTime' },
      { header: 'end_time', accessorKey: 'endTime' },
      { header: 'duration_days', accessorKey: 'durationDays' },
      { header: 'peak_value', unit: unit.value, accessorKey: 'peakValue' },
      { header: 'peak_anomaly', unit: unit.value, accessorKey: 'peakAnomaly' },
      { header: 'mean_intensity', unit: unit.value, accessorKey: 'meanIntensity' },
      ...extras.value.map((c, i) => ({ header: `${c.variable}_peak_anomaly`, unit: displayUnit(c.variable), accessorKey: `extra${i}` })),
    ],
    rows: events.value.map((e, k) => ({ ...e, ...Object.fromEntries((extraPeaks.value[k] ?? []).map((v, i) => [`extra${i}`, v])) })),
    meta: csvMeta(csv.context.value, csvCommonMeta.value),
  },
  {
    label: 'Per-year summary',
    slug: 'extreme-events-by-year',
    columns: [
      { header: 'year', accessorKey: 'year' },
      { header: 'event_count', accessorKey: 'eventCount' },
      { header: 'total_event_days', accessorKey: 'totalEventDays' },
      { header: 'mean_intensity', unit: unit.value, accessorKey: 'meanIntensity' },
      { header: 'max_intensity', unit: unit.value, accessorKey: 'maxIntensity' },
    ],
    rows: yearlySummary.value as unknown as Record<string, unknown>[],
    meta: csvMeta(csv.context.value, csvCommonMeta.value),
  },
])

// --- CHART ---
const chartContainerRef = ref<HTMLDivElement | null>(null)
let chartInstance: echarts.ECharts | null = null
let resizeObserver: ResizeObserver | null = null
// Preserved across re-renders so changing a param on the left doesn't reset the
// user's zoom — and stored, so a shared link reopens at the same zoom.
const zoom = useChartZoom(VIEW_SCOPE)

// One stacked panel per condition on a shared time axis, laid out in pixels so
// the slider and labels keep their size however tall the pane is.
const TOP_PX = 30, BOTTOM_PX = 48, GAP_PX = 22, LEFT_PX = 64, RIGHT_PX = 24, MIN_PANEL_PX = 120
const chartScrollRef = ref<HTMLDivElement | null>(null)
const chartMinPx = computed(() => TOP_PX + BOTTOM_PX + conds.value.length * (MIN_PANEL_PX + GAP_PX) - GAP_PX)

function render() {
  const el = chartContainerRef.value
  if (!el || !el.clientHeight) return
  registerEchartsDarkTheme()
  if (!chartInstance) {
    chartInstance = echarts.init(el, 'dark', { renderer: 'canvas' })
    zoom.track(chartInstance)
  }

  const panels = [
    { cond: conds.value[0]!, series: props.series, lookup: thresholdLookup.value },
    ...extraState.value.map(x => ({ cond: x.cond, series: x.series, lookup: x.lookup })),
  ]
  const n = panels.length
  const h = Math.max(40, (el.clientHeight - TOP_PX - BOTTOM_PX - GAP_PX * (n - 1)) / n)
  // Every panel spans the same dates, so one zoom range lines them all up.
  const times = panels.flatMap(p => p.series.length ? [p.series[0]!.time, p.series[p.series.length - 1]!.time] : [])
    .map(t => Date.parse(t))
  const [xMin, xMax] = times.length ? [Math.min(...times), Math.max(...times)] : [undefined, undefined]
  const markAreaData = events.value.map(e => [{ xAxis: e.startTime }, { xAxis: e.endTime }])

  const seriesVar: string[] = []
  const series: any[] = []
  panels.forEach((p, i) => {
    // Masked (not compacted) so off-season months render as a real gap in the line
    // instead of a straight diagonal connecting e.g. last August to next March. Gap-broken
    // first so a genuine multi-day data outage (common in sensor telemetry) also renders
    // as a break instead of bridging straight across, on both the value and threshold lines.
    const masked = maskBySeason(breakDataGaps(p.series), props.season)
    const color = LINE_COLORS[i % LINE_COLORS.length]
    series.push({
      name: variableLabel(p.cond.variable), type: 'line', showSymbol: false, connectNulls: false, xAxisIndex: i, yAxisIndex: i,
      data: masked.map(d => [d.time, d.value]),
      lineStyle: { width: 1.2, color }, itemStyle: { color },
      markArea: { itemStyle: { color: eventColor.value }, data: markAreaData },
    })
    series.push({
      name: 'Threshold', type: 'line', showSymbol: false, connectNulls: false, xAxisIndex: i, yAxisIndex: i,
      data: masked.map(d => [d.time, d.value == null ? null : (p.lookup(d.time)?.threshold ?? null)]),
      lineStyle: { width: 1, color: chartPalette.accent, type: 'dashed' }, itemStyle: { color: chartPalette.accent },
    })
    seriesVar.push(p.cond.variable, p.cond.variable)
  })
  // 'Events' is a data-less series whose only job is to give the shaded event
  // bands a legend swatch — markArea itself never appears in the legend.
  series.push({
    name: 'Events', type: 'line', data: [], silent: true, legendHoverLink: false,
    itemStyle: { color: eventColor.value }, lineStyle: { opacity: 0 }, areaStyle: { color: eventColor.value },
  })

  const axisIdx = panels.map((_, i) => i)
  chartInstance.setOption({
    tooltip: {
      trigger: 'axis',
      formatter: (ps: any[]) => [ps[0]?.axisValueLabel, ...ps.filter(p => p.value?.[1] != null)
        .map(p => `${p.marker}${p.seriesName}: ${formatDisplayValue(seriesVar[p.seriesIndex] ?? '', p.value[1])}`)].join('<br/>'),
    },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    legend: { data: [...panels.map(p => variableLabel(p.cond.variable)), 'Threshold', 'Events'], top: 4, textStyle: { fontSize: 10 } },
    grid: panels.map((_, i) => ({ left: LEFT_PX, right: RIGHT_PX, top: TOP_PX + i * (h + GAP_PX), height: h })),
    xAxis: panels.map((_, i) => ({
      type: 'time', gridIndex: i, min: xMin, max: xMax,
      axisLabel: { show: i === n - 1, fontSize: 9, color: '#ccc' }, axisTick: { show: i === n - 1 },
    })),
    yAxis: panels.map((p, i) => ({
      type: 'value', gridIndex: i, scale: true, splitNumber: n > 1 ? 3 : 5,
      name: n > 1 ? `${variableShort(p.cond.variable)}${withUnit(p.cond.variable)}` : unit.value,
      nameLocation: 'middle', nameGap: 44, nameTextStyle: { fontSize: 9 },
      axisLabel: { fontSize: 10, color: '#ccc' },
    })),
    dataZoom: [
      { type: 'inside', xAxisIndex: axisIdx, ...zoom.current() },
      { type: 'slider', xAxisIndex: axisIdx, bottom: 4, height: 14, ...zoom.current() },
    ],
    series,
  }, true)
  chartInstance.resize()
}

watch([events, extraState, direction, thresholdMode, fixedThreshold, () => props.season], () => nextTick(render))
// Back from a table view: the container was hidden, so lay the chart out again.
watch(view, v => { if (v === 'chart') nextTick(render) })

const DAY_MS = 86_400_000
function zoomTo(start: number, end: number) {
  view.value = 'chart'
  nextTick(() => {
    render()
    chartInstance?.dispatchAction({ type: 'dataZoom', startValue: start, endValue: end })
  })
}
// Pads by the event's own length (at least a month) so its build-up and decay show.
function zoomToEvent(_e: Event, row: { original: { startTime: string, endTime: string } }) {
  const s = Date.parse(row.original.startTime), e = Date.parse(row.original.endTime)
  const pad = Math.max(30 * DAY_MS, e - s)
  zoomTo(s - pad, e + pad)
}
function zoomToYear(_e: Event, row: { original: { year: number } }) {
  zoomTo(Date.UTC(row.original.year, 0, 1), Date.UTC(row.original.year + 1, 0, 1))
}

onMounted(() => {
  registerEchartsDarkTheme()
  nextTick(render)
  if (chartContainerRef.value && typeof ResizeObserver !== 'undefined') {
    // Panel heights are in pixels, so a resize re-lays the grids, not just the canvas.
    resizeObserver = new ResizeObserver(() => render())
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

.stats-table :deep(td),
.stats-table :deep(th) {
  font-size: 0.72rem !important;
  padding: 2px 6px !important;
}

</style>
