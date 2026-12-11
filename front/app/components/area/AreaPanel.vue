<template>
  <div class="area-panel flex flex-col h-full p-3">
    <!-- No circle yet: the whole view is keyed off the drawn box. -->
    <div v-if="!areas.length" class="flex flex-col items-center justify-center grow text-center px-6">
      <UIcon name="i-mdi-circle-outline" class="size-[56px] text-gray-500" />
      <div class="text-gray-500 mt-2">
        Press and drag on the map to draw a circle, or pick a named inlet or sound: every visible sensor, glider,
        Argo float and ship cast inside it, within the depth range and observation period, comes together here.
        A click places a 5 km circle. Add up to {{ MAX_OBS_AREAS }} areas to compare them.
      </div>
      <AreaPresetMenu :index="0" size="sm" class="mt-3" />
    </div>

    <template v-else>
      <div class="flex items-center flex-wrap mb-2" style="gap:8px;">
        <USelect v-model="variable" :items="variableItems" size="xs" class="w-44" aria-label="Variable" />
        <UTooltip text="One depth range for every area">
          <label class="area-field">
          <span>Depth</span>
          <UInputNumber invert-wheel-change
:model-value="areas[0]!.depthMin" :min="0" :max="12000" :step="5" size="xs" class="w-22"
            aria-label="Depth from (m)" @update:model-value="(v) => mainStore.setObsAreaDepth(v ?? 0, areas[0]!.depthMax)" />
          <span class="text-muted">–</span>
          <UInputNumber invert-wheel-change
:model-value="areas[0]!.depthMax" :min="0" :max="12000" :step="5" size="xs" class="w-22"
            aria-label="Depth to (m)" @update:model-value="(v) => mainStore.setObsAreaDepth(areas[0]!.depthMin, v ?? areas[0]!.depthMax)" />
          <span class="text-muted">m</span>
        </label>
        </UTooltip>
        <SegmentedControl v-model="view" :items="viewItems" size="xs" aria-label="Area view" />
        <SegmentedControl v-model="bin" :items="binItems" size="xs" aria-label="Time bin" />
        <UTooltip v-if="hasModel" :text="`${sourceLabel()}'s daily mean over the area and depth range, with its climatology`">
          <UButton
size="xs" variant="outline" color="neutral" :class="showModel ? 'oe-on' : ''" :aria-pressed="showModel"
          @click="showModel = !showModel">Model</UButton>
        </UTooltip>
        <UTooltip :text="`Tilt the map to see ${areas.length > 1 ? `area ${AREA_LETTERS[mainStore.obsAreaFocus]}'s` : 'the'} box and its observations in 3D (or flatten it)`">
          <UButton
size="xs" variant="outline" color="neutral" :class="tilted ? 'oe-on' : ''" :aria-pressed="tilted"
          @click="mainStore.toggleObsAreaTilt()">3D</UButton>
        </UTooltip>
        <UTooltip v-if="tilted" text="Show the seafloor around the area">
          <UButton
size="xs" variant="outline" color="neutral" :class="mainStore.showSeafloor ? 'oe-on' : ''"
          :aria-pressed="mainStore.showSeafloor"
          @click="mainStore.setShowSeafloor(!mainStore.showSeafloor)">Seafloor</UButton>
        </UTooltip>
        <AutoColorButton v-if="view === 'depth' && loaded.length" :values="visibleValues" :fit="onMapVariable ? undefined : fitLocal" />
        <UTooltip v-if="zoomed" text="Zoom the charts back out to the whole time span">
          <UButton
size="xs" variant="outline" color="neutral" leading-icon="i-mdi-arrow-expand-horizontal"
          @click="zoomOut">Whole span</UButton>
        </UTooltip>
        <UIcon v-if="loading" name="i-mdi-loading" class="animate-spin size-[14px] text-primary" />
        <div class="grow" />
        <UTooltip :text="areas.length >= MAX_OBS_AREAS ? `Up to ${MAX_OBS_AREAS} areas` : 'Press and drag on the map for another circle to compare'">
          <span class="inline-flex"><UButton
variant="outline" color="neutral" size="xs" leading-icon="i-mdi-plus-circle-outline" :disabled="areas.length >= MAX_OBS_AREAS"
          @click="mainStore.requestObsAreaRedraw()">
          Add area
        </UButton></span>
        </UTooltip>
        <UTooltip :text="areas.length >= MAX_OBS_AREAS ? `Up to ${MAX_OBS_AREAS} areas` : 'Add a named inlet or sound to compare'">
          <span class="inline-flex"><AreaPresetMenu :index="areas.length" :disabled="areas.length >= MAX_OBS_AREAS" /></span>
        </UTooltip>
        <DownloadButton :datasets="csvDatasets" size="xs" class="shrink-0" />
      </div>

      <UAlert v-if="loadErrors.some(Boolean)" color="error" variant="subtle" class="mb-2 shrink-0" :description="loadErrors.filter(Boolean).join(' ')" />

      <ChartContextBar :items="contextItems">
        <template #area>
          <AreaChip :area="areas[0]!" :index="0" />
        </template>
      </ChartContextBar>

      <!-- One chart per area, stacked on shared axes: same time span, value
           scale (or depth and colour scale) and zoom, so they compare by eye. -->
      <div ref="stackEl" class="area-stack">
        <div v-for="(a, i) in areas" :key="i" class="area-row">
          <div class="area-chart-wrap">
            <div :ref="setChartEl(i)" class="area-chart" />
            <!-- Several areas: each chart names its own, in the plot's top margin (the legend sits right). -->
            <div v-if="areas.length > 1" class="area-label" :class="{ 'area-label--focus': mainStore.obsAreaFocus === i }">
              <span class="area-letter">{{ AREA_LETTERS[i] }}</span>
              <AreaChip :area="a" :index="i" />
              <span class="area-label__sources">{{ sourcesText(i) }}</span>
            </div>
            <div v-if="!loading && shown[i] && !shown[i]!.points.time.length && !(modelOn && modelDays[i]?.length)" class="area-empty">
              {{ emptyMessage(i) }}
            </div>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
/**
 * The Area tab: every observation of one variable inside a 4D box — a circle
 * drawn on the map, a depth range, and the observation period — from the
 * sources the map is showing (POST /obsArea; api/modules/obs_area.py). Up to
 * MAX_OBS_AREAS circles (A, B, C) share the variable, depth range and period,
 * each in its own chart, stacked on shared axes so they compare by eye.
 *
 * "Points" plots what the API returns: one point per platform per time bin
 * (a sensor or glider's bin mean) and one per ship cast (its values in the
 * depth range averaged). "Mean" averages across platforms per bin, each
 * platform once (all casts of a kind in a bin count as one), so an hourly
 * mooring doesn't outweigh a monthly cast; the band spans the 10th–90th
 * percentiles of every raw value in the bin, all platforms pooled (the API's
 * `band`, per bin width, since percentiles can't be re-binned here). The
 * context bar's Bin hint explains this to users.
 *
 * "Depth" plots each platform's values per depth (the API's `byDepth`) against
 * time and depth, coloured by value, so nothing is averaged over the depth
 * range; casts, too many to show one by one, are averaged per kind and bin.
 *
 * "Model" overlays the selected model's daily mean over the whole circle and
 * depth range (POST /modelArea; api/modules/model_area.py), over its whole
 * record within the observation period, so it plots with no observations at
 * all, plus its day-of-year climatology band where the source has one. The
 * model sampled at each observation (the API's `points.model`) stays in the
 * Points tooltip and the CSV, for the like-for-like comparison.
 */
