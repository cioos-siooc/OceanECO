<template>
  <div ref="rootRef" class="model-depth-profile flex flex-col h-full p-3">
    <!-- A glider deployment is its own record, not keyed off the map point. -->
    <GliderSection v-if="viewMode === 'glider' && mainStore.selectedGliderId">
      <template #views>
        <SegmentedControl
:model-value="viewMode" :items="exploreSubViews" size="xs" aria-label="Explore view"
          @update:model-value="(v) => mainStore.setExploreView(v as typeof viewMode.value)" />
      </template>
      <template #actions>
        <DownloadButton :datasets="csvDatasets" size="xs" class="shrink-0" />
      </template>
    </GliderSection>

    <!-- A ship cast is one profile at one moment: nothing to draw over time, and
         the last map point's series would read as the cast's. -->
    <div v-else-if="mainStore.selectedCastId" class="flex flex-col items-center justify-center grow text-center px-6">
      <UIcon name="i-mdi-chart-timeline-variant" class="size-[56px] text-gray-500" />
      <div class="text-gray-500 mt-2">
        A ship cast is a single profile at one moment, so it has no time series. Its profile is in the panel on the right.
      </div>
      <UButton class="mt-3" size="xs" color="neutral" variant="outline" icon="i-mdi-close" @click="mainStore.selectCast(null)">
        Clear cast
      </UButton>
    </div>

    <!-- No point picked yet — the whole view is keyed off one map coordinate. -->
    <div v-else-if="!point" class="flex flex-col items-center justify-center grow text-center px-6">
      <UIcon name="i-mdi-layers-search" class="size-[56px] text-gray-500" />
      <div class="text-gray-500 mt-2">
        Click a point on the map to see its full water-column section over time.
      </div>
    </div>

    <template v-else>
      <div class="flex items-center mb-2" style="gap:8px;">
        <!-- Which record this pane shows. Navigation between panes lives in the
             footer's tab rail (AppNav.vue); these are Explore's own sub-views. -->
        <SegmentedControl
          :model-value="viewMode"
          :items="exploreSubViews"
          size="xs"
          aria-label="Explore view"
          @update:model-value="(v) => mainStore.setExploreView(v as typeof viewMode.value)"
        />
        <SegmentedControl
          v-model="binMode"
          :items="binModeItems"
          size="xs"
          :disabled="loading"
          aria-label="Time bin resolution"
        />
        <AutoColorButton v-if="showSection" :values="() => modelPanel?.visibleValues() ?? []" />
<ColorSettingsButton v-if="showSection" />
        <UIcon v-if="busy" name="i-mdi-loading" class="animate-spin size-[14px] text-primary" />

        <div class="grow" />

        <!-- Model clock: steps/animates which timestamp the raster layer paints.
           Shared across all three sub-views — the depth sections' "MAP" marker
           and the map's own raster layer both read `selected_variable.dt`. -->
        <TimeControls />

        <div class="grow" />
        <DownloadButton :datasets="csvDatasets" size="xs" class="shrink-0" />
      </div>

      <UAlert
        v-if="loadError"
        color="error"
        variant="subtle"
        class="mb-2 shrink-0"
        :description="loadError"
      />

      <!-- Not an error: the user clicked somewhere the model does not reach.
           Informational tone, and it says what *is* on screen rather than only
           what is missing. -->
      <UAlert
        v-else-if="showOutOfDomainAlert"
        color="info"
        variant="subtle"
        icon="i-mdi-map-marker-off-outline"
        class="mb-2 shrink-0"
        close
        :title="`Outside the ${sourceLabel()} model domain (nearest model cell is ${outOfDomain.distanceKm.toFixed(0)} km away)`"
        :description="sensorMeta
          ? `No model values here — the chart shows ${sensorMeta.name} only, at its own depth of ${sensorMeta.depthLabel}.`
          : `No model values here. Pick a point inside the ${sourceLabel()} domain, or select a sensor at this location.`"
        @update:open="outOfDomainDismissed = true"
      />

      <ChartContextBar :items="contextItems">
        <template #range>
          <span class="flex items-center">
            <UButton variant="ghost" size="xs" icon="i-mdi-chevron-left" class="-my-1" :disabled="!canPageBack || loading" aria-label="Earlier" @click="pageWindow(-1)" />
            <UPopover v-model:open="dateMenuOpen" arrow :content="{ side: 'bottom' }" :disabled="loading">
              <UTooltip text="Jump to a date">
                <button type="button" class="ctx-edit"><UIcon name="i-mdi-calendar" class="ctx-edit-icon" />{{ rangeLabel }}</button>
              </UTooltip>
              <template #content>
                <div class="bg-elevated rounded-lg">
                  <UCalendar v-model="pickedCalendarDate" :min-value="minCalendarDate" :max-value="maxCalendarDate" />
                  <div class="flex items-center gap-2 px-2 py-2">
                    <div class="grow" />
                    <UButton variant="outline" color="neutral" @click="dateMenuOpen = false">Cancel</UButton>
                    <UButton color="primary" @click="confirmDatePickAndUnpin">OK</UButton>
                  </div>
                </div>
              </template>
            </UPopover>
            <UButton variant="ghost" size="xs" icon="i-mdi-chevron-right" class="-my-1" :disabled="!canPageForward || loading" aria-label="Later" @click="pageWindow(1)" />
          </span>
        </template>
        <template #point>
          <CoordinateEntry :points="point ? [point] : null" @apply="goToPoint">
            <UTooltip text="Go to coordinates">
              <button type="button" class="ctx-edit"><UIcon name="i-mdi-crosshairs-gps" class="ctx-edit-icon" />{{ pointLabel }}</button>
            </UTooltip>
          </CoordinateEntry>
        </template>
      </ChartContextBar>

      <div class="explore-body">
      <div class="chart-region">
        <!-- One source at a time. Showing model and sensor side by side here is
             what the Comparison tab is for; this tab answers "what does this one
             record look like through the water column". -->
        <div v-if="showSection" class="hm-slot" :style="{ height: sectionH + 'px' }">
          <TimeDepthHeatmap
