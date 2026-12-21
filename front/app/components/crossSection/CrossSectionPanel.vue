<template>
  <div class="cross-section-panel flex flex-col h-full p-3">
    <!-- No line drawn yet — the whole view is keyed off the map's drawn polyline. -->
    <div v-if="!line" class="flex flex-col items-center justify-center grow text-center px-6">
      <UIcon name="i-mdi-vector-polyline" class="size-[56px] text-gray-500" />
      <div class="text-gray-500 mt-2">
        Draw a line on the map to see a depth section along it — click to add
        points, double-click (or press Enter) to finish.
      </div>
      <CoordinateEntry :points="null" multi label="Enter coordinates" title="Enter the line's points as coordinates" class="mt-3" @apply="setLine" />
    </div>

    <template v-else>
      <div class="flex items-center mb-2" style="gap:8px;">
        <SegmentedControl
v-model="binMode" :items="binModeItems" size="xs" :disabled="loading"
          aria-label="Time bin resolution" />
        <AutoColorButton :values="() => panel?.visibleValues() ?? []" />
<ColorSettingsButton />
        <UIcon v-if="loading" name="i-mdi-loading" class="animate-spin size-[14px] text-primary" />
        <div class="grow" />
        <TimeControls />
        <div class="grow" />
        <UButton variant="outline" color="neutral" size="xs" leading-icon="i-mdi-vector-line" @click="mainStore.requestCrossSectionRedraw()">
          New line
        </UButton>
        <DownloadButton :datasets="csvDatasets" size="xs" class="shrink-0" />
      </div>

      <UAlert v-if="loadError" color="error" variant="subtle" class="mb-2" :description="loadError" />

      <ChartContextBar :items="contextItems">
        <template #datetime="{ item }">
          <DatetimePicker>
            <UTooltip text="Jump to a date">
              <button type="button" class="ctx-edit"><UIcon name="i-mdi-calendar" class="ctx-edit-icon" />{{ item.value }}</button>
            </UTooltip>
          </DatetimePicker>
        </template>
        <template #line="{ item }">
          <CoordinateEntry :points="line" multi @apply="setLine">
            <UTooltip text="Edit the line's points as coordinates">
              <button type="button" class="ctx-edit"><UIcon name="i-mdi-vector-polyline-edit" class="ctx-edit-icon" />{{ item.value }}</button>
            </UTooltip>
          </CoordinateEntry>
        </template>
      </ChartContextBar>

      <div class="chart-region grow">
        <div class="hm-slot">
          <TimeDepthHeatmap
ref="panel" label="Model" :depths="depths" :values="grid" :bin-count="distances.length"
            :color-fn="seqColorFn" :gridline-bins="gridlineBins" :tooltip-formatter="cellTooltip" show-x-axis
            :x-label="xLabel" :mark-cell="selectedCell" :pins="mainStore.crossSectionPins"
            @cell-click="onCellClick" @bin-add="onBinAdd" />
          <!-- Segment-boundary markers. TimeDepthHeatmap's own gridlineBins is a
               single uniform interval, not arbitrary positions, so the original
               drawn vertices (irregularly spaced in sample-index space) are drawn
               as a plain CSS overlay instead of touching that shared component.
               Numbered 1..N to match the numbered markers index.vue draws at the
               same vertices on the map (see updateCrossSectionVertexLabels) — the
               numbers, not the dashes, are what ties a chart segment back to a
               specific point on the drawn line. -->
          <div
v-for="v in vertexMarks" :key="v.num" class="vertex-mark" :class="{ 'vertex-mark--edge': v.isEdge }"
            :style="{ left: `calc(${AXIS_LEFT_PX}px + ${v.frac} * (100% - ${AXIS_LEFT_PX + DATAZOOM_RIGHT_PX}px))` }">
            <span class="vertex-num" :class="`vertex-num--${v.align}`">{{ v.num }}</span>
          </div>
        </div>

        <!-- Per-cell values now show in the heatmap's own ECharts tooltip (see
             `cellTooltip`) — this row is left for the two things that aren't
             hover-dependent: the vertex-marker hint and the empty-cell legend. -->
        <div class="info-row">
          <span class="hint-text">Numbered markers match the drawn line's vertices on the map</span>
          <div class="grow" />
          <div class="legend">
            <span class="swatch-hatch" />
            <span class="legend-label">no model data (below seabed)</span>
          </div>
        </div>

        <div v-if="loading" class="loading-overlay">
          <UIcon name="i-mdi-loading" class="animate-spin size-[40px] text-primary" />
        </div>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import moment from 'moment'