import { ref, shallowRef, computed, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import axios from 'axios'
import moment from 'moment-timezone'
import * as echarts from '@/utils/echarts'
import { useRuntimeConfig } from '#app'
import { useMainStore, MAX_OBS_AREAS, type ObsArea, type ObsAreaMarker } from '~/stores/main'
import { APP_TIMEZONE } from '@/config/app'
import { chart as palette } from '@/config/palette'
import { describeObsFilter, isoDay, matchesTime, squeezedAxis } from '@/utils/obsFilter'
import { haversineM } from '@/utils/sensorMerge'
import { AREA_LETTERS } from '~~/composables/useObsAreaLayer'
import { areaPreset } from '@/config/areaPresets'
import { useObsVariable } from '~~/composables/useObsVariable'
import { resolveColormap } from '~~/composables/useColormapResolver'
import { registerEchartsDarkTheme } from '~~/composables/useEchartsTheme'
import { csvMeta, csvModelColumn, csvTimestamp, provideCsvExport, type CsvContext, type CsvDataset } from '~~/composables/useCsvExport'
import { modelCitations } from '@/config/citations'
import ChartContextBar, { type ContextItem } from '../ChartContextBar.vue'
import DownloadButton from '../ui/DownloadButton.vue'
import SegmentedControl from '../ui/SegmentedControl.vue'
import AutoColorButton from '../ui/AutoColorButton.vue'
import AreaChip from './AreaChip.vue'
import AreaPresetMenu from './AreaPresetMenu.vue'
import { percentileOf } from '~~/composables/useAnalysisStatistics'
import { useModelSource } from '~~/composables/useModelSource'
import { readViewState, writeViewState } from '~~/composables/useViewState'

type PlatformType = 'sensor' | 'glider' | 'argo' | 'ctd' | 'bottle'
type Bin = 'hour' | 'day' | 'week' | 'month' | 'year'
interface Platform {
  id: string, type: PlatformType, name: string, lat?: number, lon?: number, depth?: number | null, distanceKm?: number
  samples?: [number, number, number][]   // a glider's or float's (lon, lat, depth) fixes in the box
}
interface AreaResponse {
  variable: string
  bin: Bin
  platforms: Platform[]
  points: { platform: number[], time: string[], value: number[], min: number[], max: number[], n: number[], depth: number[], model: (number | null)[] | null }
  // Per bin width from `bin` up: the 10th–90th percentiles of every raw value in each bin, and how many.
  band?: Partial<Record<Bin, { time: string[], p10: number[], p90: number[], n: number[] }>>
  castsTruncated: boolean
  castsTotal: number
}
interface ModelAreaResponse {
  cells: number, sampled: number, stride: number, levels: number[]
  time: string[], value: number[]
  // Per calendar day (MM-DD): mean, min and max of the area's daily means across `years`.
  climatology: { years: [number, number], days: Record<string, [number, number, number]> } | null
}

const props = defineProps<{ active: boolean }>()

const mainStore = useMainStore()
const { sourceLabel } = useModelSource()
const config = useRuntimeConfig()
const { nameOf, unitOf, show, fmt } = useObsVariable()

const areas = computed(() => mainStore.obsAreas)
// A newly added area's chart lands at the bottom of the stack, maybe below the fold: bring it into view.
const stackEl = ref<HTMLDivElement | null>(null)
watch(() => areas.value.length, (n, prev) => {
  if (n > prev) nextTick(() => stackEl.value?.scrollTo({ top: stackEl.value.scrollHeight, behavior: 'smooth' }))
})
const letterOf = (i: number) => (areas.value.length > 1 ? AREA_LETTERS[i]! : '')

// ── Controls ────────────────────────────────────────────────────────────────
const FALLBACK_VARIABLES = ['temperature', 'salinity', 'dissolved_oxygen']
const variableItems = computed(() => {
  const ids = Object.keys(mainStore.castVariables)
  return (ids.length ? ids : FALLBACK_VARIABLES).map(v => ({ value: v, label: nameOf(v) }))
})
const variable = computed({
  get: () => mainStore.obsAreaVariable,
  set: (v: string) => mainStore.setObsAreaVariable(v),
})

const view = ref<'points' | 'mean' | 'depth'>('points')
const viewItems = [
  { value: 'points' as const, label: 'Points', title: 'Every platform\'s values, as recorded (binned per platform)' },
  { value: 'mean' as const, label: 'Mean', title: 'Mean across platforms per time bin, each platform counted once; the band spans 10–90% of every value' },
  { value: 'depth' as const, label: 'Depth', title: 'Every platform\'s values against time and depth, coloured by value' },
]
const bin = ref<'auto' | Bin>('auto')
const showModel = ref(true)
const binItems = [
  { value: 'auto', label: 'Auto', title: 'Bin size picked from the span shown (at most 300 bins)' },
  { value: 'hour', label: '1H', title: 'Hourly bins' },
  { value: 'day', label: '1D', title: 'Daily bins' },
  { value: 'week', label: '1W', title: 'Weekly bins' },
  { value: 'month', label: '1M', title: 'Monthly bins' },
  { value: 'year', label: '1Y', title: 'Yearly bins' },
]

const tilted = computed(() => (mainStore.mapView?.pitch ?? 0) > 10)

// ── Fetch ───────────────────────────────────────────────────────────────────
/** A named area's outline, which narrows its enclosing circle in the API. */
function polygonOf(a: ObsArea) {
  const p = areaPreset(a.preset)
  return p ? { polygon: p.ring } : {}
}
/** How CSV metadata names an area: by name, or by the circle's radius. */
function withinLabel(a: ObsArea) {
  const p = areaPreset(a.preset)
  return p ? `in ${p.name}` : `within ${a.radiusKm} km`
}
function shapeMeta(a: ObsArea): [string, string | number] {
  const p = areaPreset(a.preset)
  return p ? ['named_area', p.name] : ['radius_km', a.radiusKm]
}

/** Visible sources, with sensors already cut to the circle (the API checks again). */
function sourcesFor(a: ObsArea | undefined) {
  const vis = mainStore.visibleObsSources
  if (!a) return vis
  const reach = a.radiusKm * 1000
  const byId = new Map(mainStore.rawSensors.map(s => [s.id, s]))
  const sensorIds = vis.sensorIds.filter((id) => {
    const s = byId.get(id)
    return !s || haversineM(a.lat, a.lng, s.latitude, s.longitude) <= reach
  })
  return { ...vis, sensorIds }
}

const requestBodies = computed(() => {
  const p = mainStore.obsResolved
  const period = {
    from: p.from != null ? isoDay(p.from) : undefined,
    to: p.to != null ? isoDay(p.to) : undefined,
    months: p.months ?? undefined,
    doy: p.doy?.center,
    half: p.doy?.half,
  }
  return areas.value.map(a => ({
    variable: variable.value,
    lat: a.lat, lon: a.lng, radiusKm: a.radiusKm, depthMin: a.depthMin, depthMax: a.depthMax, ...polygonOf(a),
    period,
    diel: p.diel,
    ...sourcesFor(a),
    bin: bin.value,
    byDepth: view.value === 'depth',
    source: mainStore.selected_variable.source,
  }))
})
const requestKeys = computed(() => requestBodies.value.map(b => JSON.stringify(b)))

/** The model over each circle: only when the selected source models the variable. */
const modelBodies = computed(() => {
  const source = mainStore.selected_variable.source
  if (!mainStore.variables.some(v => v.var === variable.value && v.source === source)) return areas.value.map(() => null)
  return areas.value.map(a => ({ variable: variable.value, lat: a.lat, lon: a.lng, radiusKm: a.radiusKm, depthMin: a.depthMin, depthMax: a.depthMax, ...polygonOf(a), source }))
})
const modelKeys = computed(() => modelBodies.value.map(b => (b ? `model:${JSON.stringify(b)}` : null)))

// Responses by request, so removing area A shows B's without refetching it.
const cache = new Map<string, AreaResponse>()
const modelCache = new Map<string, ModelAreaResponse>()
const errors = new Map<string, string>()
const inflight = new Set<string>()
const loading = ref(false)
/** Each area's latest response; an area keeps its previous one while its new request loads. */
const shown = shallowRef<(AreaResponse | null)[]>([])
const modelShown = shallowRef<(ModelAreaResponse | null)[]>([])
const loadErrors = shallowRef<(string | null)[]>([])

function refresh() {
  const keys = requestKeys.value
  const mkeys = modelKeys.value
  shown.value = keys.map((k, i) => cache.get(k) ?? shown.value[i] ?? null)
  modelShown.value = mkeys.map((k, i) => (k ? modelCache.get(k) ?? modelShown.value[i] ?? null : null))
  loadErrors.value = keys.map((k, i) => [errors.get(k), mkeys[i] && errors.get(mkeys[i]!)].filter(Boolean).join(' ') || null)
  loading.value = [...keys, ...mkeys].some(k => k && inflight.has(k))
  for (const k of cache.keys()) if (!keys.includes(k)) cache.delete(k)
  for (const k of modelCache.keys()) if (!mkeys.includes(k)) modelCache.delete(k)
}

function loadAll() {
  requestKeys.value.forEach((key, i) => {
    if (cache.has(key) || inflight.has(key)) return
    inflight.add(key)
    errors.delete(key)
    axios.post(`${config.public.apiBaseUrl}/obsArea`, requestBodies.value[i])
      .then((r) => { cache.set(key, r.data) })
      .catch((e) => {
        errors.set(key, (axios.isAxiosError(e) && e.response?.data?.detail) || 'Could not load the observations in an area.')
      })
      .finally(() => { inflight.delete(key); refresh() })
  })
  modelKeys.value.forEach((key, i) => {
    if (!key || modelCache.has(key) || inflight.has(key)) return
    inflight.add(key)
    errors.delete(key)
    axios.post(`${config.public.apiBaseUrl}/modelArea`, modelBodies.value[i])
      .then((r) => { modelCache.set(key, r.data) })
      .catch((e) => {
        errors.set(key, (axios.isAxiosError(e) && e.response?.data?.detail) || 'Could not load the model over an area.')
      })
      .finally(() => { inflight.delete(key); refresh() })
  })
  refresh()
}

// Debounced for typing a radius or dragging the period's year brush; a
// hidden pane waits until it's shown.
let timer: ReturnType<typeof setTimeout> | null = null
watch([requestKeys, modelKeys, () => props.active], () => {
  refresh()
  if (!props.active) return
  if (timer) clearTimeout(timer)
  timer = setTimeout(loadAll, 300)
}, { immediate: true })

// ── Derived series ──────────────────────────────────────────────────────────
const TYPE_LABEL: Record<PlatformType, string> = {
  sensor: 'Moorings & sensors', glider: 'Gliders', argo: 'Argo floats', ctd: 'CTD casts', bottle: 'Bottle casts',
}
// Sensor blue, as on the map; the shape tells types apart, as the map's markers (utils/mapMarkers.ts) do.
const TYPE_SYMBOL: Record<PlatformType, string> = { sensor: 'rect', glider: 'triangle', argo: 'roundRect', ctd: 'circle', bottle: 'circle' }
const TYPES: PlatformType[] = ['sensor', 'glider', 'argo', 'ctd', 'bottle']

// Where the focused area's observations sit, for the 3D box under its circle
// (index.vue): a sensor or cast at its position and mean depth in the range, a
// glider at a sample of its fixes.
watch([shown, () => mainStore.obsAreaFocus], () => {
  const d = shown.value[mainStore.obsAreaFocus]
  const markers: ObsAreaMarker[] = []
  if (d) {
    const depthSum = new Map<number, [number, number]>()
    d.points.platform.forEach((pi, i) => {
      const a = depthSum.get(pi) ?? [0, 0]
      a[0] += d.points.depth[i]!; a[1]++
      depthSum.set(pi, a)
    })
    d.platforms.forEach((p, pi) => {
      const color = palette.sensor
      if (p.samples) {
        for (const [lon, lat, depth] of p.samples) markers.push({ lon, lat, depth, color })
        return
      }
      const s = depthSum.get(pi)
      if (p.lat == null || p.lon == null || !s) return
      markers.push({ lon: p.lon, lat: p.lat, depth: p.depth ?? s[0] / s[1], color })
    })
  }
  mainStore.setObsAreaMarkers(markers)
})
onBeforeUnmount(() => { mainStore.setObsAreaMarkers([]); mainStore.obsAreaHover = null })

/** Ring point `k`'s platform on the map: a glider or float has no per-point fix, so all of its fixes in the box. */
function hoverPoint(i: number, k: number | undefined) {
  const d = shown.value[i]
  if (view.value === 'mean' || !d || k == null) return
  const pl = d.platforms[d.points.platform[k]!]!
  const coords: [number, number][] = pl.samples ? pl.samples.map(([lon, lat]) => [lon, lat])
    : pl.lat != null && pl.lon != null ? [[pl.lon, pl.lat]] : []
  mainStore.obsAreaHover = coords.length ? { coords, color: palette.sensor } : null
}

function countsOf(d: AreaResponse | null | undefined) {
  const c: Record<PlatformType, number> = { sensor: 0, glider: 0, argo: 0, ctd: 0, bottle: 0 }
  for (const p of d?.platforms ?? []) c[p.type]++
  return c
}
const castCount = (i: number) => { const c = countsOf(shown.value[i]); return c.ctd + c.bottle }

const BIN_MS: Record<Bin, number> = { hour: 3_600_000, day: 86_400_000, week: 7 * 86_400_000, month: 0, year: 0 }
/** Start of `ms`'s bin, as the API's ClickHouse bins (UTC; weeks start on Monday). */
function binStart(ms: number, unit: Bin): number {
  const d = new Date(ms)
  if (unit === 'month') return Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1)
  if (unit === 'year') return Date.UTC(d.getUTCFullYear(), 0, 1)
  if (unit === 'week') {
    const day = Math.floor(ms / BIN_MS.day) * BIN_MS.day
    return day - ((d.getUTCDay() + 6) % 7) * BIN_MS.day
  }
  return Math.floor(ms / BIN_MS[unit]) * BIN_MS[unit]
}

