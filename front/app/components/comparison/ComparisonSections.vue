<template>
  <div ref="rootRef" class="sections flex flex-col h-full">
    <div class="flex items-center mb-2" style="gap:8px;">
      <SegmentedControl
v-model="binMode" :items="binModeItems" size="xs" :disabled="loading"
        aria-label="Time bin resolution" />
      <AutoColorButton v-if="view !== 'scatter'" :values="() => [...modelPanel?.visibleValues() ?? [], ...sensorPanel?.visibleValues() ?? []]" />
<ColorSettingsButton v-if="view !== 'scatter'" />
      <UIcon v-if="loading" name="i-mdi-loading" class="animate-spin size-[14px] text-primary" />
    </div>

    <ChartContextBar :items="contextItems">
      <template #range>
        <span class="flex items-center">
          <UButton variant="ghost" size="xs" icon="i-mdi-chevron-left" class="-my-1" :disabled="!canPageBack || loading" aria-label="Earlier" @click="page(-1)" />
          <span class="oe-tnum">{{ rangeLabel }}</span>
          <UButton variant="ghost" size="xs" icon="i-mdi-chevron-right" class="-my-1" :disabled="!canPageForward || loading" aria-label="Later" @click="page(1)" />
        </span>
      </template>
    </ChartContextBar>

    <UAlert v-if="loadError" color="error" variant="subtle" class="mb-2 shrink-0" :description="loadError" />

    <!-- Same distinction Explore draws: a sensor moored outside the model
         domain has nothing to compare against, which is a fact about the
         location, not a failed request. -->
    <UAlert
      v-else-if="outOfDomain && !outOfDomainDismissed"
      color="info"
      variant="subtle"
      icon="i-mdi-map-marker-off-outline"
      class="mb-2 shrink-0"
      close
      :title="`Outside the ${sourceLabel()} model domain`"
      :description="`This sensor sits ${outOfDomain.distanceKm.toFixed(0)} km from the nearest model cell, so there is no model section to compare against.`"
      @update:open="outOfDomainDismissed = true"
    />

    <!-- Scatter: the same window's matched cells, model against sensor. -->
    <div v-if="view === 'scatter'" class="grow" style="min-height:0;">
      <SectionScatter
        :depths="shownDepths" :model="shownModelGrid" :obs="shownSensorGrid" :format="fmtVal"
        :obs-name="axisName('Sensor')" :model-name="axisName(sourceLabel())" />
    </div>
    <div v-show="view !== 'scatter'" class="flex grow" style="min-height:0; gap:12px;">
    <div ref="columnRef" class="grow" style="min-height:0; min-width:0;">
      <div class="hm-slot" :style="{ height: panelH + 'px' }">
        <TimeDepthHeatmap
ref="modelPanel" label="Model" :depths="shownDepths" :values="shownModelGrid"
          :bin-count="binCount" :color-fn="colorFn" :gridline-bins="gridlineBins"
          :chart-group="CHART_GROUP" :mark-depth="markDepth" :mark-label="depthLabel" :mark-cell="markCell"
          :tooltip-formatter="cellTooltip" @cell-click="onCellClick" />
      </div>
      <div class="hm-slot" :style="{ height: panelH + 'px' }">
        <TimeDepthHeatmap
ref="sensorPanel" label="Sensor &#183; binned" :depths="shownDepths" :values="shownSensorGrid"
          :bin-count="binCount" :color-fn="colorFn" :gridline-bins="gridlineBins"
          :chart-group="CHART_GROUP" :mark-depth="markDepth" :mark-cell="markCell"
          :tooltip-formatter="cellTooltip" @cell-click="onCellClick" />
      </div>
      <div class="hm-slot" :style="{ height: panelH + 'px' }">
        <TimeDepthHeatmap
ref="diffPanel" label="Model − sensor" :depths="shownDepths" :values="shownDiffGrid"
          :bin-count="binCount" :color-fn="diffColorFn" :gridline-bins="gridlineBins"
          :chart-group="CHART_GROUP" :mark-depth="markDepth" :mark-cell="markCell"
          show-x-axis :x-label="xLabel"
          :tooltip-formatter="cellTooltip" @cell-click="onCellClick" />
      </div>

    </div>
    <BiasSidebar :stats="stats" :reach="diffReach" :format="fmtVal" :bottom="shownDepths[shownDepths.length - 1] ?? 1" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import moment from 'moment'