import { useMainStore, formatDepthLabel } from '../../stores/main'
import { useModelSource } from '~~/composables/useModelSource'
import { fetchCrossSection, type CrossSectionResponse } from '~~/composables/useCrossSectionFetch'
import { useVariableRegistry } from '~~/composables/useVariableRegistry'
import { useFieldColorRamp } from '~~/composables/useFieldColorRamp'
import { BIN_CONFIG, nearestLevelIdx, type BinMode } from '~~/composables/useTimeDepthWindow'
import { utc2pst } from '~~/composables/useUTC2PST'
import TimeDepthHeatmap from '../depth/TimeDepthHeatmap.vue'
import AutoColorButton from '../ui/AutoColorButton.vue'
import ColorSettingsButton from '../ui/ColorSettingsButton.vue'
import DownloadButton from '../ui/DownloadButton.vue'
import { modelCitations } from '@/config/citations'
import CoordinateEntry from '../ui/CoordinateEntry.vue'
import DatetimePicker from '../ui/DatetimePicker.vue'
import type { LatLng } from '~/utils/coords'
import { fmtDepth } from '~/utils/format'
import { coord, csvBinMeta, csvMeta, csvTimestamp, provideCsvExport, type CsvContext, type CsvDataset, type CsvMetaEntry } from '~~/composables/useCsvExport'
import TimeControls from '../TimeControls.vue'
import ChartContextBar from '../ChartContextBar.vue'
import SegmentedControl from '../ui/SegmentedControl.vue'
const binModeItems = computed(() => AVAILABLE_MODES.map(m => ({ value: m, label: BIN_CONFIG[m].short, title: BIN_CONFIG[m].label })))

/**
 * Cross-Section: the spatial counterpart to Explore's Model depth section —
 * a depth-vs-distance heatmap along an arbitrary line drawn on the map,
 * at one time snapshot (the map's own clock, via TimeControls), rather than
 * one grid cell over a time window.
 *
 * Gets its own footer tab (not a mode inside ExplorePanel) because drawing a
 * multi-vertex line is a different interaction than clicking a point, and
 * ExplorePanel's whole shell is built around a single clicked point.
 */

const props = defineProps<{ active?: boolean }>()

const mainStore = useMainStore()
const { sourceLabel } = useModelSource()
const { displayUnit, formatDisplayValue } = useVariableRegistry()

const line = computed(() => mainStore.crossSectionLine)

/** Typed vertices; useMapDrawTools puts the store's line onto the map. */
function setLine(pts: LatLng[]) {
  mainStore.setCrossSectionLine(pts)
  const lats = pts.map(p => p.lat), lngs = pts.map(p => p.lng)
  mainStore.setMapCenter({ lat: (Math.min(...lats) + Math.max(...lats)) / 2, lng: (Math.min(...lngs) + Math.max(...lngs)) / 2 })
}
const source = computed(() => mainStore.selected_variable.source)
const varId = computed(() => mainStore.selected_variable.var)
const varMeta = computed(() => mainStore.variables.find(v => v.source === source.value && v.var === varId.value) ?? null)
const varName = computed(() => varMeta.value?.name || varId.value || 'Variable')

const AVAILABLE_MODES: BinMode[] = ['hourly', 'daily', 'monthly']
// Shared with Explore's own toggle — one "current resolution" for the whole
// app, matching the map's clock the same way TimeControls does.
const binMode = computed<BinMode>({
  get: () => mainStore.exploreBinMode,
  set: (m) => mainStore.setExploreBinMode(m),
})

// dt's shape tells the API which bin mode to read (see extract_cross_section's
// bin_mode branches): a full timestamp for hourly, YYYY-MM-DD for daily,
// YYYY-MM for monthly — same convention index.vue's own PNG layer fetch uses.
const dtStr = computed(() => {
  const dt = mainStore.selected_variable.dt
  if (!dt) return null
  const fmt = binMode.value === 'daily' ? 'YYYY-MM-DD' : binMode.value === 'monthly' ? 'YYYY-MM' : 'YYYY-MM-DDTHH:mm:ss'
  return dt.format(fmt)
})