const BINS: Bin[] = ['hour', 'day', 'week', 'month', 'year']

/** The responses that have points, for the shared axes. */
const loaded = computed(() => shown.value.filter((d): d is AreaResponse => !!d?.points.time.length))
/** First and last observation, or model day when the model is on, across every area (ms). */
const timeSpan = computed<[number, number] | null>(() => {
  const ts: number[] = []
  for (const d of loaded.value) ts.push(Date.parse(d.points.time[0]!), Date.parse(d.points.time[d.points.time.length - 1]!))
  if (modelOn.value) for (const rows of modelDays.value) if (rows.length) ts.push(rows[0]!.t, rows[rows.length - 1]!.t)
  return ts.length ? [Math.min(...ts), Math.max(...ts)] : null
})

/** On a month, season or day-of-year filter, the time axis drops what's left out (whole years around the data). */
const squeeze = computed(() => {
  const span = timeSpan.value
  if (!span) return null
  const y0 = new Date(span[0]).getUTCFullYear(), y1 = new Date(span[1]).getUTCFullYear()
  return squeezedAxis(mainStore.obsResolved, Date.UTC(y0, 0, 1), Date.UTC(y1 + 1, 0, 1))
})
const xOf = (t: number) => squeeze.value?.to(t) ?? t
const APPROX_MS: Record<Bin, number> = { hour: 3_600_000, day: 86_400_000, week: 604_800_000, month: 2_629_800_000, year: 31_557_600_000 }
// Auto keeps the Mean line readable: bins widen until the span holds this many.
const MAX_MEAN_BINS = 300

/** The coarsest bin the API chose across areas, so every area's points share it. */
const apiBin = computed<Bin>(() => BINS[Math.max(0, ...loaded.value.map(d => BINS.indexOf(d.bin)))]!)
/** The Mean view's bin: the chosen one, or on Auto the API's widened to fit MAX_MEAN_BINS. */
const meanUnit = computed<Bin>(() => {
  const span = timeSpan.value
  if (bin.value !== 'auto' || !span || span[1] === span[0]) return apiBin.value
  const len = squeeze.value?.length ?? span[1] - span[0]
  return BINS.slice(BINS.indexOf(apiBin.value)).find(u => len / APPROX_MS[u] <= MAX_MEAN_BINS) ?? 'year'
})