import { useMainStore, formatDepthLabel } from '../../stores/main'
import { useModelSource } from '~~/composables/useModelSource'
import { fetchDepthProfile, asOutsideDomainError, type DepthProfileResponse, type OutsideDomainError, dataDepthCount } from '~~/composables/useDepthProfileFetch'
import { useVariableRegistry } from '~~/composables/useVariableRegistry'
import { useFieldColorRamp } from '~~/composables/useFieldColorRamp'
import { BIN_CONFIG, useTimeDepthWindow, toApiIso, nearestLevelIdx, binInstant, floorToBin, type BinMode } from '~~/composables/useTimeDepthWindow'
import TimeDepthHeatmap from '../depth/TimeDepthHeatmap.vue'
import AutoColorButton from '../ui/AutoColorButton.vue'
import ColorSettingsButton from '../ui/ColorSettingsButton.vue'
import { csvBinMeta, csvFilename, csvMeta, csvModelColumn, csvTimestamp, useCsvExport, type CsvDataset } from '~~/composables/useCsvExport'
import SegmentedControl from '../ui/SegmentedControl.vue'
import ChartContextBar, { type ContextItem } from '../ChartContextBar.vue'
import { fmtDepth } from '@/utils/format'
import BiasSidebar from './BiasSidebar.vue'
import SectionScatter from './SectionScatter.vue'
import { residualReach, residualRgb, residualStats } from '@/utils/residuals'
import { useViewState } from '~~/composables/useViewState'
const binModeItems = computed(() => AVAILABLE_MODES.map(m => ({ value: m, label: BIN_CONFIG[m].short, title: BIN_CONFIG[m].label })))

/**
 * Model, sensor and model − sensor water columns stacked, for a profiler, with
 * the bias by depth and bias/r/RMSE/n over the window beside them: the same
 * layout as a glider's comparison (glider/GliderSection.vue), on time bins
 * since a profiler stays put. Model and sensor use the map's own colour scale,
 * so a value reads the same colour as it does on the map.
 */

const props = withDefaults(defineProps<{
  active?: boolean
  /** The stacked sections, or a scatter of the same window's matched cells. */
  view?: 'sections' | 'scatter'
}>(), { view: 'sections' })

const mainStore = useMainStore()
const { sourceLabel } = useModelSource()
const { displayUnit, formatDisplayValue } = useVariableRegistry()

const sensorInfo = computed(() => mainStore.sensors.find(s => s.id === mainStore.selectedSensor?.id) ?? null)
const modelSource = computed(() => mainStore.selected_variable.source)
const varId = computed(() => mainStore.selected_variable.var)
const varMeta = computed(() => mainStore.variables.find(v => v.source === modelSource.value && v.var === varId.value) ?? null)

const FALLBACK_DEPTHS = [0.5, 1.5, 3, 5, 7, 10, 14, 19, 25, 32, 40, 50, 62, 76, 92, 110]
const depths = computed<number[]>(() => {
  const numeric = varMeta.value?.depths?.filter(d => d >= 0)
  return numeric && numeric.length > 1 ? [...numeric].sort((a, b) => a - b) : FALLBACK_DEPTHS
})

// Monthly is omitted: no deployed profiler has anything like a 20-year cast record.
const AVAILABLE_MODES: BinMode[] = ['hourly', 'daily']
// Store-backed so a shared link reopens this tab as the sender left it.
const field = useViewState('comparison.sections')
const binMode = field<BinMode>('binMode', 'daily')

const dataFloor = computed(() => sensorInfo.value?.first_data_at ? new Date(sensorInfo.value.first_data_at) : null)
const dataCeil = computed(() => sensorInfo.value?.latest_data_at ? new Date(sensorInfo.value.latest_data_at) : new Date())

const {
  binCount, gridlineBins, windowEnd, windowStart, binStarts,
  canPageBack, canPageForward, page, rangeLabel,
} = useTimeDepthWindow({
  binMode, dataFloor, dataCeil,
  resetOn: [computed(() => mainStore.selectedSensor?.id ?? ''), varId],
})