ref="modelPanel" :label="panelLabel" :depths="shownDepths" :values="shownGrid"
            :bin-count="binCount" :color-fn="seqColorFn" :gridline-bins="gridlineBins" :mark-cell="shownSelectedCell"
            :tooltip-formatter="cellTooltip" show-x-axis :x-label="xLabel" @cell-click="onCellClick" />
        </div>

        <!-- Legend only — per-cell values now show in the heatmap's own ECharts
             tooltip (see `cellTooltip`) instead of a shared readout row here.
             This pane lives in a short resizable footer, so every fixed row
             costs the charts real height: series view has nothing left to put
             here (its field/depth are already in ChartContextBar above), so it
             collapses to zero height rather than an empty bar — kept in the DOM
             either way (not v-if'd out) so computeLayout below still has a real
             rect to measure. -->
        <div ref="depthHeaderRef" class="info-row" :class="{ 'info-row--compact': !showSection }">
          <template v-if="showSection">
            <div class="grow" />
            <!-- Scale is the map's; its colorbar is the legend. Only the
                 "no data" convention is specific to this view. -->
            <div class="legend">
              <span class="swatch-hatch" />
              <span class="legend-label">{{ emptyCellLabel }}</span>
            </div>
          </template>
        </div>

        <div v-if="!showSection" class="line-slot" :style="{ height: chartH + 'px' }">
          <TimeseriesChart
ref="lineChart" :window-start="windowStart" :window-end="chartWindowEnd"
            :grid-left="AXIS_LEFT_PX" :grid-right="DATAZOOM_RIGHT_PX" legend-layout="top" :bin-mode="binMode" />
          <!-- Out-of-domain already has the alert above; repeating it across the
               plot labels a chart that is drawing real sensor data as empty. -->
          <div v-if="emptyReason" class="line-empty">
            <span>{{ emptyReason.text }}</span>
            <UButton v-if="emptyReason.jump" size="xs" variant="soft" class="line-empty__action" @click="jumpToSensorRecord">
              Show its last {{ varName.toLowerCase() }} readings
            </UButton>
          </div>
        </div>

        <div v-if="busy" class="loading-overlay">
          <UIcon name="i-mdi-loading" class="animate-spin size-[40px] text-primary" />
        </div>
      </div>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import moment from 'moment'
import { useMainStore, formatDepthLabel } from '../stores/main'
import { fetchDepthProfile, parseCoverageBound, asOutsideDomainError, type DepthProfileResponse, type OutsideDomainError, dataDepthCount } from '~~/composables/useDepthProfileFetch'
import { useFieldColorRamp } from '~~/composables/useFieldColorRamp'
import { BIN_CONFIG, useTimeDepthWindow, toApiIso, binSeries, floorToBin, nearestLevelIdx, addBins, binInstant, type BinMode } from '~~/composables/useTimeDepthWindow'
import { fetchClimateTimeseries } from '~~/composables/useClimateTimeseries'
import { useModelSource } from '~~/composables/useModelSource'
import { getSensorTimeseries, sensorInstruments } from '~~/composables/useSensorTimeseries'
import { useViewState } from '~~/composables/useViewState'
import { csvBinMeta, csvMeta, csvTimestamp, provideCsvExport, type CsvContext, type CsvDataset } from '~~/composables/useCsvExport'
import { modelCitations } from '@/config/citations'
import { sensorSourceUrl } from '~~/composables/useSensorDownloadLinks'
import { formatDataRange } from '~~/composables/useSensorFormat'
import DownloadButton from './ui/DownloadButton.vue'
import CoordinateEntry from './ui/CoordinateEntry.vue'
import type { LatLng } from '~/utils/coords'
import { fmtCoord, fmtDepth } from '~/utils/format'
import { useVariableRegistry } from '~~/composables/useVariableRegistry'
import TimeDepthHeatmap from './depth/TimeDepthHeatmap.vue'
import AutoColorButton from './ui/AutoColorButton.vue'
import ColorSettingsButton from './ui/ColorSettingsButton.vue'
import TimeseriesChart from './TimeseriesChart.vue'
import TimeControls from './TimeControls.vue'
import ChartContextBar, { type ContextItem } from './ChartContextBar.vue'
import SegmentedControl from './ui/SegmentedControl.vue'
import GliderSection from './glider/GliderSection.vue'
import { toCalendarDate, fromCalendarDate } from '~~/composables/useCalendarDate'

/**
 * Explore: the one footer pane that is tied to the map.
 *
 * It reads the map's coordinate, depth and clock, and offers three ways to look
 * at that point over a shared, paged time window — picked from the toggle at
 * the left of this pane's toolbar (`mainStore.exploreView`, kept on the store
 * because other components switch it too):
 *   series       — the single-depth timeseries: model and sensor overlaid at
 *                  the selected depth, plus the climatology envelope and
 *                  day/night shading
 *   model-depth  — the model's full water column as a time-depth section
 *   sensor-depth — a profiler's binned casts as the same kind of section
 *
 * Only one of the three is ever on screen — the depth sections are pure
 * heatmaps now, not a lens sitting above the timeseries — so each gets the
 * pane's full height. Clicking a section cell always re-centres the map's
 * selected depth and selected time, in every bin mode; hourly additionally
 * snaps the time to the nearest real model output instant (see onCellClick).
 */

const props = defineProps<{ active?: boolean }>()

const mainStore = useMainStore()
const { displayUnit, formatDisplayValue } = useVariableRegistry()

const point = computed(() => mainStore.lastClickedMapPoint)

/** A typed coordinate is a map click without the map: same deselection (index.vue's onMapClick), then bring it into view. */
const pointLabel = computed(() => point.value ? fmtCoord(point.value.lat, point.value.lng) : '')
function goToPoint([p]: LatLng[]) {
  mainStore.setSelectedSensor(null)
  mainStore.selectGlider(null)
  mainStore.selectCast(null)
  mainStore.setLastClickedMapPoint(p!)
  mainStore.setMapCenter(p!)
}
const source = computed(() => mainStore.selected_variable.source)
const { sourceLabel, hasCapability, stepHours } = useModelSource()
const varId = computed(() => mainStore.selected_variable.var)
const varMeta = computed(() => mainStore.variables.find(v => v.source === source.value && v.var === varId.value) ?? null)
const varName = computed(() => varMeta.value?.name || mainStore.variableRegistry[varId.value]?.name || varId.value || 'Variable')

const panelLabel = computed(() => `${showingSensor.value ? 'Sensor · binned' : 'Model'} · ${BIN_CONFIG[binMode.value].short}`)

// ── DEPTH LEVELS — as in the Comparison view: real model levels, minus the -1
// "bottom" pseudo-level which would NaN out the sqrt depth scale. ─────────────
const FALLBACK_DEPTHS = [0.5, 1.5, 3, 5, 7, 10, 14, 19, 25, 32, 40, 50, 62, 76, 92, 110]
const depths = computed<number[]>(() => {
  const numeric = (varMeta.value ?? mainStore.sourceAxes)?.depths?.filter(d => d >= 0)
  return numeric && numeric.length > 1 ? [...numeric].sort((a, b) => a - b) : FALLBACK_DEPTHS
})

// ── WINDOW ────────────────────────────────────────────────────────────────────
// Monthly is offered here (unlike the Comparison view) because the daily table
// reaches back ~two decades at any grid cell — see the coverage note below.
const AVAILABLE_MODES: BinMode[] = ['hourly', 'daily', 'monthly']
const pickedCalendarDate = computed({
  get: () => toCalendarDate(pickedDate.value),
  set: (v) => { pickedDate.value = fromCalendarDate(v) },
})
const minCalendarDate = computed(() => toCalendarDate(minDateStr.value) ?? undefined)
const maxCalendarDate = computed(() => toCalendarDate(maxDateStr.value) ?? undefined)
const binModeItems = computed(() => AVAILABLE_MODES.map(m => ({ value: m, label: BIN_CONFIG[m].short, title: BIN_CONFIG[m].label })))
// Lives in the store, not a local ref: the vertical profile drawer (a sibling
// under index.vue, not a child of this panel) reads it to aggregate its own
// profile the same way this panel's depth section is currently binned.
const binMode = computed<BinMode>({
  get: () => mainStore.exploreBinMode,
  set: (m) => mainStore.setExploreBinMode(m),
})

// Coverage differs per bin mode (hourly and daily are different tables, nearly
// two decades apart), and is per grid cell, so it can only come from the
// backend. Until the first response lands, seed the ceiling from the variable's
// own timestamp list — always a valid instant to anchor the first window at —
// and leave the floor open.
const coverage = ref<{ from: Date | null, to: Date | null }>({ from: null, to: null })
// Another model's record says nothing about this one's: cleared before the
// window resets to latest (flush 'sync' runs ahead of that 'pre' watcher), so
// the reset lands on the new source's own latest instant.
watch(source, () => { coverage.value = { from: null, to: null } }, { flush: 'sync' })
const latestKnownDt = computed(() => {
  const dts = varMeta.value?.dts
  const last = dts?.length ? dts[dts.length - 1] : null
  return last ? new Date(typeof last === 'string' && !String(last).endsWith('Z') ? `${last}Z` : last) : new Date()
})
// A variable the model lacks plots the selected sensor alone, over its own record.
// shortcut: the sensor's span across all its variables, not this one's; per-variable dates would need the API.
const sensorSpan = computed(() => {
  const rec = mainStore.unmodelled ? mainStore.sensors.find(s => s.id === mainStore.selectedSensor?.id) : null
  const at = (t?: string | null) => t ? new Date(t.endsWith('Z') ? t : `${t}Z`) : null
  return rec ? { from: at(rec.first_data_at), to: at(rec.latest_data_at) } : null
})
const dataFloor = computed(() => sensorSpan.value?.from ?? coverage.value.from)
const dataCeil = computed(() => sensorSpan.value?.to ?? coverage.value.to ?? latestKnownDt.value)

const {
  binCount, gridlineBins, windowEnd, windowStart, binStarts,
  canPageBack, canPageForward, page, clampWindowEnd, latestWindowEnd, rangeLabel,
  dateMenuOpen, pickedDate, minDateStr, maxDateStr, confirmDatePick,
} = useTimeDepthWindow({
  binMode, dataFloor, dataCeil,
  resetOn: [computed(() => `${point.value?.lat},${point.value?.lng}`), source, varId],
})

// Only meaningful at the live edge — paging back into history is "what
// happened then", not "what's next" — so this tracks whether the window is
// still following "latest" rather than sitting wherever a manual page/jump
// left it. Reset on every trigger that snaps the window back to latest
// (mirrors useTimeDepthWindow's own `resetOn`+binMode watch); cleared by the
// wrapped page()/confirmDatePick() below, and re-set if paging happens to
// land back on the live edge.
const pinnedToLatest = ref(true)
watch([point, source, varId], () => { pinnedToLatest.value = true })
// A mode switch keeps the selected instant in view instead of jumping to latest.
// Registered after useTimeDepthWindow's own binMode reset, so this one wins.
watch(binMode, (mode: BinMode) => {
  const dt = mainStore.selected_variable.dt
  if (!dt) { pinnedToLatest.value = true; return }
  const centred = addBins(floorToBin(moment.utc(dt).toDate(), mode), Math.ceil(binCount.value / 2), mode)
  windowEnd.value = clampWindowEnd(centred)
  pinnedToLatest.value = !canPageForward.value
})

// The section's own highlighted cell — replaces the old horizontal depth
// line now that there's no companion line chart below the section for a
// line to mean "this is the depth it's plotted at". Derived straight from
// the universal selected instant/depth (`selected_variable.dt`/
// `selectedDepthIdx`) rather than tracked separately, so the mark stays in
// sync no matter what moved that state — a cell click here, the time
// controls, a click on the timeseries chart, the map's own depth picker.
// Falls out of the visible window automatically (no match found) rather than
// needing an explicit reset watcher — paging back into view brings it back.
const selectedCell = computed<{ binIdx: number, depthIdx: number } | null>(() => {
  const dt = mainStore.selected_variable.dt
  if (!dt) return null
  const target = floorToBin(moment.utc(dt).toDate(), binMode.value).getTime()
  const binIdx = binStarts.value.findIndex(b => b.getTime() === target)
  if (binIdx < 0) return null
  return { binIdx, depthIdx: selectedDepthIdx.value }
})
const shownSelectedCell = computed(() =>
  selectedCell.value && selectedCell.value.depthIdx < shownDepthCount.value ? selectedCell.value : null)

function pageWindow(dir: number) {
  page(dir)
  pinnedToLatest.value = !canPageForward.value
}
function confirmDatePickAndUnpin() {
  confirmDatePick()
  pinnedToLatest.value = !canPageForward.value
}

// The paging window (above) is deliberately clamped to real data — the section
// can't render bins that don't exist. But the single-depth line chart used to
// double as a "coming days" preview: climatology has no dependency on model
// runs, so it can draw out past the last ingested point even though the model
// and sensor lines simply stop there.
//
// Hourly-only: the old feature this restores. Daily/monthly stay strictly
// data-bound — no NOW marker there, since a 1-year/20-year window makes even
// a same-bin nudge toward "today" visually meaningless.
const FUTURE_PREVIEW_DAYS = 5
const chartWindowEnd = computed(() => {
  if (viewMode.value !== 'series' || binMode.value !== 'hourly' || canPageForward.value) return windowEnd.value
  return new Date(windowEnd.value.getTime() + FUTURE_PREVIEW_DAYS * 86400e3)
})

// A mode switch re-anchors the window off the *previous* mode's coverage,
// which can be stale or from a different table entirely (daily/monthly reach
// further back, the hourly table's own ceiling lags "now" differently) — the
// window can land short of the new mode's real ceiling as easily as past it.
// While pinned to latest, always re-snap to the fresh ceiling in *either*
// direction once real coverage lands; only clamp (bounds-check, no snap-up)
// once the user has manually paged or jumped away from the live edge.
//
// Compared by timestamp, not identity: both paths hand back a fresh Date when
// they move the window, and assigning one unconditionally would retrigger the
// fetch that produced this very coverage — a refetch loop that also pins
// `loading` on, disabling the mode toggle.
watch(coverage, () => {
  // A shared link's window anchor is claimed here rather than on mount: the
  // composable resets the window to "latest" immediately (and again on every
  // resetOn change), so anything set earlier would be overwritten before the
  // first render. One-shot — `take` nulls the slot — so paging afterwards
  // behaves exactly as it does in a normal session.
  const restored = mainStore.takePendingWindowEnd()
  if (restored) {
    pinnedToLatest.value = false
    windowEnd.value = clampWindowEnd(new Date(restored))
    return
  }
  const next = pinnedToLatest.value ? latestWindowEnd.value : clampWindowEnd(windowEnd.value)
  if (next.getTime() !== windowEnd.value.getTime()) windowEnd.value = next
})

// Mirrored onto the store for share capture only (the Share button lives in
// the app header, outside this panel). This panel stays the sole writer.
watch(windowEnd, (d) => mainStore.setExploreWindowEnd(d.getTime()), { immediate: true })

// ── DATA ──────────────────────────────────────────────────────────────────────
const grid = ref<(number | null)[][]>([])
const sensorGrid = ref<(number | null)[][] | null>(null)
// The bottom layer at this cell, per bin; plotted when the map is at "bottom".
const bottomRow = ref<(number | null)[]>([])
const atBottom = computed(() => mainStore.selected_variable.depth_nc === -1)
const loading = ref(false)
// The line chart plots model + sensor + climatology in one go; the spinner covers all three.
const sensorLoading = ref(false)
const climLoading = ref(false)
const busy = computed(() => loading.value || (viewMode.value === 'series' && (sensorLoading.value || climLoading.value)))
const loadError = ref<string | null>(null)

/**
 * Set when the API reports this point has no model cell within range — a
 * separate ref from `loadError` on purpose. Clicking a deep-ocean mooring
 * outside the SalishSeaCast domain is a normal, deliberate thing to do, and a
 * red "failed to load" alert framed the user's own valid sensor data as a
 * malfunction. This drives an informational note instead, and lets the context
 * bar say *why* the model line is missing rather than leaving a model depth
 * sitting unexplained next to a sensor-only chart.
 */
const outOfDomain = ref<OutsideDomainError | null>(null)

/** Which model cell answered, and how far it snapped. From the last success. */
const gridCell = ref<{ lat: number, lon: number, distanceKm: number } | null>(null)

/**
 * The out-of-domain banner explains a situation once; the context bar's
 * `MODEL outside domain (N km)` item is the durable readout, so dismissing the
 * banner loses nothing. Scoped to the coordinate rather than to the fetch:
 * paging the window or switching bin mode refetches the same out-of-domain
 * point and must not resurrect a banner the user just closed, while a click on
 * a *different* point is a new thing to explain and earns the banner back.
 */
const outOfDomainDismissed = ref(false)
watch(point, () => { outOfDomainDismissed.value = false })
const showOutOfDomainAlert = computed(() => !!outOfDomain.value && !outOfDomainDismissed.value)

// Far enough that the point the chart describes is not the point that was
// clicked. Below this a snap is just grid resolution and not worth a word.
const FAR_SNAP_KM = 3

/**
 * Only a *profiler* sensor (`sensors.depth === -1`) casts through the whole
 * water column, so only it has something to put beside a model section. A
 * fixed-depth sensor is a single row and belongs in the Comparison pane's
 * timeseries instead. Centralised on the store (`selectedProfilerSensorId`)
 * since index.vue's nav rail needs the same "is a profiler selected" check to
 * decide whether to offer the Sensor depth sub-view at all.
 */
const sensorId = computed(() => mainStore.selectedProfilerSensorId)
const hasSensorGrid = computed(() => !!sensorGrid.value)

/**
 * The selected sensor's own identity and deployment depth — the number the
 * user just read off the sensor card, which the chart and the map box both
 * need to name explicitly so it is never confused with a model level. Any
 * selected sensor, not just a profiler: a fixed-depth mooring is exactly the
 * case that made the two depths collide.
 */
const sensorMeta = computed(() => {
  const sel = mainStore.selectedSensor
  if (!sel?.id) return null
  const rec = mainStore.sensors.find(s => s.id === sel.id)
  // Rounded exactly as `composables/useSensorFormat.ts`'s `depth2txt` rounds it. The user is
  // being asked to compare this number against the one on the sensor card;
  // the raw stored float (1256.830810546875) reads as a different figure.
  const depthLabel = sel.depth === -1
    ? 'full column'
    : sel.depth === 0 ? 'surface' : `${sel.depth.toFixed(0)} m`
  return { name: rec?.name ?? 'Sensor', depth: sel.depth, depthLabel, span: rec ? formatDataRange(rec) : '' }
})

const viewMode = computed(() => mainStore.exploreView)
// Sensor depth is always listed but disabled until a profiler is selected —
// the same `selectedProfilerSensorId` the section fetch keys off, so the
// toggle and the panel never disagree about whether it's available.
const exploreSubViews = computed(() => {
  // A glider's section is the only view about the glider; the others show the
  // last map click or sensor, so they're hidden until the glider is cleared.
  if (mainStore.selectedGliderId) {
    const argo = mainStore.selectedGliderId.startsWith('argo-')
    return [{ value: 'glider', label: argo ? 'Argo float' : 'Glider', title: argo ? 'The selected Argo float, profile by profile' : 'The selected glider deployment along its track' }]
  }
  const hasProfiler = !!mainStore.selectedProfilerSensorId
  return [
    { value: 'series', label: 'Timeseries' },
    { value: 'model-depth', label: 'Model depth' },
    {
      value: 'sensor-depth', label: 'Sensor depth', disabled: !hasProfiler,
      title: hasProfiler ? "The sensor's own depth section" : 'Select a profiling sensor first',
    },
  ]
})
// Losing the profiler strands sensor-depth with nothing to draw.
watch(sensorId, (id) => { if (!id && viewMode.value === 'sensor-depth') mainStore.setExploreView('series') })

const showSection = computed(() => viewMode.value === 'model-depth' || viewMode.value === 'sensor-depth')
const showingSensor = computed(() => viewMode.value === 'sensor-depth' && hasSensorGrid.value)
const activeGrid = computed(() => showingSensor.value ? sensorGrid.value! : grid.value)
// The panel only gets the levels down to the deepest one with data, so a shallow
// column (a 30 m inlet) fills the panel instead of the top of a 0–442 m axis.
const shownDepthCount = computed(() => dataDepthCount(depths.value.length, activeGrid.value))
const shownDepths = computed(() => depths.value.slice(0, shownDepthCount.value))
// A model with a longer step than the hourly bins (LiveOcean, 4 h) paints each
// output across the bins up to its next one, instead of 1-hour slivers.
const shownGrid = computed(() => {
  const rows = activeGrid.value?.slice(0, shownDepthCount.value) ?? []
  const step = binMode.value === 'hourly' && !showingSensor.value ? stepHours() : 1
  if (step === 1) return rows
  const starts = binStarts.value
  return rows.map(row => {
    let held: number | null = null
    return row.map((v, bi) => {
      if (starts[bi]!.getUTCHours() % step === 0) held = v
      return v ?? held
    })
  })
})
const emptyCellLabel = computed(() => showingSensor.value ? 'no cast in this bin' : 'no model data (below seabed)')




function applyResponse(resp: DepthProfileResponse) {
  const timeIndex = new Map<number, number>()
  resp.time.forEach((iso, i) => timeIndex.set(new Date(iso.endsWith('Z') ? iso : iso + 'Z').getTime(), i))

  const ds = depths.value
  const starts = binStarts.value
  const next: (number | null)[][] = ds.map(() => Array(binCount.value).fill(null))
  const nextSensor: (number | null)[][] | null = resp.sensor
    ? ds.map(() => Array(binCount.value).fill(null))
    : null

  ds.forEach((d, li) => {
    const ri = resp.depths.length ? nearestLevelIdx(d, resp.depths) : null
    if (ri === null) return
    for (let bi = 0; bi < binCount.value; bi++) {
      const ti = timeIndex.get(starts[bi]!.getTime())
      if (ti == null) continue
      next[li]![bi] = resp.model[ri]?.[ti] ?? null
      if (nextSensor) nextSensor[li]![bi] = resp.sensor?.[ri]?.[ti] ?? null
    }
  })
  grid.value = next
  sensorGrid.value = nextSensor
  bottomRow.value = starts.map((b) => {
    const ti = timeIndex.get(b.getTime())
    return ti == null ? null : (resp.bottom?.[ti] ?? null)
  })

  gridCell.value = resp.grid ?? null
  mainStore.setModelDomainStatus({ inDomain: true, distanceKm: resp.grid?.distanceKm ?? null })

  if (resp.coverage) {
    coverage.value = {
      from: parseCoverageBound(resp.coverage.from),
      to: parseCoverageBound(resp.coverage.to),
    }
  }
}

/**
 * The sensor's own series for the timeseries overlay. Separate from the section
 * fetch on purpose: the section only exists for profilers, but *any* selected
 * sensor should show up on the chart — a fixed-depth mooring at its own depth,
 * a profiler at whichever depth is currently selected.
 *
 * The raw response comes back at the sensor's native reporting cadence, which
 * can be far denser than the model's own bins (e.g. minute-scale readings
 * against monthly model points) — plotted raw, it drowns the model line out.
 * Binned here to the same `binStarts` buckets via `binSeries` (mean, matching
 * how the model's own hourly/monthly bins are aggregated server-side) so the
 * overlay reads as a comparable trace at every bin mode, not a scribble.
 */
const sensorSeries = ref<{ time: string[]; value: (number | null)[] } | null>(null)
// The variable's whole record at this sensor, sent with an empty window.
const sensorRecord = ref<{ from: string; to: string } | null>(null)

/**
 * A sensor can have several instruments for one variable (an ONC site's CTDs on
 * child locations). The overlay above is their priority merge; "Compare
 * instruments" swaps it for each instrument's own series, binned the same way,
 * so drift or a bad deployment shows up as lines parting. The toggle lives on
 * the selected sensor's card (sensorInfo.vue). Off by default: where
 * they agree (the usual case) three lines just read as one thick one.
 */
const instruments = computed(() => sensorInstruments(
  mainStore.sensors.find(s => s.id === mainStore.selectedSensor?.id), varId.value))
const canCompareInstruments = computed(() => instruments.value.length > 1 && viewMode.value === 'series')
const compareInstruments = useViewState('explore')('compareInstruments', false)
const instrumentSeries = ref<{ id: string; label: string; time: string[]; value: (number | null)[] }[] | null>(null)

/** getSensorTimeseries wants `YYYY-MM-DDTHHmmss`, not a zoned ISO string. */
function toSensorApiDate(d: Date) {
  const iso = d.toISOString()
  return `${iso.slice(0, 10)}T${iso.slice(11, 19).replace(/:/g, '')}`
}

// Guards against an in-flight request's response landing after a newer one —
// a depth-profile fetch resolving mid-request can re-clamp `windowEnd` for
// coverage reasons, so two fetches can easily be outstanding at once.
let sensorFetchSeq = 0

async function fetchSensorOverlay() {
  // Bumped before the early returns too, so an older in-flight request can't land after a deselect.
  const reqId = ++sensorFetchSeq
  sensorLoading.value = false
  const sel = mainStore.selectedSensor
  const meta = sel?.id ? mainStore.sensors.find(s => s.id === sel.id) : null
  if (!sel?.id || !meta) { sensorSeries.value = null; instrumentSeries.value = null; return }

  const isProfiler = meta.depth === -1
  const d = isProfiler ? (depths.value[selectedDepthIdx.value] ?? null) : sel.depth
  if (d == null) { sensorSeries.value = null; instrumentSeries.value = null; return }

  // Snapshot the window/bin mode this request is answering for. Reading
  // `binStarts`/`binMode` fresh *after* the await — rather than these
  // captured values — would bin the response against whatever window is
  // current when the response lands, not the one it was actually fetched
  // for, silently mislabelling every point if the window moved meanwhile.
  // Runs to `chartWindowEnd`, not `windowEnd`: at the live edge the model's
  // ceiling lags real time by days, and the sensor keeps reporting past it.
  const mode = binMode.value
  const end = chartWindowEnd.value
  const starts = [...binStarts.value]
  for (let b = windowEnd.value; b < end; b = addBins(b, 1, mode)) starts.push(b)

  const binned = (resp: { data?: { time?: string[]; value?: (number | null)[] } } | null) => {
    const rawTime: string[] = resp?.data?.time ?? []
    const rawValue: (number | null)[] = resp?.data?.value ?? []
    return rawTime.length
      ? { time: starts.map(b => b.toISOString()), value: binSeries(rawTime, rawValue, mode, starts) }
      : { time: [], value: [] }
  }
  const fetchOne = (instrument: string | null) => getSensorTimeseries(
    sel.id, varId.value,
    toSensorApiDate(windowStart.value), toSensorApiDate(end),
    d, isProfiler ? source.value : null, instrument,
  )
  const compared = compareInstruments.value && canCompareInstruments.value ? instruments.value : []

  sensorLoading.value = true
  try {
    const [merged, ...each] = await Promise.all([
      fetchOne(null),
      // One instrument failing (or having nothing here) leaves just its line out.
      ...compared.map(inst => fetchOne(inst.id).catch(() => null)),
    ])
    if (reqId !== sensorFetchSeq) return
    sensorSeries.value = binned(merged)
    sensorRecord.value = merged?.data?.span ?? null
    instrumentSeries.value = compared.length
      ? compared.map((inst, i) => ({ ...inst, ...binned(each[i]) }))
      : null
  } catch {
    // overlay is supplementary; never blank the model line for it
    if (reqId === sensorFetchSeq) { sensorSeries.value = null; instrumentSeries.value = null }
  } finally {
    if (reqId === sensorFetchSeq) sensorLoading.value = false
  }
}

let fetchSeq = 0
async function fetchWindow() {
  const p = point.value, src = source.value, v = varId.value
  if (!p || !src || !v) return
  const reqId = ++fetchSeq
  loadError.value = null
  outOfDomain.value = null
  if (mainStore.unmodelled) {
    gridCell.value = null
    grid.value = depths.value.map(() => Array(binCount.value).fill(null))
    bottomRow.value = []
    sensorGrid.value = null
    updateLineChart()
    return
  }
  loading.value = true
  try {
    const resp = await fetchDepthProfile({
      source: src,
      var: v,
      lat: p.lat,
      lon: p.lng,
      fromDate: toApiIso(windowStart.value),
      toDate: toApiIso(windowEnd.value),
      binMode: binMode.value,
      ...(sensorId.value ? { sensorId: sensorId.value } : {}),
    })
    if (reqId !== fetchSeq) return
    applyResponse(resp)
  } catch (err: any) {
    if (reqId !== fetchSeq) return
    const domain = asOutsideDomainError(err)
    if (domain) {
      outOfDomain.value = domain
      mainStore.setModelDomainStatus({ inDomain: false, distanceKm: domain.distanceKm })
    } else {
      loadError.value = err?.response?.data?.detail || err?.message || 'Failed to load depth section.'
      mainStore.setModelDomainStatus(null)
    }
    gridCell.value = null
    grid.value = depths.value.map(() => Array(binCount.value).fill(null))
    sensorGrid.value = null
  } finally {
    if (reqId === fetchSeq) loading.value = false
    updateLineChart()
  }
}

// Only fetch while the tab is actually on screen — this sits in a v-show'd
// footer pane alongside three other tabs, and a map click would otherwise
// refetch here for a view nobody is looking at.
// mainStore.unitPreference is included so toggling the display unit
// re-fetches (a cheap cache hit against the same request params — see
// useDepthProfileFetch.ts) and re-converts, rather than leaving the section
// showing stale numbers under the old unit.
watch([windowEnd, depths, binMode, point, sensorId, varId, () => props.active, () => mainStore.unitPreference[varId.value]], () => {
  if (props.active) fetchWindow()
}, { immediate: true })


// ── COLOUR RAMP ───────────────────────────────────────────────────────────────
// The map's own colorbar (palette and min/max), so this section and the map
// below it never show one value in two colours. See useFieldColorRamp.ts.
const { colorFn: seqColorFn } = useFieldColorRamp()



// ── PANEL / HOVER ─────────────────────────────────────────────────────────────
const modelPanel = ref<InstanceType<typeof TimeDepthHeatmap> | null>(null)
const sectionH = ref(140)
const chartH = ref(200)

function xLabel(binIdx: number) {
  const d = binStarts.value[Math.round(binIdx)]
  if (!d) return ''
  return binMode.value === 'monthly'
    ? d.toLocaleDateString('en-US', { month: 'short', year: 'numeric', timeZone: 'UTC' })
    : d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' })
}

// Per-cell tooltip, rendered by TimeDepthHeatmap's own ECharts tooltip rather
// than a shared info-row bar (see that component's `tooltipFormatter` prop
// comment for why single-panel consumers can use the native tooltip while
// Comparison's stacked model/sensor view still shares one row).
function cellTooltip(binIdx: number, depthIdx: number, value: number | null): string {
  const depth = depths.value[depthIdx]
  const dt = binStarts.value[binIdx]
  const dtOpts: Intl.DateTimeFormatOptions = binMode.value === 'hourly'
    ? { month: 'short', day: 'numeric', hour: 'numeric', timeZone: 'UTC' }
    : binMode.value === 'monthly'
      ? { month: 'short', year: 'numeric', timeZone: 'UTC' }
      : { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' }
  const dtStr = dt ? dt.toLocaleString('en-US', dtOpts) : '—'
  const depthStr = depth != null ? fmtDepth(depth) : '—'
  const valueStr = value == null ? 'no data' : formatDisplayValue(varId.value, value, { unit: true })
  return `<div style="opacity:.7;margin-bottom:2px;">${dtStr} &middot; ${depthStr}</div><div>${varName.value}: <b>${valueStr}</b></div>`
}

// ── DEPTH SELECTION — two-way with the map's own depth control, so picking a
// level here re-renders the raster layer at that depth and vice versa. ────────
const selectedDepthIdx = ref(0)
const selectedRow = computed(() => atBottom.value ? bottomRow.value : (grid.value[selectedDepthIdx.value] ?? []))
const depthLabel = computed(() => {
  if (atBottom.value) return 'bottom'
  const d = depths.value[selectedDepthIdx.value]
  return d != null ? fmtDepth(d) : '—'
})
const depthHasData = computed(() => selectedRow.value.some(v => v != null))

// A near-bottom mooring belongs on the bottom layer: its nearest model level is
// either the cell's deepest one with data or, on a coarse z-level grid
// (LiveOcean: 100 m, then 500 m), under the seabed — the Barkley Upper Slope
// mooring at 397 m snapped to 500 m where the cell is 400 m deep. The bottom
// map also fills every cell, where a deep level is blank over shallower ones.
// Once per sensor, so a level picked afterwards sticks.
let bottomSnappedFor: string | null = null
function snapSensorToBottom() {
  const sel = mainStore.selectedSensor
  if (!sel?.id || sel.depth === -1 || bottomSnappedFor === sel.id || atBottom.value) return
  if (!depths.value.length || !bottomRow.value.some(v => v != null)) return
  const sensorIdx = nearestLevelIdx(sel.depth, depths.value)
  const deepestIdx = dataDepthCount(-1, grid.value) - 1
  if (deepestIdx >= 0 && sensorIdx < deepestIdx) return
  bottomSnappedFor = sel.id
  const level = depths.value[sensorIdx]!
  mainStore.snackMessages.push({
    color: 'warning',
    text: sensorIdx > deepestIdx
      ? `Map layer moved to the bottom — ${formatDepthLabel(level)} m is under the seabed at this sensor's model cell`
      : `Map layer moved to the bottom — ${formatDepthLabel(level)} m is the deepest model level at this sensor's cell`,
  })
  mainStore.updateSelectedVariable({ depth: formatDepthLabel(-1), depth_nc: -1 })
}
watch([depthHasData, bottomRow, () => mainStore.selectedSensor?.id], snapSensorToBottom)

// A profiler only overlays readings at the map's level, and most don't reach the
// surface (NPBY2 starts a few metres down), so picking one from the surface map
// drew the model line alone. Its casts on model levels (`sensorGrid`) say where
// it does have readings in this window: the level with the most, ties going shallower.
const profilerCounts = computed(() => sensorGrid.value?.map(r => r.filter(v => v != null).length) ?? [])
const profilerBestIdx = computed(() => profilerCounts.value.reduce((best, n, i, c) => n > (c[best] ?? 0) ? i : best, -1))
const profilerMissesDepth = computed(() => !!sensorId.value && !atBottom.value
  && profilerBestIdx.value >= 0 && !profilerCounts.value[selectedDepthIdx.value])
const profilerRangeLabel = computed(() => {
  const c = profilerCounts.value
  const lo = depths.value[c.findIndex(n => n > 0)], hi = depths.value[c.findLastIndex(n => n > 0)]
  return lo == null || hi == null ? '' : lo === hi ? `${formatDepthLabel(lo)} m` : `${formatDepthLabel(lo)}–${formatDepthLabel(hi)} m`
})
function goToProfilerDepth() {
  const d = depths.value[profilerBestIdx.value]
  if (d != null) mainStore.updateSelectedVariable({ depth: formatDepthLabel(d), depth_nc: d })
}
// Once per sensor, on its first section in Timeseries (the only view drawn at
// one level), so a level picked afterwards sticks.
let profilerSnappedFor: string | null = null
watch([sensorGrid, viewMode], ([g]) => {
  const id = sensorId.value
  // Waits for a window with casts: a historic profiler snaps once paged back to its data.
  if (!g || !id || viewMode.value !== 'series' || profilerSnappedFor === id || profilerBestIdx.value < 0) return
  profilerSnappedFor = id
  if (!profilerMissesDepth.value) return
  const name = sensorMeta.value?.name ?? 'This sensor'
  const to = formatDepthLabel(depths.value[profilerBestIdx.value]!)
  mainStore.snackMessages.push({
    color: 'warning',
    text: `Map layer moved to ${to} m — ${name} has no readings at ${depthLabel.value} in this window`,
  })
  goToProfilerDepth()
})

// A historic sensor (or one with a gap) has nothing in the window, which opens
// on the latest weeks; say so and name its span rather than move the window.
const sensorEmptyInWindow = computed(() => {
  if (!sensorMeta.value || sensorLoading.value || loading.value) return false
  if (sensorId.value && sensorGrid.value) return profilerBestIdx.value < 0
  return !!sensorSeries.value && !sensorSeries.value.value.some(v => v != null)
})

// The old wording ("No model data at 442 m here") blamed the depth for what is
// usually a location problem. In-domain that is the right diagnosis — the level
// sits below the seabed at this cell — so name the seabed rather than leaving
// the user to guess. The out-of-domain case never reaches here: it has its own
// alert above the chart.
const emptyLineMessage = computed(() => atBottom.value
  ? 'No model data at the bottom here'
  : `No model data at ${depthLabel.value} here — the seabed is shallower than this level`)

// This variable's own span when known; the sensor's all-variable span before that.
const recordSpan = computed(() => {
  const r = sensorRecord.value
  return r ? formatDataRange({ first_data_at: `${r.from}Z`, latest_data_at: `${r.to}Z` }) : sensorMeta.value?.span ?? ''
})

// Why the line chart is blank, and what would fill it. Only when nothing is
// drawn: the model line is empty and the sensor (if any) has nothing either.
const emptyReason = computed<{ text: string; jump?: boolean } | null>(() => {
  if (busy.value || sensorLoading.value) return null
  if (!mainStore.unmodelled && !outOfDomain.value && depthHasData.value) return null
  const sensor = sensorMeta.value
  const v = varName.value.toLowerCase()
  const rec = sensor && mainStore.sensors.find(s => s.id === mainStore.selectedSensor?.id)
  if (sensor && rec && !(varId.value in (rec.variables ?? {}))) {
    return { text: `${sensor.name} doesn't measure ${v}. Pick a variable it measures, or another sensor.` }
  }
  if (sensor && sensorEmptyInWindow.value) {
    if (!sensorRecord.value) return { text: `${sensor.name} has no ${v} readings at ${sensor.depthLabel}.` }
    const span = recordSpan.value
    const wider = binMode.value === 'hourly' ? ', or switch to 1D or 1M to see more at once'
      : binMode.value === 'daily' ? ', or switch to 1M to see more at once' : ''
    return { text: `${sensor.name} has no ${v} in this range. Its ${v} record runs ${span}: jump there${wider}.`, jump: true }
  }
  // Out of domain and unmodelled without a sensor have their own alert and note.
  if (sensor || outOfDomain.value || mainStore.unmodelled) return null
  return { text: emptyLineMessage.value }
})

function jumpToSensorRecord() {
  const to = sensorRecord.value?.to
  if (!to) return
  windowEnd.value = clampWindowEnd(addBins(floorToBin(new Date(`${to}Z`), binMode.value), 1, binMode.value))
  pinnedToLatest.value = !canPageForward.value
}

// ── CHART CONTEXT — what the chart below is actually plotting, as opposed to
// selectedInfo.vue's map-corner box (map layer only). Depth is omitted for
// the heatmap sections: they plot every depth against time, so a single
// selected depth would misleadingly suggest the chart is scoped to it.
//
// Depths are labelled per source rather than as one bare "Depth". The two
// genuinely differ — a mooring at 1257 m overlaid on the nearest model level
// at 442 m — and the unattributed number read as a claim about whichever line
// the user happened to be looking at. Each source appears only when it is
// actually on screen, and carries its own reason when it has nothing to draw.
const contextItems = computed<ContextItem[]>(() => {
  const items: ContextItem[] = [{ label: 'Field', value: varName.value }]

  // Model — the sections plot every depth, so only the series view names one.
  if (mainStore.unmodelled) {
    items.push({ label: 'Model', value: `no ${varName.value}`, tone: 'muted', title: `${sourceLabel()} doesn't model ${varName.value}: sensor data only.` })
  } else if (outOfDomain.value) {
    items.push({
      label: 'Model',
      value: `outside domain (${outOfDomain.value.distanceKm.toFixed(0)} km)`,
      tone: 'warn',
      title: outOfDomain.value.message,
    })
  } else if (!showSection.value) {
    if (atBottom.value) {
      items.push({ label: 'Model', value: depthHasData.value ? 'bottom' : 'bottom — no data', tone: depthHasData.value ? undefined : 'muted' })
    } else if (!depthHasData.value) {
      items.push({ label: 'Model', value: `${depthLabel.value} — no data`, tone: 'muted', title: `The model has no values at ${depthLabel.value} here.` })
    } else {
      items.push({ label: 'Model', value: depthLabel.value })
    }
  }

  // Sensor — named whenever its series is the one on screen, or overlaid on it.
  if (sensorMeta.value && viewMode.value !== 'model-depth') {
    const miss = viewMode.value === 'series' && profilerMissesDepth.value
    const to = miss ? formatDepthLabel(depths.value[profilerBestIdx.value]!) : ''
    items.push(sensorEmptyInWindow.value
      ? {
          label: 'Sensor',
          value: `no data in this range — has ${recordSpan.value}`,
          tone: 'warn',
          title: `${sensorMeta.value.name} has no ${varName.value.toLowerCase()} data in this range. Its record spans ${recordSpan.value}: page back or pick a date in that span to see it.`,
        }
      : miss
      ? {
          label: 'Sensor',
          value: `no readings at ${depthLabel.value} — go to ${to} m`,
          tone: 'warn',
          title: `${sensorMeta.value.name} has readings at ${profilerRangeLabel.value} in this window. Click to move the map layer to ${to} m, where it has the most.`,
          action: goToProfilerDepth,
        }
      : { label: 'Sensor', value: sensorMeta.value.depthLabel, title: sensorMeta.value.name })
  }

  items.push({ label: 'Range', value: rangeLabel.value })
  if (point.value) items.push({ label: 'Point', value: pointLabel.value })

  // Only worth saying when the answering cell is not effectively the point
  // clicked — otherwise every reading carries a distracting "0.1 km away".
  if (gridCell.value && gridCell.value.distanceKm > FAR_SNAP_KM) {
    items.push({
      label: 'Model cell',
      value: `${gridCell.value.distanceKm.toFixed(1)} km away`,
      tone: 'muted',
      title: `Nearest model grid cell: ${fmtCoord(gridCell.value.lat, gridCell.value.lon)}`,
    })
  }
  return items
})

// ── CSV EXPORT ──────────────────────────────────────────────────────────────
// This panel is the host: it owns the point, depth, window and bin mode, so it
// provides the context and renders the one download control in its toolbar.
// The section grid registers here; the timeseries sub-view's own files come
// from TimeseriesChart, which unmounts with the sub-view and so takes its
// registrations with it.
const csvContext = computed<CsvContext | null>(() => {
  if (!point.value || !varId.value) return null
  const sensor = mainStore.sensors.find(s => s.id === mainStore.selectedSensor?.id)
  return {
    source: showingSensor.value ? 'sensor' : 'model',
    sourceLabel: showingSensor.value ? `sensor — ${sensor?.name ?? ''}` : `${sourceLabel()} model`,
    sourceUrl: showingSensor.value ? sensorSourceUrl(sensor) : null,
    citation: showingSensor.value ? undefined : modelCitations(source.value),
    variable: varId.value,
    variableName: varName.value,
    unit: displayUnit(varId.value),
    // A section spans the whole water column, so no single depth describes it.
    depth: showSection.value || atBottom.value ? null : (depths.value[selectedDepthIdx.value] ?? null),
    locationLabel: `${Math.abs(point.value.lat).toFixed(3)}${point.value.lat >= 0 ? 'N' : 'S'} ${Math.abs(point.value.lng).toFixed(3)}${point.value.lng >= 0 ? 'E' : 'W'}`,
    latitude: point.value.lat,
    longitude: point.value.lng,
    timeRange: [csvTimestamp(windowStart.value), csvTimestamp(chartWindowEnd.value)],
  }
})

const csvExport = provideCsvExport(csvContext)
const csvDatasets = csvExport.datasets

/**
 * The section, long rather than wide: one row per (time, depth) cell. A grid of
 * depths across the top would need the depth levels in the header, and those
 * change with the model level set — long format survives that and joins against
 * anything. Empty cells are dropped rather than written as blanks: below the
 * seabed that's most of the grid.
 */
const csvSectionRows = computed(() => {
  const g = activeGrid.value
  const ds = depths.value
  const starts = binStarts.value
  const rows: Record<string, unknown>[] = []
  for (let bi = 0; bi < binCount.value; bi++) {
    const t = csvTimestamp(starts[bi])
    for (let li = 0; li < ds.length; li++) {
      const v = g[li]?.[bi]
      if (v == null) continue
      rows.push({ time: t, depth: ds[li], value: v })
    }
  }
  return rows
})

csvExport.register((): CsvDataset[] => {
  if (!showSection.value || !csvSectionRows.value.length) return []
  const u = displayUnit(varId.value) || null
  return [{
    label: showingSensor.value ? 'Sensor depth section' : 'Model depth section',
    slug: showingSensor.value ? 'sensor-depth-section' : 'model-depth-section',
    omitDatasetLine: true,
    columns: [
      { header: 'time', accessorKey: 'time' },
      { header: 'depth', unit: 'm', accessorKey: 'depth' },
      { header: 'value', unit: u, accessorKey: 'value' },
    ],
    rows: csvSectionRows.value,
    meta: csvMeta(csvContext.value, [
      ...csvBinMeta(binMode.value),
      ['note', showingSensor.value
        ? 'sensor casts binned onto the model time/depth grid; bins with no cast are omitted'
        : 'cells with no model data (below the seabed) are omitted'],
    ]),
  }]
})

// The chart stays at the map's depth even below the seabed here, where it
// shows `emptyLineMessage`; snapping to the seabed drew data at a depth the
// map (and a selected sensor) is not at.
watch(depths, (ds) => {
  selectedDepthIdx.value = nearestLevelIdx(mainStore.selected_variable.depth_nc ?? 14, ds)
}, { immediate: true })

watch(() => mainStore.selected_variable.depth_nc, (d) => {
  if (d == null || d < 0 || !depths.value.length) return
  selectedDepthIdx.value = nearestLevelIdx(d, depths.value)
})

watch([selectedDepthIdx, viewMode, atBottom], updateLineChart)

// Kept here rather than beside the section fetch: this names `selectedDepthIdx`,
// and a watcher's source array is evaluated during setup, so it has to come
// after that ref is declared.
watch(
  [chartWindowEnd, binMode, varId, () => mainStore.selectedSensor?.id, selectedDepthIdx, () => props.active, () => mainStore.unitPreference[varId.value], compareInstruments, canCompareInstruments],
  async () => {
    if (!props.active) return
    await fetchSensorOverlay()
    updateLineChart()
  },
  { immediate: true },
)

function onCellClick({ binIdx, depthIdx }: { binIdx: number, depthIdx: number }) {
  selectedDepthIdx.value = depthIdx
  const d = depths.value[depthIdx]
  const partial: Partial<typeof mainStore.selected_variable> = {}
  if (d != null) { partial.depth = formatDepthLabel(d); partial.depth_nc = d }
  const start = binStarts.value[binIdx]
  // Drives the universal selected instant (`selected_variable.dt`) — read by
  // the map's own clock, the vertical profile drawer, and (via `selectedCell`
  // above) this same highlight, in every bin mode. Without this, daily/
  // monthly clicks left dt frozen at its initial value and only refetched a
  // tile when the depth row also happened to change.
  if (start) {
    const dt = binInstant(start, binMode.value, varMeta.value?.dts)
    partial.dt = moment.utc(dt)
    // On the sensor's section the drawer shows this column, the cast beside the model.
    const g = sensorGrid.value
    mainStore.setProfilerColumn(showingSensor.value && g && sensorId.value ? {
      sensorId: sensorId.value, var: varId.value, source: source.value, dt, binMode: binMode.value,
      depths: depths.value, model: grid.value.map(r => r[binIdx] ?? null), sensor: g.map(r => r[binIdx] ?? null),
    } : null)
  }
  if (Object.keys(partial).length) mainStore.updateSelectedVariable(partial)
}

// ── SINGLE-DEPTH LINE CHART ───────────────────────────────────────────────────
// Shared with the heatmap above so the two plot areas line up exactly.
const AXIS_LEFT_PX = 44
const DATAZOOM_RIGHT_PX = 26
const lineChart = ref<InstanceType<typeof TimeseriesChart> | null>(null)

/**
 * Feed the shared timeseries chart from data we already hold.
 *
 * The model series is sliced straight out of `grid` — the section above was
 * fetched at every depth, so the selected level costs no extra request. The
 * climatology envelope does need one: `/extract_climateTimeseries` returns
 * one point per *calendar day* in the window at daily/hourly bin mode
 * (deduped by month/day before querying, so a 20-year window is no more
 * expensive than a 14-day one) — a single annual cycle, repeated across the
 * window's span. At monthly bin mode it instead requests month-of-year
 * aggregation (`binMode`), one point per calendar month, so the overlay's
 * resolution matches the monthly view's own coarse bins instead of showing
 * day-level texture stretched across the window's two decades.
 */
let lineSeq = 0
async function updateLineChart() {
  // The chart only exists in the series sub-view now — depth sections are
  // heatmap-only. `lineChart.value` is already null once viewMode moves away
  // (its `v-if` unmounts the component), but guard on viewMode directly too so
  // an in-flight call from just before the switch doesn't race the teardown.
  if (!lineChart.value || viewMode.value !== 'series') return
  // A model or sensor fetch still in flight calls back here when it lands; plotting now
  // would draw one source a beat before the others.
  if (loading.value || sensorLoading.value) return
  // Calls overlap (window change, then its fetch landing) and each awaits the
  // climate fetch; without this a slower, older call plots last — the previous
  // window's values on the new window's axis (seen when opening a share link).
  const seq = ++lineSeq
  const d = selectedDepthIdx.value
  // Hourly bins over a model with a longer step (LiveOcean, 4 h) hold a value
  // only on its steps; the bins between are dropped so the line joins its
  // outputs, while a missing output still breaks it.
  const step = binMode.value === 'hourly' ? stepHours() : 1
  const row = selectedRow.value
  const bins = binStarts.value.map((b, bi) => ({ b, v: row[bi] ?? null }))
    .filter(({ b, v }) => v != null || b.getUTCHours() % step === 0)
  const model = {
    time: bins.map(({ b }) => b.toISOString()),
    value: bins.map(({ v }) => v),
  }

  let clim: any = null
  // A source whose record is too short (LiveOcean) has no climatology.
  if (point.value && !atBottom.value && depths.value[d] != null && hasCapability('climatology') && !mainStore.unmodelled) {
    climLoading.value = true
    try {
      // Pad a day on each side: the API places each calendar day's point at
      // noon UTC (extract_climate_timeseries.py), but the chart's axis bounds
      // are these same window edges rendered in local (Pacific) time — up to
      // ~8h off from UTC midnight. Without padding, the first/last real point
      // can land inside the local window instead of past its edge, so the
      // band/mean line stops short of the axis instead of running to it.
      const resp = await fetchClimateTimeseries({
        source: source.value,
        variable: varId.value,
        lat: point.value.lat,
        lon: point.value.lng,
        depth: depths.value[d]!,
        fromDate: toApiIso(new Date(windowStart.value.getTime() - 86400e3)),
        toDate: toApiIso(new Date(chartWindowEnd.value.getTime() + 86400e3)),
        binMode: binMode.value,
      })
      clim = resp?.data ?? null
    } catch {
      clim = null  // envelope is supplementary; a failure must not blank the model line
    }
    if (seq === lineSeq) climLoading.value = false
  }
  // A fetch started while the climatology was loading will call back here with fresh data.
  if (loading.value || sensorLoading.value) return

  const sensor = sensorSeries.value?.time.length
    ? { ...sensorSeries.value, depth: depths.value[d] }
    : null
  // Re-check: the awaited climate fetch above can outlive a sub-view switch,
  // which unmounts this chart (`v-if`) out from under the in-flight call.
  if (seq !== lineSeq || !lineChart.value || viewMode.value !== 'series') return
  lineChart.value.plot(model, clim, sensor, instrumentSeries.value)
}

// ── LAYOUT — heatmap and line chart split the space left after the fixed
// chrome, measured as a span between real rendered rects (Vuetify utility
// margins can CSS-collapse and vanish from getBoundingClientRect().height,
// which under-counts chrome and overflows the box). ───────────────────────────
const rootRef = ref<HTMLDivElement | null>(null)
const depthHeaderRef = ref<HTMLDivElement | null>(null)

function computeLayout() {
  if (!rootRef.value || !depthHeaderRef.value) return
  const rootRect = rootRef.value.getBoundingClientRect()
  const headerRect = depthHeaderRef.value.getBoundingClientRect()
  // Everything from the root's top down through the info row, minus the part
  // this function itself sets (the heatmap panels), is fixed chrome. Measuring
  // the span between two real rendered rects avoids counting Vuetify utility
  // margins that CSS-collapse and vanish from getBoundingClientRect().height.
  const consumed = headerRect.bottom - rootRect.top
  // The section is only part of `consumed` when it is actually rendered.
  const fixedChrome = consumed - (showSection.value ? sectionH.value : 0)
  const available = rootRect.height - fixedChrome
  // Only one of section/chart is ever rendered now — whichever it is gets the
  // pane's full height instead of splitting it with the other.
  if (showSection.value) {
    sectionH.value = Math.max(60, available)
  } else {
    chartH.value = Math.max(80, available)
  }
}

function resizeAll() {
  modelPanel.value?.resize()
  lineChart.value?.resize()
}


let resizeObs: ResizeObserver | null = null

onMounted(async () => {
  await nextTick()
  computeLayout()
  await nextTick()
  updateLineChart()
  resizeAll()
  if (typeof ResizeObserver !== 'undefined') {
    resizeObs = new ResizeObserver(() => { computeLayout(); resizeAll() })
    if (rootRef.value) resizeObs.observe(rootRef.value)
  }
})

// TimeseriesChart only exists inside the `v-else` branch that renders once a map
// point is picked, so its first appearance — not onMounted — is when there is
// finally something to draw into.
watch(lineChart, (c) => {
  if (!c) return
  updateLineChart()
  nextTick().then(() => { computeLayout(); resizeAll() })
})

// The footer keeps this pane mounted but hidden (v-show), so ECharts measures a
// zero-size canvas while it is off screen — re-measure when it comes back.
watch(() => props.active, async (isActive) => {
  if (!isActive) return
  await nextTick()
  computeLayout()
  resizeAll()
})

// Two ticks, not one: `computeLayout` only *assigns* `chartH`/`sectionH`, and
// the `:style` binding that turns those into real pixels is applied on the
// following tick — so resizing ECharts in the same turn measures the old box
// and paints a chart shorter than its container. onMounted already sequences
// it this way; this watcher did not, which showed up the moment the
// out-of-domain banner became dismissible (the ResizeObserver watches the
// panel root, whose own size never changes, so nothing corrected it after).
watch([loadError, showOutOfDomainAlert, point, showSection], async () => {
  await nextTick()
  computeLayout()
  await nextTick()
  resizeAll()
})

onBeforeUnmount(() => {
  resizeObs?.disconnect()
})
</script>

<style scoped>
.model-depth-profile {
  min-height: 0;
}

/* TimeControls is a v-row, whose negative Vuetify gutters collapse this
   wrapper to zero height unless neutralised directly. */
.explore-body {
  display: flex;
  align-items: stretch;
  gap: 10px;
  min-height: 0;
}

.chart-region {
  position: relative;
  flex: 1 1 auto;
  min-width: 0;
}

.loading-overlay {
  position: absolute;
  inset: 0;
  z-index: 20;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(10, 14, 18, 0.4);
  border-radius: 6px;
  pointer-events: none;
}

.hm-slot {
  margin-bottom: 3px;
}

.info-row {
  display: flex;
  align-items: center;
  gap: 16px;
  margin-top: 6px;
  padding: 4px 10px;
  min-height: 30px;
  background: rgba(255, 255, 255, 0.03);
  border-radius: 4px;
  font-size: 11.5px;
}

.info-row--compact {
  margin-top: 0;
  padding: 0;
  min-height: 0;
  background: transparent;
}

.legend {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}

.legend-label {
  font-size: 9.5px;
  color: rgba(255, 255, 255, 0.4);
}

.swatch-hatch {
  width: 18px;
  height: 11px;
  border-radius: 2px;
  background-color: #1a232c;
  background-image: repeating-linear-gradient(45deg, rgba(255, 255, 255, 0.22) 0, rgba(255, 255, 255, 0.22) 1px, transparent 1px, transparent 6px);
  border: 1px solid rgba(255, 255, 255, 0.09);
}

.line-slot {
  position: relative;
  margin-top: 3px;
}

.line-empty {
  position: absolute;
  inset-inline: 0;
  /* Starts just below TimeseriesChart's centred "No data available", as its reason. */
  top: calc(50% + 18px);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding-inline: 24px;
  font-size: 12px;
  line-height: 1.5;
  color: rgba(255, 255, 255, 0.45);
  text-align: center;
  pointer-events: none;
}

.line-empty > span {
  max-width: 520px;
}

.line-empty__action {
  pointer-events: auto;
}
</style>