interface MeanBin { t: number, mean: number, platforms: number, lo: number | null, hi: number | null, n: number | null }
/**
 * Mean of `values` across platforms per bin: each sensor or glider once, all casts of a kind once; nulls skipped.
 * `lo`/`hi` are the API's 10th–90th percentiles of every raw value in the bin, when it sent them.
 */
function meanBinsOf(d: AreaResponse, values: (number | null)[], unit: Bin, withBand = false): MeanBin[] {
  const b = withBand ? d.band?.[unit] : undefined
  const band = new Map(b?.time.map((iso, k) => [Date.parse(iso), k]))
  const bins = new Map<number, Map<string, { sum: number, n: number }>>()
  d.points.time.forEach((iso, i) => {
    const value = values[i]
    if (value == null) return
    const p = d.platforms[d.points.platform[i]!]!
    const t = binStart(Date.parse(iso), unit)
    const group = p.type === 'ctd' || p.type === 'bottle' ? p.type : p.id
    let groups = bins.get(t)
    if (!groups) bins.set(t, (groups = new Map()))
    const g = groups.get(group) ?? { sum: 0, n: 0 }
    g.sum += value
    g.n += 1
    groups.set(group, g)
  })
  return [...bins.entries()].sort((a, b) => a[0] - b[0]).map(([t, groups]) => {
    const means = [...groups.values()].map(g => g.sum / g.n)
    const k = band.get(t)
    return {
      t, platforms: means.length,
      mean: means.reduce((a, b) => a + b, 0) / means.length,
      lo: k == null ? null : b!.p10[k]!, hi: k == null ? null : b!.p90[k]!, n: k == null ? null : b!.n[k]!,
    }
  })
}
const meanBins = computed(() => shown.value.map(d => (d ? meanBinsOf(d, d.points.value, meanUnit.value, true) : [])))

// ── Model ───────────────────────────────────────────────────────────────────
// At the observations: the Points tooltip and the CSV.
const modelMatched = computed(() => shown.value.reduce((n, d) => n + (d?.points.model?.filter(m => m != null).length ?? 0), 0))
const modelBins = computed(() => shown.value.map(d => (d?.points.model && modelMatched.value ? meanBinsOf(d, d.points.model, meanUnit.value) : [])))

// Over each circle: its days inside the observation period (day/night can't apply to daily means).
interface ModelDay { t: number, v: number, clim: [number, number, number] | null }
const modelDays = computed(() => modelShown.value.map((m): ModelDay[] => {
  if (!m) return []
  const r = mainStore.obsResolved
  const out: ModelDay[] = []
  m.time.forEach((iso, k) => {
    const t = Date.parse(iso)
    if (matchesTime(r, t)) out.push({ t, v: m.value[k]!, clim: m.climatology?.days[iso.slice(5, 10)] ?? null })
  })
  return out
}))
const hasModel = computed(() => modelMatched.value > 0 || modelDays.value.some(rows => rows.length))
const modelOn = computed(() => hasModel.value && showModel.value)

interface ModelBin { t: number, mean: number, clim: [number, number, number] | null }
/** Days averaged per bin; the climatology's mean, min and max likewise. */
function modelBinsOf(rows: ModelDay[], unit: Bin): ModelBin[] {
  const bins = new Map<number, { sum: number, n: number, c: [number, number, number], cn: number }>()
  for (const r of rows) {
    const t = binStart(r.t, unit)
    let b = bins.get(t)
    if (!b) bins.set(t, (b = { sum: 0, n: 0, c: [0, 0, 0], cn: 0 }))
    b.sum += r.v; b.n++
    if (r.clim) { r.clim.forEach((x, j) => { b!.c[j]! += x }); b.cn++ }
  }
  return [...bins.entries()].sort((a, b) => a[0] - b[0]).map(([t, b]) => ({
    t, mean: b.sum / b.n, clim: b.cn ? b.c.map(x => x / b.cn) as [number, number, number] : null,
  }))
}
/** The model's bin: the view's, but never finer than its daily means. */
const modelUnit = computed<Bin>(() => BINS[Math.max(1, BINS.indexOf(view.value === 'mean' ? meanUnit.value : apiBin.value))]!)
const areaModel = computed(() => modelDays.value.map(rows => (modelOn.value ? modelBinsOf(rows, modelUnit.value) : [])))

// ── Labels ──────────────────────────────────────────────────────────────────
const BIN_LABEL: Record<Bin, string> = { hour: 'hourly', day: 'daily', week: 'weekly', month: 'monthly', year: 'yearly' }
const coordLabel = (lat: number, lon: number) =>
  `${Math.abs(lat).toFixed(3)}${lat >= 0 ? 'N' : 'S'} ${Math.abs(lon).toFixed(3)}${lon >= 0 ? 'E' : 'W'}`
const periodLabel = computed(() => describeObsFilter(mainStore.obsFilter))
function sourcesLabel(i: number): string {
  const d = shown.value[i]
  if (!d) return ''
  const c = countsOf(d)
  const parts: string[] = []
  if (c.sensor) parts.push(`${c.sensor} sensor${c.sensor === 1 ? '' : 's'}`)
  if (c.glider) parts.push(`${c.glider} glider${c.glider === 1 ? '' : 's'}`)
  if (c.argo) parts.push(`${c.argo} Argo float${c.argo === 1 ? '' : 's'}`)
  // castsTotal counts every cast, also in the Depth view's few averaged platforms.
  const casts = d.castsTruncated ? c.ctd + c.bottle : d.castsTotal
  if (casts) parts.push(`${casts.toLocaleString('en-CA')} cast${casts === 1 ? '' : 's'}`)
  return parts.join(' · ') || 'no sources'
}
function sourcesText(i: number): string {
  const d = shown.value[i]
  return sourcesLabel(i) + (d?.castsTruncated ? ` (casts: latest ${castCount(i).toLocaleString('en-CA')} of ${d.castsTotal.toLocaleString('en-CA')})` : '')
}
const hiddenLayers = computed(() => {
  const off: string[] = []
  if (!mainStore.showSensorLayer) off.push('sensors')
  if (!mainStore.showGliderLayer) off.push('gliders')
  if (!mainStore.showArgoLayer) off.push('Argo floats')
  if (!mainStore.showCastLayer) off.push('casts')
  return off
})

/** How the current view bins, for the context bar's Bin hint. */
function binHow(u: Bin): string {
  const how = {
    points: `Each sensor, glider and Argo float: its measurements averaged per ${u}. Each cast: one point, its values in the depth range averaged.`,
    mean: `Per ${u}: each platform's measurements are averaged on their own, then those averages are averaged, so every platform counts once`
      + ' (all casts of a kind count as one) and an hourly mooring doesn\'t outweigh a monthly cast.'
      + ` The band spans the 10th to 90th percentile of every measurement in the ${u}, all platforms pooled.`,
    depth: `Each platform's measurements averaged per ${u} and per depth bin (finer near the surface).`,
  }[view.value]
  if (bin.value !== 'auto') return how
  return how + (view.value === 'mean'
    ? ' Auto: the observations\' bin, widened until the span holds at most 300 bins.'
    : ' Auto: hourly for up to 3 weeks of data, else daily, widened (week, month, year) past 20,000 points.')
}