const modelGrid = ref<(number | null)[][]>([])
const sensorGrid = ref<(number | null)[][]>([])
// Both panels share one depth axis, cut at the deepest level with data in either
// (see dataDepthCount) so a shallow column isn't squeezed into the top strip.
const shownDepthCount = computed(() => dataDepthCount(depths.value.length, modelGrid.value, sensorGrid.value))
const shownDepths = computed(() => depths.value.slice(0, shownDepthCount.value))
const shownModelGrid = computed(() => modelGrid.value.slice(0, shownDepthCount.value))
const shownSensorGrid = computed(() => sensorGrid.value.slice(0, shownDepthCount.value))
const loading = ref(false)
const loadError = ref<string | null>(null)

// Kept out of `loadError` so it renders informationally rather than as a
// failure — see the alert in the template.
const outOfDomain = ref<OutsideDomainError | null>(null)

// Dismissible like Explore's copy of this banner, and scoped the same way: to
// the thing being explained (here the sensor) rather than to the fetch, so
// paging the window does not bring back a banner the user just closed.
const outOfDomainDismissed = ref(false)
watch(() => mainStore.selectedSensor?.id, () => { outOfDomainDismissed.value = false })


function applyResponse(resp: DepthProfileResponse) {
  const timeIndex = new Map<number, number>()
  resp.time.forEach((iso, i) => timeIndex.set(new Date(iso.endsWith('Z') ? iso : iso + 'Z').getTime(), i))

  const ds = depths.value
  const starts = binStarts.value
  const model: (number | null)[][] = ds.map(() => Array(binCount.value).fill(null))
  const sensor: (number | null)[][] = ds.map(() => Array(binCount.value).fill(null))

  ds.forEach((d, li) => {
    const ri = resp.depths.length ? nearestLevelIdx(d, resp.depths) : null
    if (ri === null) return
    for (let bi = 0; bi < binCount.value; bi++) {
      const ti = timeIndex.get(starts[bi]!.getTime())
      if (ti == null) continue
      model[li]![bi] = resp.model[ri]?.[ti] ?? null
      sensor[li]![bi] = resp.sensor?.[ri]?.[ti] ?? null
    }
  })
  modelGrid.value = model
  sensorGrid.value = sensor
}

let fetchSeq = 0
async function fetchWindow() {
  const meta = sensorInfo.value
  if (!meta || meta.depth !== -1 || !varId.value) return
  const reqId = ++fetchSeq
  loading.value = true
  loadError.value = null
  outOfDomain.value = null
  try {
    const resp = await fetchDepthProfile({
      source: modelSource.value,
      var: varId.value,
      sensorId: meta.id,
      lat: meta.latitude,
      lon: meta.longitude,
      fromDate: toApiIso(windowStart.value),
      toDate: toApiIso(windowEnd.value),
      binMode: binMode.value,
    })
    if (reqId !== fetchSeq) return
    applyResponse(resp)
  } catch (err: any) {
    if (reqId !== fetchSeq) return
    const domain = asOutsideDomainError(err)
    if (domain) outOfDomain.value = domain
    else loadError.value = err?.response?.data?.detail || err?.message || 'Failed to load depth sections.'
    modelGrid.value = depths.value.map(() => Array(binCount.value).fill(null))
    sensorGrid.value = depths.value.map(() => Array(binCount.value).fill(null))
  } finally {
    if (reqId === fetchSeq) loading.value = false
  }
}

// mainStore.unitPreference is included so toggling the display unit re-fetches
// (a cheap cache hit — see useDepthProfileFetch.ts) rather than leaving the
// section showing stale numbers under the old unit.
watch([windowEnd, depths, binMode, () => mainStore.selectedSensor?.id, () => props.active, () => mainStore.unitPreference[varId.value]], () => {
  if (props.active) fetchWindow()
}, { immediate: true })

// ── COLOUR — the map's scale, so both panels and the map agree. ──────────────
const { colorFn } = useFieldColorRamp()