// ── DATA ──────────────────────────────────────────────────────────────────────
const depths = ref<number[]>([])
const grid = ref<(number | null)[][]>([])
const distances = ref<number[]>([])
const vertexDistances = ref<number[]>([])
const points = ref<[number, number][]>([])
const loading = ref(false)
const loadError = ref<string | null>(null)

function applyResponse(resp: CrossSectionResponse) {
  depths.value = resp.depths
  grid.value = resp.model
  distances.value = resp.distances_km
  vertexDistances.value = resp.vertex_distances_km
  points.value = resp.points
}

let fetchSeq = 0
async function fetchSection() {
  const l = line.value, src = source.value, v = varId.value, dt = dtStr.value
  if (!l || l.length < 2 || !src || !v || !dt) return
  const reqId = ++fetchSeq
  loading.value = true
  loadError.value = null
  try {
    const resp = await fetchCrossSection({ source: src, var: v, vertices: l, dt, binMode: binMode.value })
    if (reqId !== fetchSeq) return
    applyResponse(resp)
  } catch (err: any) {
    if (reqId !== fetchSeq) return
    loadError.value = err?.response?.data?.detail || err?.message || 'Failed to load cross-section.'
    depths.value = []
    grid.value = []
    distances.value = []
    vertexDistances.value = []
  } finally {
    if (reqId === fetchSeq) loading.value = false
  }
}

// Only fetch while the tab is actually on screen — this sits in a v-show'd
// footer pane, and a drawn line/clock change would otherwise refetch here for
// a view nobody is looking at (mirrors ExplorePanel's own `props.active` gate).
// mainStore.unitPreference is included so toggling the display unit re-fetches
// (a cheap cache hit — see useCrossSectionFetch.ts) rather than leaving the
// section showing stale numbers under the old unit.
watch([line, source, varId, dtStr, binMode, () => props.active, () => mainStore.unitPreference[varId.value]], () => {
  if (props.active) fetchSection()
}, { immediate: true })

const totalDistanceLabel = computed(() => {
  const total = distances.value.length ? distances.value[distances.value.length - 1] : null
  return total != null ? `${total.toFixed(1)} km` : ''
})

// Mirrors selectedInfo.vue's own dt formatting: a real instant in hourly mode,
// a calendar-day/month bin start otherwise (see that component's comment).
const formattedDt = computed(() => {
  const dt = mainStore.selected_variable.dt
  if (!dt) return '—'
  if (binMode.value === 'monthly') return moment.utc(dt).format('MMM YYYY')
  if (binMode.value === 'daily') return moment.utc(dt).format('ddd MMM DD, YYYY')
  return utc2pst(moment(dt))
})

// ── CHART CONTEXT — what the section below is plotting: one field at one time
// snapshot, along the whole drawn line — no single coordinate or depth applies
// here the way they do for Explore's point-based views.
const contextItems = computed(() => {
  const items: { label: string; value: string }[] = [
    { label: 'Field', value: varName.value },
    { label: 'Datetime', value: formattedDt.value },
  ]
  if (line.value?.length) items.push({ label: 'Line', value: `${line.value.length} pts · ${totalDistanceLabel.value}` })
  return items
})

// ── CSV EXPORT ──────────────────────────────────────────────────────────────
// Long format, and carrying each sample's real coordinate: distance along the
// line is only meaningful next to the line that produced it, so lat/lon is what
// makes the file stand on its own once it leaves the app.
const csvContext = computed<CsvContext | null>(() => {
  if (!varId.value || !line.value?.length) return null
  return {
    source: 'model',
    sourceLabel: `${sourceLabel()} model`,
    citation: modelCitations(mainStore.selected_variable.source),
    variable: varId.value,
    variableName: varName.value,
    unit: displayUnit(varId.value),
    // A section spans the water column, and the line spans many coordinates —
    // neither reduces to the single depth/point the other views carry.
    depth: null,
    locationLabel: `drawn line — ${line.value.length} vertices, ${totalDistanceLabel.value}`,
    timeRange: dtStr.value ? [csvDt.value!, csvDt.value!] : null,
  }
})
// An hourly instant goes out with its offset, like every other file; a day or month stays a bare date.
const csvDt = computed(() => binMode.value === 'hourly' ? csvTimestamp(mainStore.selected_variable.dt?.toDate()) : dtStr.value)