const contextItems = computed<ContextItem[]>(() => {
  const one = areas.value.length === 1
  const items: ContextItem[] = [
    ...(one ? [
      { label: 'Area', value: '' },
      { label: 'Sources', value: sourcesText(0), title: 'Only what the map shows: layer toggles, sensor filters and the observation period apply' },
    ] : []),
    { label: 'Period', value: periodLabel.value, title: 'The observation period, set in the sensor panel' },
  ]
  if (hiddenLayers.value.length) items.push({ label: 'Hidden', value: hiddenLayers.value.join(', '), tone: 'muted', title: 'Layers switched off on the map are left out' })
  if (loaded.value.length) {
    const u = view.value === 'mean' ? meanUnit.value : apiBin.value
    items.push({ label: 'Bin', value: BIN_LABEL[u], title: binHow(u) })
  }
  const m = modelShown.value.find(x => x?.time.length)
  if (m) {
    const total = shown.value.reduce((n, d) => n + (d?.points.time.length ?? 0), 0)
    const ly = m.levels.length
    items.push({ label: 'Model', value: `${sourceLabel()} mean over the area`,
      title: `Daily mean over ${one ? '' : 'each area\'s grid cells; area A: '}${m.cells.toLocaleString('en-CA')} grid cells`
        + (m.stride > 1 ? ` (every ${m.stride}th row and column: ${m.sampled.toLocaleString('en-CA')} cells)` : '')
        + ` and ${ly} depth level${ly === 1 ? '' : 's'}, weighted by layer thickness.`
        + (m.climatology ? ` Climatology: ${m.climatology.years[0]}–${m.climatology.years[1]}, the area's daily means by calendar day.` : '')
        + (total ? ` Point tooltips give the model at each observation (${modelMatched.value.toLocaleString('en-CA')} of ${total.toLocaleString('en-CA')} matched).` : '') })
  } else if (modelShown.value.some(Boolean)) {
    items.push({ label: 'Model', value: 'no cells', tone: 'muted', title: `${sourceLabel()} has no water cells in the area${areas.value.length > 1 ? 's' : ''} and depth range` })
  }
  return items
})

function emptyMessage(i: number): string {
  const s = sourcesFor(areas.value[i])
  return s.sensorIds.length || s.gliderIds.length || s.casts
    ? `No ${nameOf(variable.value).toLowerCase()} observations in this area, depth range and period.`
    : 'Every observation layer is hidden or filtered out on the map.'
}

// ── Charts ──────────────────────────────────────────────────────────────────
// One ECharts instance per area; zooming one zooms all (syncZoom).
const chartEls: (HTMLElement | null)[] = []
const charts: (echarts.ECharts | null)[] = []
let resizeObserver: ResizeObserver | null = null

function setChartEl(i: number) {
  return (el: unknown) => {
    const node = el instanceof HTMLElement ? el : null
    if (chartEls[i] === node) return
    if (chartEls[i]) resizeObserver?.unobserve(chartEls[i]!)
    chartEls[i] = node
    if (node) resizeObserver?.observe(node)
  }
}

const timeFmt = (ms: number, unit: Bin) => {
  const m = moment.utc(ms).tz(APP_TIMEZONE)
  if (unit === 'hour') return m.format('YYYY-MM-DD HH:mm z')
  if (unit === 'month') return m.format('MMM YYYY')
  if (unit === 'year') return m.format('YYYY')
  return m.format('YYYY-MM-DD')
}

function platformLabel(p: Platform): string {
  if (p.type === 'ctd' || p.type === 'bottle') {
    const kind = p.type === 'ctd' ? 'CTD' : 'Bottle'
    return p.lat == null ? `${kind} casts, averaged` : `${kind} cast · ${p.name}`
  }
  if (p.type === 'argo') return `Argo float ${p.name.replace('argo-', '')}`
  return p.name
}

// The model line and its climatology band share a name, so one legend entry toggles both.
const MODEL_NAME = 'Model'

function pointsSeries(d: AreaResponse, v: string, i: number): echarts.SeriesOption[] {
  const out = modelSeries(v, i)
  const byType = new Map<PlatformType, number[][]>()
  d.points.time.forEach((iso, i) => {
    const pi = d.points.platform[i]!
    const type = d.platforms[pi]!.type
    const rows = byType.get(type) ?? []
    rows.push([xOf(Date.parse(iso)), show(v, d.points.value[i]!) ?? NaN, i])
    byType.set(type, rows)
  })
  return [...out, ...TYPES.filter(t => byType.has(t)).map(t => ({
    name: TYPE_LABEL[t], type: 'scatter' as const, data: byType.get(t)!,
    symbol: TYPE_SYMBOL[t], symbolSize: t === 'ctd' || t === 'bottle' ? 5 : 4.5, z: 2,
    large: byType.get(t)!.length > 5000, largeThreshold: 5000,
    // A bottle cast is a ring, as on the map (ECharts' emptyCircle fills white).
    itemStyle: t === 'bottle' ? { color: 'transparent', borderColor: palette.sensor, borderWidth: 1.2, opacity: 0.8 } : { color: palette.sensor, opacity: 0.8 },
    encode: { x: 0, y: 1 },
  }))]
}

/** A bin series' points, a null between bins more than 1.5 bins apart so the line breaks there. */
function gapped<T extends { t: number }>(rows: T[], value: (r: T, i: number) => (number | null)[], unit: Bin = meanUnit.value): (number | null)[][] {
  const gap = 1.5 * APPROX_MS[unit]
  const out: (number | null)[][] = []
  rows.forEach((r, i) => {
    const prev = rows[i - 1]
    if (prev && r.t - prev.t > gap) out.push([xOf((prev.t + r.t) / 2), null, null])
    const row = value(r, i)
    row[0] = xOf(row[0]!)
    out.push(row)
  })
  return out
}

/** The model over the circle (row index fourth, so hovering it rings no platform) and its climatology band and mean. */
function modelSeries(v: string, i: number): echarts.SeriesOption[] {
  const rows = areaModel.value[i] ?? []
  if (!rows.length) return []
  const u = modelUnit.value
  const clim = rows.filter(r => r.clim)
  const climSeries: echarts.SeriesOption[] = clim.length
    ? [
        { name: MODEL_NAME, type: 'line', data: gapped(clim, r => [r.t, show(v, r.clim![1])], u), stack: 'clim', symbol: 'none', lineStyle: { opacity: 0 }, silent: true, tooltip: { show: false } },
        { name: MODEL_NAME, type: 'line', data: gapped(clim, r => [r.t, (show(v, r.clim![2]) ?? 0) - (show(v, r.clim![1]) ?? 0)], u), stack: 'clim', symbol: 'none',
          lineStyle: { opacity: 0 }, areaStyle: { color: palette.clim, opacity: 0.18 }, silent: true, tooltip: { show: false } },
        { name: MODEL_NAME, type: 'line', data: gapped(clim, r => [r.t, show(v, r.clim![0])], u), symbol: 'none',
          lineStyle: { width: 1, type: [4, 3], color: palette.clim }, silent: true, tooltip: { show: false } },
      ]
    : []
  return [
    ...climSeries,
    { name: MODEL_NAME, type: 'line', data: gapped(rows, (r, k) => [r.t, show(v, r.mean), null, k], u),
      // Item tooltips need symbols: past 400 they're invisible, there only to hover.
      showSymbol: true, showAllSymbol: true, symbolSize: rows.length < 400 ? 4 : 6, lineStyle: { width: 1.5, color: palette.model },
      itemStyle: { color: palette.model, opacity: rows.length < 400 ? 1 : 0 }, connectNulls: false, z: 1 },
  ]
}