// ── DEPTH / HOVER / STATS ────────────────────────────────────────────────────
const selectedDepthIdx = field('selectedDepthIdx', 0)
const markDepth = computed(() => depths.value[selectedDepthIdx.value] ?? null)
// The map's instant and depth as a cell, crosshaired like Explore's sections.
const markCell = computed(() => {
  const dt = mainStore.selected_variable.dt
  if (!dt || selectedDepthIdx.value >= shownDepthCount.value) return null
  const target = floorToBin(moment.utc(dt).toDate(), binMode.value).getTime()
  const binIdx = binStarts.value.findIndex(b => b.getTime() === target)
  return binIdx < 0 ? null : { binIdx, depthIdx: selectedDepthIdx.value }
})
// ── CSV EXPORT ──────────────────────────────────────────────────────────────
// One file, not two: the whole point of this tab is the two panels side by side,
// and splitting them into separate downloads would leave the reader to re-join
// them on (time, depth) to get back what they were looking at. Rows where both
// are empty are dropped — below the seabed that's most of the grid.
const csv = useCsvExport()

const csvSectionRows = computed(() => {
  const ds = depths.value
  const starts = binStarts.value
  const rows: Record<string, unknown>[] = []
  for (let bi = 0; bi < binCount.value; bi++) {
    const t = csvTimestamp(starts[bi])
    for (let li = 0; li < ds.length; li++) {
      const m = modelGrid.value[li]?.[bi] ?? null
      const sv = sensorGrid.value[li]?.[bi] ?? null
      if (m == null && sv == null) continue
      rows.push({
        time: t,
        depth: ds[li],
        model: m,
        sensor: sv,
        difference: (m != null && sv != null) ? m - sv : null,
      })
    }
  }
  return rows
})

if (csv) csv.register((): CsvDataset[] => {
  if (!props.active || !csvSectionRows.value.length) return []
  const u = displayUnit(varId.value) || null
  return [{
    label: 'Depth sections (model & sensor)',
    slug: 'comparison-depth-sections',
    // Named for the paged window it actually holds, not the sensor's whole
    // record — the shared context spans the latter, and a file called
    // 2010–2026 holding one year of it would be a lie.
    filename: csvFilename([
      'comparison-depth-sections',
      varId.value,
      sensorInfo.value?.name,
      csvTimestamp(windowStart.value).slice(0, 10),
      csvTimestamp(windowEnd.value).slice(0, 10),
    ]),
    columns: [
      { header: 'time', accessorKey: 'time' },
      { header: 'depth', unit: 'm', accessorKey: 'depth' },
      { header: csvModelColumn(sourceLabel()), unit: u, accessorKey: 'model' },
      { header: 'sensor', unit: u, accessorKey: 'sensor' },
      { header: 'model_minus_sensor', unit: u, accessorKey: 'difference' },
    ],
    rows: csvSectionRows.value,
    meta: csvMeta(csv.context.value, [
      ...csvBinMeta(binMode.value),
      ['time_range', `${csvTimestamp(windowStart.value)} .. ${csvTimestamp(windowEnd.value)}`],
      ['note', 'sensor casts binned onto the model time/depth grid; cells empty in both are omitted'],
    ]),
  }]
})

const depthLabel = computed(() => {
  const d = depths.value[selectedDepthIdx.value]
  return d != null ? fmtDepth(d) : '—'
})
watch(depths, (ds) => { selectedDepthIdx.value = nearestLevelIdx(mainStore.selected_variable.depth_nc ?? 14, ds) }, { immediate: true })
watch(() => mainStore.selected_variable.depth_nc, (d) => {
  if (d == null || d < 0 || !depths.value.length) return
  selectedDepthIdx.value = nearestLevelIdx(d, depths.value)
})

// Like Explore's sections: the click sets the map's depth and instant, and the
// profile drawer shows this column's model and sensor values.
function onCellClick({ binIdx, depthIdx }: { binIdx: number, depthIdx: number }) {
  selectedDepthIdx.value = depthIdx
  const d = depths.value[depthIdx]
  const start = binStarts.value[binIdx]
  const meta = sensorInfo.value
  const dt = start ? binInstant(start, binMode.value, varMeta.value?.dts) : null
  if (dt != null && meta) {
    mainStore.setProfilerColumn({
      sensorId: meta.id, var: varId.value, source: modelSource.value, dt, binMode: binMode.value,
      depths: shownDepths.value, model: shownModelGrid.value.map(r => r[binIdx] ?? null), sensor: shownSensorGrid.value.map(r => r[binIdx] ?? null),
    })
  }
  mainStore.updateSelectedVariable({
    ...(d != null ? { depth: formatDepthLabel(d), depth_nc: d } : {}),
    ...(dt != null ? { dt: moment.utc(dt) } : {}),
  })
}