const csvExport = provideCsvExport(csvContext)
const csvDatasets = csvExport.datasets

/**
 * The drawn line's own vertices, one latitude and one longitude line each —
 * a single `# vertices: lat,lng → lat,lng` line packed the whole geometry into
 * one cell that had to be re-split before it could be used as coordinates.
 */
const vertexMeta = computed<CsvMetaEntry[]>(() =>
  (line.value ?? []).flatMap((v, i) => [
    [`vertex_${i + 1}_latitude`, coord(v.lat)],
    [`vertex_${i + 1}_longitude`, coord(v.lng)],
  ] as CsvMetaEntry[]))

const csvRows = computed(() => {
  const rows: Record<string, unknown>[] = []
  for (let si = 0; si < distances.value.length; si++) {
    const pt = points.value[si]
    for (let li = 0; li < depths.value.length; li++) {
      const v = grid.value[li]?.[si]
      if (v == null) continue
      rows.push({
        distance_km: distances.value[si],
        latitude: pt?.[0] ?? null,
        longitude: pt?.[1] ?? null,
        depth: depths.value[li],
        value: v,
      })
    }
  }
  return rows
})

csvExport.register((): CsvDataset[] => {
  if (!csvRows.value.length) return []
  const u = displayUnit(varId.value) || null
  return [{
    label: 'Cross-section',
    slug: 'cross-section',
    omitDatasetLine: true,
    columns: [
      { header: 'distance_km', accessorKey: 'distance_km' },
      { header: 'latitude', accessorKey: 'latitude' },
      { header: 'longitude', accessorKey: 'longitude' },
      { header: 'depth', unit: 'm', accessorKey: 'depth' },
      { header: 'value', unit: u, accessorKey: 'value' },
    ],
    rows: csvRows.value,
    meta: csvMeta(csvContext.value, [
      // One instant, given by time_range: only the bin line applies.
      csvBinMeta(binMode.value)[0]!,
      ...vertexMeta.value,
      ['note', 'sample points are evenly spaced by arc length and snapped to the nearest model grid cell; cells below the seabed are omitted'],
    ]),
  }]
})

// A uniform fallback density (roughly one gridline every ~8 samples) — the
// real segment boundaries are the dashed `.vertex-mark` overlay below.
const gridlineBins = computed(() => Math.max(1, Math.round(distances.value.length / 8)))

function xLabel(binIdx: number) {
  const d = distances.value[Math.round(binIdx)]
  return d != null ? `${d.toFixed(1)} km` : ''
}

// ── SEGMENT-BOUNDARY OVERLAY ─────────────────────────────────────────────────
// Approximates TimeDepthHeatmap's internal `grid.left/right` plot-area inset
// (see its own AXIS_LEFT_PX/DATAZOOM_RIGHT_PX) since that geometry isn't
// exposed outside the component — good enough for a visual segment marker,
// not pixel-exact.
const AXIS_LEFT_PX = 44
const DATAZOOM_RIGHT_PX = 26
// 1-based, matching the numbered map markers (updateCrossSectionVertexLabels
// in index.vue). Endpoints (first/last) get a number badge but no dashed
// line — a line right on the plot's own edge would be redundant — and their
// badge aligns outward (start/end) instead of centering, so it doesn't hang
// off the chart into the axis label gutter.
const vertexMarks = computed(() => {
  const total = distances.value.length ? distances.value[distances.value.length - 1] : 0
  if (!total || !vertexDistances.value.length) return []
  const lastIdx = vertexDistances.value.length - 1
  return vertexDistances.value.map((d, i) => ({
    num: i + 1,
    frac: Math.max(0, Math.min(1, d / total)),
    isEdge: i === 0 || i === lastIdx,
    align: i === 0 ? 'start' : i === lastIdx ? 'end' : 'center',
  }))
})

// ── COLOUR RAMP — reads off the map's own colorbar, same as ExplorePanel's
// Model depth section (see its comment for why: one field, one scale). ───────
const { colorFn: seqColorFn } = useFieldColorRamp()

// ── TOOLTIP ───────────────────────────────────────────────────────────────────
const panel = ref<InstanceType<typeof TimeDepthHeatmap> | null>(null)