const BAND_NAME = '10–90% of values'
function meanSeries(v: string, i: number): echarts.SeriesOption[] {
  const rows = meanBins.value[i] ?? []
  if (!rows.length) return modelSeries(v, i)
  // A run of empty bins breaks the line rather than bridging it.
  const lo = gapped(rows, r => [r.t, r.lo == null ? null : show(v, r.lo)])
  const span = gapped(rows, r => [r.t, r.lo == null || r.hi == null ? null : (show(v, r.hi) ?? 0) - (show(v, r.lo) ?? 0)])
  const mean = gapped(rows, (r, k) => [r.t, show(v, r.mean), k])
  // A bin with no neighbour has no band to stretch: its range draws as a bar.
  const near = 1.5 * APPROX_MS[meanUnit.value]
  const lone = rows.filter((r, k) => r.lo != null && r.hi != null
    && !(k > 0 && r.t - rows[k - 1]!.t <= near) && !(k < rows.length - 1 && rows[k + 1]!.t - r.t <= near))
  return [
    ...modelSeries(v, i),
    { name: '_lo', type: 'line', data: lo, stack: 'band', symbol: 'none', lineStyle: { opacity: 0 }, silent: true, tooltip: { show: false } },
    { name: BAND_NAME, type: 'line', data: span, stack: 'band', symbol: 'none', lineStyle: { opacity: 0 },
      areaStyle: { color: palette.sensor, opacity: 0.18 }, silent: true, tooltip: { show: false } },
    { name: BAND_NAME, type: 'custom', silent: true, tooltip: { show: false }, encode: { x: 0, y: [1, 2] },
      data: lone.map(r => [xOf(r.t), show(v, r.lo!), show(v, r.hi!)]),
      renderItem: (_p, api) => {
        const [x, y0] = api.coord([api.value(0), api.value(1)])
        const y1 = api.coord([api.value(0), api.value(2)])[1]!
        return { type: 'rect', shape: { x: x! - 3, y: Math.min(y0!, y1), width: 6, height: Math.max(Math.abs(y0! - y1), 1) },
          style: { fill: palette.sensor, opacity: 0.35 } }
      } },
    { name: 'Mean', type: 'line', data: mean, showSymbol: rows.length < 400, symbolSize: 4,
      lineStyle: { width: 1.5, color: palette.sensor }, itemStyle: { color: palette.sensor },
      connectNulls: false },
  ]
}

/** True when this pane plots the map's field, so Depth reads off the map's colorbar. */
const onMapVariable = computed(() => variable.value === mainStore.selected_variable.var)

/** The map's palette when on its field, else the variable's default colormap, else a plain sequential ramp. */
const depthColors = computed(() => {
  const name = onMapVariable.value ? mainStore.selected_variable.colormap : mainStore.variables.find(v => v.var === variable.value)?.colormap
  return resolveColormap(mainStore.colormaps, name)?.stops.map(s => s[1]) ?? ['#0d366b', '#3987e5', '#cde2fb']
})

/** Off the map's field, the auto colour fit (display units); cleared when the data changes. */
const localFit = ref<[number, number] | null>(null)
watch([variable, shown], () => { localFit.value = null })

/** The map's colorbar range (display units) when on its field, else the auto colour fit, else the data's extent. */
const depthRange = computed((): [number, number] | null => {
  const { colormapMin: lo, colormapMax: hi } = mainStore.selected_variable
  if (onMapVariable.value && lo != null && hi != null) {
    const min = show(variable.value, lo), max = show(variable.value, hi)
    if (min != null && max != null) return [min, max]
  }
  return localFit.value ?? sharedValues.value
})

/** Display values of every area's points inside the current time zoom (all depths: the y axis doesn't zoom). */
function visibleValues(): (number | null)[] {
  const z = (charts[0]?.getOption().dataZoom as { start: number, end: number }[] | undefined)?.[0]
  const sq = squeeze.value, span = timeSpan.value
  const [x0, x1] = sq ? [0, sq.length] : span ?? [0, 0]
  const lo = x0 + (x1 - x0) * (z?.start ?? 0) / 100, hi = x0 + (x1 - x0) * (z?.end ?? 100) / 100
  const v = variable.value
  return loaded.value.flatMap(d => d.points.time.flatMap((iso, i) => {
    const x = xOf(Date.parse(iso))
    return x >= lo && x <= hi ? [show(v, d.points.value[i]!)] : []
  }))
}
/** The 2nd–98th percentile fit for a variable the map isn't showing, so it stays local to this chart. */
function fitLocal(values: (number | null)[]) {
  const v = values.filter((x): x is number => Number.isFinite(x)).sort((a, b) => a - b)
  if (v.length < 2) return
  const a = percentileOf(v, 2), b = percentileOf(v, 98)
  if (a !== b) localFit.value = [a, b]
}

function depthSeries(d: AreaResponse, v: string): echarts.SeriesOption[] {
  // Index third so the Points tooltip reads it; the display value is the colour.
  const rows = d.points.time.map((iso, i) => [xOf(Date.parse(iso)), d.points.depth[i]!, i, show(v, d.points.value[i]!) ?? NaN])
  return [{ name: 'Observations', type: 'scatter', data: rows, symbolSize: 4, encode: { x: 0, y: 1 } }]
}

/** Min and max of the finite numbers, or null. */
function extent(values: Iterable<number | null | undefined>): [number, number] | null {
  let lo = Infinity, hi = -Infinity
  for (const x of values) {
    if (x == null || !Number.isFinite(x)) continue
    if (x < lo) lo = x
    if (x > hi) hi = x
  }
  return lo <= hi ? [lo, hi] : null
}
/** The extent widened to a 1/2/5 step (about five ticks), and that step, so every chart labels the same ticks. */
function niceExtent([lo, hi]: [number, number]): [number, number, number] {
  if (!(hi > lo)) return [lo - 1, hi + 1, 1]
  const raw = (hi - lo) / 5
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 5, 10].find(k => raw <= k * mag)! * mag
  return [Math.floor(lo / step) * step, Math.ceil(hi / step) * step, step]
}

/** One value scale for every area's chart, in display units: what the current view plots. */
const sharedValues = computed(() => {
  const v = variable.value
  if (view.value === 'mean') {
    return extent(function* () {
      for (const rows of meanBins.value) for (const r of rows) { yield show(v, r.mean); if (r.lo != null && r.hi != null) { yield show(v, r.lo); yield show(v, r.hi) } }
      yield* modelValues()
    }())
  }
  return extent(function* () {
    for (const d of loaded.value) for (const x of d.points.value) yield show(v, x)
    if (view.value === 'points') yield* modelValues()
  }())
})
function* modelValues() {
  const v = variable.value
  for (const rows of areaModel.value) {
    for (const r of rows) { yield show(v, r.mean); if (r.clim) { yield show(v, r.clim[1]); yield show(v, r.clim[2]) } }
  }
}
const sharedMaxDepth = computed(() => extent(loaded.value.flatMap(d => d.points.depth))?.[1] ?? null)

function depthVisualMap() {
  const [min, max] = depthRange.value ?? [0, 1]
  return {
    type: 'continuous', dimension: 3, min, max: max > min ? max : min + 1, calculable: true, precision: 2,
    right: 4, top: 'middle', itemHeight: 120, itemWidth: 10, textStyle: { fontSize: 10 },
    inRange: { color: depthColors.value },
  }
}