// One tooltip for all three panels: the cell's model, sensor and difference.
function cellTooltip(binIdx: number, depthIdx: number): string {
  const mv = shownModelGrid.value[depthIdx]?.[binIdx] ?? null
  const sv = shownSensorGrid.value[depthIdx]?.[binIdx] ?? null
  const dv = (mv == null || sv == null) ? null : mv - sv
  const depth = shownDepths.value[depthIdx]
  const dt = binStarts.value[binIdx]
  const dtStr = dt ? dt.toLocaleString('en-US', binMode.value === 'hourly'
    ? { month: 'short', day: 'numeric', hour: 'numeric', timeZone: 'UTC' }
    : { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' }) : '—'
  return `<div style="opacity:.7;margin-bottom:2px;">${dtStr} &middot; ${depth != null ? fmtDepth(depth) : '—'}</div>`
    + `<div>${sourceLabel()}: <b>${mv == null ? 'no data' : fmtVal(mv)}</b></div>`
    + `<div>Sensor: <b>${sv == null ? 'no cast' : fmtVal(sv)}</b></div>`
    + `<div>Model − sensor: <b>${dv == null ? '—' : `${dv >= 0 ? '+' : ''}${fmtVal(dv)}`}</b></div>`
}

const contextItems = computed<ContextItem[]>(() => [
  { label: 'Range', value: rangeLabel.value },
  { label: 'Scale', value: 'model and sensor on the map\'s colours, the difference on its own', tone: 'muted' },
])

// ── DIFFERENCE AND AGREEMENT — over every depth and bin in the window. ──────
const fmtVal = (v: number) => formatDisplayValue(varId.value, v, { unit: true })
const axisName = (who: string) => { const u = displayUnit(varId.value); return u ? `${who} (${u})` : who }
const shownDiffGrid = computed(() => shownModelGrid.value.map((row, d) => row.map((m, b) => {
  const s = shownSensorGrid.value[d]?.[b]
  return m == null || s == null ? null : m - s
})))
const diffReach = computed(() => residualReach(shownDiffGrid.value))
const diffColorFn = computed(() => {
  const rgb = residualRgb(diffReach.value)
  return (v: number) => `rgb(${rgb(v).map(Math.round).join(',')})`
})
const stats = computed(() => residualStats(shownDepths.value, shownModelGrid.value, shownSensorGrid.value))


function xLabel(binIdx: number) {
  const d = binStarts.value[Math.round(binIdx)]
  return d ? d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' }) : ''
}

// ── LAYOUT ───────────────────────────────────────────────────────────────────
const CHART_GROUP = 'comparisonSections'
const rootRef = ref<HTMLDivElement | null>(null)
const modelPanel = ref<InstanceType<typeof TimeDepthHeatmap> | null>(null)
const sensorPanel = ref<InstanceType<typeof TimeDepthHeatmap> | null>(null)
const diffPanel = ref<InstanceType<typeof TimeDepthHeatmap> | null>(null)
const columnRef = ref<HTMLDivElement | null>(null)
const panelH = ref(200)

function computeLayout() {
  const el = columnRef.value
  if (!el) return
  panelH.value = Math.max(70, Math.floor(el.getBoundingClientRect().height / 3) - 3)
}

function resizeAll() { modelPanel.value?.resize(); sensorPanel.value?.resize(); diffPanel.value?.resize() }

let resizeObs: ResizeObserver | null = null
onMounted(async () => {
  await nextTick()
  computeLayout(); resizeAll()
  if (typeof ResizeObserver !== 'undefined') {
    resizeObs = new ResizeObserver(() => { computeLayout(); resizeAll() })
    if (rootRef.value) resizeObs.observe(rootRef.value)
  }
})
// Hidden panels measure nothing: lay out again when they come back.
watch(() => [props.active, props.view], async () => { if (props.active && props.view !== 'scatter') { await nextTick(); computeLayout(); resizeAll() } })
onBeforeUnmount(() => resizeObs?.disconnect())
</script>

<style scoped>
.sections { min-height: 0; }
.hm-slot { margin-bottom: 3px; }
</style>