function cellTooltip(binIdx: number, depthIdx: number, value: number | null): string {
  const depth = depths.value[depthIdx]
  const dist = distances.value[binIdx]
  const distStr = dist != null ? `${dist.toFixed(1)} km` : '—'
  const depthStr = depth != null ? fmtDepth(depth) : '—'
  const valueStr = value == null ? 'no data' : formatDisplayValue(varId.value, value, { unit: true })
  return `<div style="opacity:.7;margin-bottom:2px;">${distStr} &middot; ${depthStr}</div><div>${varName.value}: <b>${valueStr}</b></div>`
}

watch(() => props.active, (isActive) => {
  if (isActive) panel.value?.resize()
})

// ── CELL CLICK — this pane has no clicked map point of its own (the whole
// line is one query), but a clicked cell still names a real coordinate/depth
// along it. Feed both into the same universal selection ExplorePanel's own
// onCellClick drives, so the vertical-profile drawer and the map's depth
// layer react here too, same as they do for a clicked point elsewhere. ─────

function onCellClick({ binIdx, depthIdx }: { binIdx: number, depthIdx: number }) {
  const d = depths.value[depthIdx]
  const partial: Partial<typeof mainStore.selected_variable> = {}
  if (d != null) { partial.depth = formatDepthLabel(d); partial.depth_nc = d }
  if (Object.keys(partial).length) mainStore.updateSelectedVariable(partial)
  const p = points.value[binIdx]
  if (p) mainStore.setLastClickedMapPoint({ lat: p[0], lng: p[1] })
  mainStore.clearCrossSectionPins()
}

/** The + above a column: its model profile joins the drawer beside the clicked point's, without moving the map. */
function onBinAdd(binIdx: number) {
  const p = points.value[binIdx]
  const km = distances.value[binIdx]
  if (p && km != null) mainStore.toggleCrossSectionPin({ binIdx, lat: p[0], lng: p[1], km })
}

// Mirrors ExplorePanel's own `selectedCell`: derived from the universal
// selection rather than tracked locally, so it stays in sync no matter what
// moved it (a click here, or the point/depth changing elsewhere). Unlike
// Explore's time axis, distance-along-line has no natural match test, so a
// point selected far from this line (e.g. from Explore) is only highlighted
// if it lands within ~1.5x the resampled points' own spacing — otherwise
// it'd always snap to whichever end of the line happens to be nearest.
const selectedCell = computed<{ binIdx: number, depthIdx: number } | null>(() => {
  const p = mainStore.lastClickedMapPoint
  const d = mainStore.selected_variable.depth_nc
  if (!p || d == null || points.value.length < 2 || !depths.value.length) return null

  let binIdx = 0, bestDistSq = Infinity
  points.value.forEach(([plat, plng]: [number, number], i: number) => {
    const distSq = (plat - p.lat) ** 2 + (plng - p.lng) ** 2
    if (distSq < bestDistSq) { bestDistSq = distSq; binIdx = i }
  })

  const totalKm = distances.value[distances.value.length - 1] ?? 0
  const stepKm = totalKm / (points.value.length - 1)
  const thresholdDeg = (stepKm * 1.5) / 111
  if (Math.sqrt(bestDistSq) > thresholdDeg) return null

  return { binIdx, depthIdx: nearestLevelIdx(d, depths.value) }
})
</script>

<style scoped>
.cross-section-panel {
  min-height: 0;
}

.chart-region {
  position: relative;
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.hm-slot {
  position: relative;
  flex-grow: 1;
  min-height: 0;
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

.vertex-mark {
  position: absolute;
  top: 0;
  bottom: 0;
  width: 0;
  border-left: 1px dashed rgba(255, 255, 255, 0.35);
  pointer-events: none;
}

.vertex-mark--edge {
  border-left: none;
}

.vertex-num {
  position: absolute;
  top: 2px;
  left: 0;
  background: rgba(18, 24, 31, 0.85);
  color: #eef3f7;
  font-size: 9px;
  font-weight: 700;
  line-height: 1;
  padding: 2px 4px;
  border-radius: 3px;
  border: 1px solid rgba(255, 255, 255, 0.25);
  white-space: nowrap;
}

.vertex-num--center {
  transform: translateX(-50%);
}

.vertex-num--start {
  transform: translateX(0);
}

.vertex-num--end {
  transform: translateX(-100%);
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

.hint-text {
  color: rgba(255, 255, 255, 0.3);
  font-size: 11px;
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
</style>