function renderOne(i: number) {
  const el = chartEls[i]
  if (!el) return
  let chart = charts[i]
  if (chart && chart.getDom() !== el) { chart.dispose(); chart = null }
  if (!chart) {
    chart = charts[i] = echarts.init(el, 'dark', { renderer: 'canvas' })
    chart.on('datazoom', () => syncZoom(chart!))
    chart.on('mouseover', p => hoverPoint(i, (p as { value?: number[] }).value?.[2]))
    chart.on('mouseout', () => { mainStore.obsAreaHover = null })
  }
  const d = shown.value[i]
  const v = variable.value
  const unit = unitOf(v)
  const name = nameOf(v)
  if (!d) { chart.clear(); return }
  const last = i === areas.value.length - 1
  const depthView = view.value === 'depth' && d.points.time.length > 0
  const series = view.value === 'mean' ? meanSeries(v, i) : depthView ? depthSeries(d, v) : pointsSeries(d, v, i)
  const sq = squeeze.value
  if (sq && series[0]) {
    series[0].markLine = {
      silent: true, symbol: 'none', label: { show: false }, animation: false,
      lineStyle: { type: 'dashed', color: palette.muted, opacity: 0.5, width: 1 },
      data: sq.seams.map(x => ({ xAxis: x })),
    }
  }
  const span = timeSpan.value
  const values = sharedValues.value && niceExtent(sharedValues.value)
  const depths = sharedMaxDepth.value != null ? niceExtent([0, sharedMaxDepth.value]) : null
  chart.setOption({
    animation: false,
    legend: { show: !depthView, top: 0, right: 4, itemWidth: 10, itemHeight: 10, textStyle: { fontSize: 11 }, // The model's own symbols are invisible (hover targets only), so its legend icon is coloured here.
      data: [...new Set(series.map(s => s.name as string).filter(n => !n.startsWith('_')))]
        .map((n) => {
          if (n === MODEL_NAME) return { name: n, itemStyle: { color: palette.model, opacity: 1 } }
          const t = TYPES.find(t => TYPE_LABEL[t] === n)
          return t ? { name: n, icon: TYPE_SYMBOL[t] } : n
        }) },
    grid: { left: 56, right: depthView ? 64 : 18, top: 24, bottom: last ? 46 : (sq ? 34 : 24) },
    ...(depthView ? { visualMap: depthVisualMap() } : {}),
    tooltip: {
      trigger: 'item',
      formatter: (p: unknown) => {
        const { seriesName, value } = p as { seriesName: string, value: number[] }
        const head = letterOf(i) ? `Area ${letterOf(i)} · ` : ''
        if (seriesName === MODEL_NAME) {
          const r = areaModel.value[i]![value[3]!]!
          return `${head}${timeFmt(r.t, modelUnit.value)} · ${sourceLabel()} over the area<br/>Model: ${fmt(v, show(v, r.mean))}`
            + (r.clim ? `<br/><span style="opacity:.7">climatology ${fmt(v, show(v, r.clim[0]))} (${fmt(v, show(v, r.clim[1]), { unit: false })} – ${fmt(v, show(v, r.clim[2]))})</span>` : '')
        }
        if (view.value === 'mean') {
          const r = meanBins.value[i]![value[2]!]!
          return `${head}${timeFmt(r.t, meanUnit.value)} · mean of ${r.platforms} platform${r.platforms === 1 ? '' : 's'}<br/>`
            + `${name}: ${fmt(v, show(v, r.mean))}`
            + (r.lo != null && r.hi != null ? `<br/><span style="opacity:.7">10–90% of ${r.n!.toLocaleString('en-CA')} value${r.n === 1 ? '' : 's'}: ${fmt(v, show(v, r.lo), { unit: false })} – ${fmt(v, show(v, r.hi))}</span>` : '')
        }
        const k = value[2]!
        const pl = d.platforms[d.points.platform[k]!]!
        const isCast = pl.type === 'ctd' || pl.type === 'bottle'
        const oneCast = isCast && pl.lat != null
        const n = d.points.n[k]!
        const model = d.points.model?.[k]
        const when = oneCast ? moment.utc(d.points.time[k]).tz(APP_TIMEZONE).format('YYYY-MM-DD HH:mm z') : timeFmt(Date.parse(d.points.time[k]!), d.bin)
        return `${head}${platformLabel(pl)}<br/>${when}<br/>${name}: ${fmt(v, show(v, d.points.value[k]!))}`
          + (model != null && modelOn.value ? `<br/>Model: ${fmt(v, show(v, model))}` : '')
          + `<br/><span style="opacity:.7">${n > 1 ? `mean of ${n}, ${fmt(v, show(v, d.points.min[k]!), { unit: false })} – ${fmt(v, show(v, d.points.max[k]!))} · ` : ''}`
          + `${isCast || pl.depth == null ? 'mean depth ' : ''}${d.points.depth[k]} m</span>`
      },
    },
    // Every area's chart spans the same time, so the stack lines up.
    xAxis: sq
      ? { type: 'value', min: 0, max: sq.length, splitLine: { show: false },
          axisLabel: { hideOverlap: true, formatter: (x: number) => moment.utc(sq.from(x)).tz(APP_TIMEZONE).format('MMM D[\n]YYYY') } }
      : { type: 'time', min: span?.[0], max: span?.[1] },
    yAxis: depthView
      ? { type: 'value', inverse: true, min: 0, max: depths?.[1], interval: depths?.[2], name: 'Depth (m)', nameLocation: 'middle', nameGap: 42 }
      : { type: 'value', scale: true, min: values?.[0], max: values?.[1], interval: values?.[2], name: unit ? `${name} (${unit})` : name, nameLocation: 'middle', nameGap: 42 },
    // One slider under the stack; syncZoom carries it to the others.
    dataZoom: [{ type: 'inside', filterMode: 'none', ...zoomWindow() }, ...(last ? [{ type: 'slider', height: 14, bottom: 6, filterMode: 'none', ...zoomWindow() }] : [])],
    series,
  }, true)
}

// echarts.connect matches dataZoom components by index, and only the last
// chart has the slider, so the slider moved that chart alone. Every chart
// spans the same time, so the same start/end percent lines them all up.
let syncing = false
const VIEW_SCOPE = 'area'
/** The stored zoom (times, ms) as this render's axis values, or nothing to show it all. */
function zoomWindow() {
  const z = readViewState<[number, number] | null>(VIEW_SCOPE, 'zoom', null)
  return z ? { startValue: xOf(z[0]), endValue: xOf(z[1]) } : {}
}
const zoomed = computed(() => readViewState(VIEW_SCOPE, 'zoom', null) != null)
function zoomOut() {
  writeViewState(VIEW_SCOPE, 'zoom', null)
  syncing = true
  for (const c of charts) c?.dispatchAction({ type: 'dataZoom', start: 0, end: 100 })
  syncing = false
}
function syncZoom(source: echarts.ECharts) {
  if (syncing) return
  const z = (source.getOption().dataZoom as { start: number, end: number }[] | undefined)?.[0]
  if (!z) return
  // Kept as times, not percent: a view or bin switch re-renders with setOption(…, true), which resets
  // dataZoom, and can change the span (bins start earlier, Depth has no model). Fully out = none.
  const sq = squeeze.value, span = timeSpan.value
  const [x0, x1] = sq ? [0, sq.length] : span ?? [0, 0]
  const at = (pct: number) => { const x = x0 + (x1 - x0) * pct / 100; return sq ? sq.from(x) : x }
  writeViewState(VIEW_SCOPE, 'zoom', z.start <= 0 && z.end >= 100 ? null : [at(z.start), at(z.end)])
  syncing = true
  for (const c of charts) if (c && c !== source) c.dispatchAction({ type: 'dataZoom', start: z.start, end: z.end })
  syncing = false
}

function render() {
  charts.splice(areas.value.length).forEach(c => c?.dispose())
  areas.value.forEach((_, i) => renderOne(i))
}

watch([shown, modelDays, view, variable, showModel, depthColors, depthRange, squeeze, () => areas.value.length, () => mainStore.unitPreference[variable.value]], () => nextTick(render))
// The pane is v-show'd: measure again once it's on screen.
watch(() => props.active, (on) => { if (on) nextTick(() => charts.forEach(c => c?.resize())) })

onMounted(() => {
  registerEchartsDarkTheme()
  resizeObserver = new ResizeObserver(() => charts.forEach(c => c?.resize()))
  chartEls.forEach(el => el && resizeObserver!.observe(el))
  nextTick(render)
})
onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  charts.forEach(c => c?.dispose())
  charts.length = 0
  if (timer) clearTimeout(timer)
})

// ── CSV ─────────────────────────────────────────────────────────────────────
const csvContext = computed<CsvContext | null>(() => {
  const a = areas.value[0]
  const span = timeSpan.value
  if (!a || (!loaded.value.length && !modelDays.value.some(rows => rows.length))) return null
  return {
    source: 'sensor',
    sourceLabel: areas.value.length > 1 ? `Observations in ${areas.value.length} areas` : `Observations ${withinLabel(a)}`,
    citation: shown.value.some(d => d?.points.model) || modelShown.value.some(Boolean) ? modelCitations(mainStore.selected_variable.source) : undefined,
    variable: variable.value,
    variableName: nameOf(variable.value),
    unit: unitOf(variable.value),
    depth: null,
    locationLabel: areas.value.length > 1 ? `${areas.value.length}-areas` : (a.preset ?? `${a.radiusKm}km-around-${coordLabel(a.lat, a.lng)}`),
    latitude: a.lat,
    longitude: a.lng,
    timeRange: span ? [csvTimestamp(span[0]), csvTimestamp(span[1])] : null,
  }
})
const csvExport = provideCsvExport(csvContext)
const csvDatasets = csvExport.datasets
csvExport.register((): CsvDataset[] => {
  const ctx = csvContext.value
  if (!ctx) return []
  const v = variable.value
  const u = unitOf(v) || null
  return areas.value.flatMap((a, i): CsvDataset[] => {
    const letter = letterOf(i)
    const tag = letter ? ` · ${letter}` : ''
    const slug = letter ? `area-${letter.toLowerCase()}` : 'area'
    const m = modelShown.value[i]
    const days = modelDays.value[i] ?? []
    const model: CsvDataset[] = m && days.length
      ? [{
          label: `${sourceLabel()} over the area${tag}`, slug: `${slug}-model`,
          columns: [
            { header: 'time', accessorKey: 'time' }, { header: `${csvModelColumn(sourceLabel())}_mean`, accessorKey: 'v', unit: u },
            ...(m.climatology ? [{ header: 'climatology_mean', accessorKey: 'cm', unit: u }, { header: 'climatology_min', accessorKey: 'clo', unit: u },
              { header: 'climatology_max', accessorKey: 'chi', unit: u }] : []),
          ],
          rows: days.map(r => ({ time: isoDay(r.t), v: show(v, r.v), cm: r.clim && show(v, r.clim[0]), clo: r.clim && show(v, r.clim[1]), chi: r.clim && show(v, r.clim[2]) })),
          meta: [...csvMeta({ ...ctx, sourceLabel: `${sourceLabel()} ${withinLabel(a)}`, latitude: a.lat, longitude: a.lng }, [
            ...(letter ? [['area', letter] as [string, string]] : []),
            shapeMeta(a), ['depth_range_m', `${a.depthMin}-${a.depthMax}`], ['observation_period', periodLabel.value],
          ]),
          ['averaging', `daily mean over ${m.cells} grid cells${m.stride > 1 ? ` (every ${m.stride}th row and column: ${m.sampled})` : ''} and depth levels ${m.levels.join(', ')} m, weighted by layer thickness`],
          ...(m.climatology ? [['climatology', `the area's daily means by calendar day, ${m.climatology.years[0]}-${m.climatology.years[1]}`] as [string, string]] : [])],
        }]
      : []
    const d = shown.value[i]
    if (!d) return model
    const modelByT = new Map((modelBins.value[i] ?? []).map(r => [r.t, r.mean]))
    const counts = countsOf(d)
    const meta = csvMeta({ ...ctx, sourceLabel: `Observations ${withinLabel(a)} (${sourcesLabel(i)})`, latitude: a.lat, longitude: a.lng }, [
      ...(letter ? [['area', letter] as [string, string]] : []),
      shapeMeta(a), ['depth_range_m', `${a.depthMin}-${a.depthMax}`],
      ['observation_period', periodLabel.value],
      ['casts', d.castsTruncated ? `latest ${counts.ctd + counts.bottle} of ${d.castsTotal}` : undefined],
    ])
    return [
      {
        label: `Points${tag}`, slug: `${slug}-points`,
        columns: [
          { header: 'platform_type', accessorKey: 'type' }, { header: 'platform', accessorKey: 'platform' },
          { header: 'latitude', accessorKey: 'lat' }, { header: 'longitude', accessorKey: 'lon' },
          { header: 'time', accessorKey: 'time' }, { header: 'depth', accessorKey: 'depth', unit: 'm' },
          { header: 'mean', accessorKey: 'value', unit: u }, { header: 'min', accessorKey: 'min', unit: u },
          { header: 'max', accessorKey: 'max', unit: u }, { header: 'n_obs', accessorKey: 'n' },
          ...(d.points.model ? [{ header: csvModelColumn(sourceLabel()), accessorKey: 'model', unit: u }] : []),
        ],
        rows: d.points.time.map((t, k) => {
          const p = d.platforms[d.points.platform[k]!]!
          return {
            type: p.type, platform: p.type === 'sensor' || p.type === 'glider' || p.type === 'argo' ? p.name : p.id,
            lat: p.lat, lon: p.lon, time: csvTimestamp(t), depth: d.points.depth[k],
            value: show(v, d.points.value[k]!), min: show(v, d.points.min[k]!), max: show(v, d.points.max[k]!), n: d.points.n[k],
            model: d.points.model?.[k] != null ? show(v, d.points.model[k]!) : null,
          }
        }),
        meta: [...meta, ['bin', `${BIN_LABEL[d.bin]} mean per platform`], ['time', `start of each ${d.bin} (UTC)`],
          ...(d.points.model ? [['model', `${sourceLabel()} at each point's nearest grid cell, depth levels and output time (else day)`] as [string, string]] : [])],
      },
      {
        label: `Mean across platforms${tag}`, slug: `${slug}-mean`,
        columns: [
          { header: 'time', accessorKey: 'time' }, { header: 'mean', accessorKey: 'mean', unit: u },
          { header: 'p10_all_values', accessorKey: 'lo', unit: u }, { header: 'p90_all_values', accessorKey: 'hi', unit: u },
          { header: 'values', accessorKey: 'n' }, { header: 'platforms', accessorKey: 'platforms' },
          ...(d.points.model ? [{ header: `${csvModelColumn(sourceLabel())}_mean`, accessorKey: 'model', unit: u }] : []),
        ],
        rows: (meanBins.value[i] ?? []).map((r) => {
          const m = modelByT.get(r.t)
          return { time: csvTimestamp(r.t), mean: show(v, r.mean), lo: r.lo == null ? null : show(v, r.lo), hi: r.hi == null ? null : show(v, r.hi), n: r.n, platforms: r.platforms,
            model: m != null ? show(v, m) : null }
        }),
        meta: [...meta, ['bin', BIN_LABEL[meanUnit.value]], ['time', `start of each ${meanUnit.value} (UTC)`], ['averaging', 'each platform once per bin; all casts of a kind in a bin count as one'], ['p10/p90', 'percentiles of every raw value in the bin, pooled across platforms']],
      },
      ...model,
    ]
  })
})
</script>

<style scoped>
.area-field {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11.5px;
  color: var(--ui-text-muted);
}
/* Areas share the height; past a readable minimum the stack scrolls. */
.area-stack {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
  overflow-y: auto;
}
.area-row {
  flex: 1 1 0;
  min-height: 170px;
  display: flex;
  flex-direction: column;
}
/* In the chart's 24 px top margin, clear of the legend at the right. */
.area-label {
  position: absolute;
  top: 0;
  left: 56px;
  z-index: 1;
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 11.5px;
  max-width: 60%;
}
.area-label__sources {
  color: var(--ui-text-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  min-width: 0;
}
.area-label--focus .area-letter { border-color: var(--ui-text-muted); }
.area-letter {
  font-weight: 600;
  color: var(--ui-text-highlighted);
  border: 1px solid var(--ui-border-accented);
  border-radius: 4px;
  padding: 0 5px;
  line-height: 18px;
}
.area-chart-wrap {
  position: relative;
  flex: 1 1 auto;
  min-height: 0;
}
.area-chart {
  position: absolute;
  inset: 0;
}
.area-empty {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--ui-text-muted);
  font-size: 12.5px;
  pointer-events: none;
}
</style>
