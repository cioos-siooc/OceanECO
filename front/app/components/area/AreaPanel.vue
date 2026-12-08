<template>
  <div class="area-panel flex flex-col h-full p-3">
    <!-- No circle yet: the whole view is keyed off the drawn box. -->
    <div v-if="!areas.length" class="flex flex-col items-center justify-center grow text-center px-6">
      <UIcon name="i-mdi-circle-outline" class="size-[56px] text-gray-500" />
      <div class="text-gray-500 mt-2">
        Press and drag on the map to draw a circle: every visible sensor, glider, Argo float and ship cast inside it,
        within the depth range and observation period, comes together here. A click places a 5 km circle.
        Add up to {{ MAX_OBS_AREAS }} circles to compare them.
      </div>
    </div>

    <template v-else>
      <div class="flex items-center flex-wrap mb-2" style="gap:8px;">
        <USelect v-model="variable" :items="variableItems" size="xs" class="w-44" aria-label="Variable" />
        <UTooltip text="One depth range for every area">
          <label class="area-field">
          <span>Depth</span>
          <UInputNumber
:model-value="areas[0]!.depthMin" :min="0" :max="12000" :step="5" size="xs" class="w-22"
            aria-label="Depth from (m)" @update:model-value="(v) => mainStore.setObsAreaDepth(v ?? 0, areas[0]!.depthMax)" />
          <span class="text-muted">–</span>
          <UInputNumber
:model-value="areas[0]!.depthMax" :min="0" :max="12000" :step="5" size="xs" class="w-22"
            aria-label="Depth to (m)" @update:model-value="(v) => mainStore.setObsAreaDepth(areas[0]!.depthMin, v ?? areas[0]!.depthMax)" />
          <span class="text-muted">m</span>
        </label>
        </UTooltip>
        <SegmentedControl v-model="view" :items="viewItems" size="xs" aria-label="Area view" />
        <SegmentedControl v-model="bin" :items="binItems" size="xs" aria-label="Time bin" />
        <UTooltip v-if="hasModel" :text="`${sourceLabel()} sampled where, when and at the depths each observation was taken`">
          <UButton
size="xs" variant="outline" color="neutral" :class="showModel ? 'oe-on' : ''" :aria-pressed="showModel"
          @click="showModel = !showModel">Model</UButton>
        </UTooltip>
        <AutoColorButton v-if="view === 'depth' && loaded.length" :values="visibleValues" :fit="onMapVariable ? undefined : fitLocal" />
        <UIcon v-if="loading" name="i-mdi-loading" class="animate-spin size-[14px] text-primary" />
        <div class="grow" />
        <UTooltip :text="areas.length >= MAX_OBS_AREAS ? `Up to ${MAX_OBS_AREAS} areas` : 'Press and drag on the map for another circle to compare'">
          <span class="inline-flex"><UButton
variant="outline" color="neutral" size="xs" leading-icon="i-mdi-plus-circle-outline" :disabled="areas.length >= MAX_OBS_AREAS"
          @click="mainStore.requestObsAreaRedraw()">
          Add area
        </UButton></span>
        </UTooltip>
        <DownloadButton :datasets="csvDatasets" size="xs" class="shrink-0" />
      </div>

      <UAlert v-if="loadErrors.some(Boolean)" color="error" variant="subtle" class="mb-2 shrink-0" :description="loadErrors.filter(Boolean).join(' ')" />

      <ChartContextBar :items="contextItems" />

      <!-- One chart per area, stacked on shared axes: same time span, value
           scale (or depth and colour scale) and zoom, so they compare by eye. -->
      <div class="area-stack">
        <div v-for="(a, i) in areas" :key="i" class="area-row">
          <div class="area-row__head">
            <span v-if="areas.length > 1" class="area-letter">{{ AREA_LETTERS[i] }}</span>
            <span class="oe-num">{{ fmtCoord(a.lat, a.lng) }}</span>
            <label class="area-field">
              <span>Radius</span>
              <UInputNumber
:model-value="a.radiusKm" :min="0.1" :max="200" :step="1" :step-snapping="false"
                :format-options="{ maximumFractionDigits: 1 }" size="xs" class="w-24" aria-label="Radius (km)"
                @update:model-value="(v) => mainStore.setObsArea(i, { ...a, radiusKm: v ?? a.radiusKm })" />
              <span class="text-muted">km</span>
            </label>
            <UTooltip text="Tilt the map to see this box and its observations in 3D (or flatten it)">
              <UButton
size="xs" variant="outline" color="neutral" :class="tilted && mainStore.obsAreaFocus === i ? 'oe-on' : ''"
              :aria-pressed="tilted && mainStore.obsAreaFocus === i" @click="tilt(i)">3D</UButton>
            </UTooltip>
            <!-- The 3D box's seafloor follows the focused area, so the toggle sits beside that area's 3D. -->
            <UTooltip v-if="mainStore.obsAreaFocus === i" text="Show the seafloor around the circle when the map is tilted">
              <UButton
size="xs" variant="outline" color="neutral" :class="mainStore.showSeafloor ? 'oe-on' : ''"
              :aria-pressed="mainStore.showSeafloor"
              @click="mainStore.setShowSeafloor(!mainStore.showSeafloor)">Seafloor</UButton>
            </UTooltip>
            <UTooltip text="Only what the map shows: layer toggles, sensor filters and the observation period apply">
              <span
class="area-row__sources">
              {{ sourcesLabel(i) }}<template v-if="shown[i]?.castsTruncated"> (casts: latest {{ castCount(i).toLocaleString('en-CA') }} of {{ shown[i]!.castsTotal.toLocaleString('en-CA') }})</template>
            </span>
            </UTooltip>
            <div class="grow" />
            <UTooltip text="Press and drag on the map to redraw this circle">
              <UButton
size="xs" variant="outline" color="neutral" icon="i-mdi-circle-outline" label="Redraw" :aria-label="`Redraw area ${AREA_LETTERS[i]}`"
              @click="mainStore.requestObsAreaRedraw(i)" />
            </UTooltip>
            <UTooltip text="Remove this area">
              <UButton
size="xs" variant="ghost" color="neutral" icon="i-mdi-close" :aria-label="`Remove area ${AREA_LETTERS[i]}`" @click="mainStore.setObsArea(i, null)" />
            </UTooltip>
          </div>
          <div class="area-chart-wrap">
            <div :ref="setChartEl(i)" class="area-chart" />
            <div v-if="!loading && shown[i] && !shown[i]!.points.time.length" class="area-empty">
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
 * mooring doesn't outweigh a monthly cast; the band spans the platforms'
 * means and the tooltip says how many went in.
 *
 * "Depth" plots each platform's values per depth (the API's `byDepth`) against
 * time and depth, coloured by value, so nothing is averaged across platforms or
 * over the depth range.
 *
 * "Model" overlays the selected model sampled at the observations (the API's
 * `points.model`), not averaged over the whole box, so the two differ by
 * model error rather than by where the platforms happened to sample. Its Mean
 * line averages the same way, over the points that have a model match.
 */
import { ref, shallowRef, computed, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import axios from 'axios'
import moment from 'moment-timezone'
import * as echarts from '@/utils/echarts'
import { useRuntimeConfig } from '#app'
import { useMainStore, MAX_OBS_AREAS, type ObsArea, type ObsAreaMarker } from '~/stores/main'
import { APP_TIMEZONE } from '@/config/app'
import { chart as palette } from '@/config/palette'
import { describeObsFilter, isoDay, squeezedAxis } from '@/utils/obsFilter'
import { haversineM } from '@/utils/sensorMerge'
import { fmtCoord } from '@/utils/format'
import { AREA_LETTERS } from '~~/composables/useObsAreaLayer'
import { useObsVariable } from '~~/composables/useObsVariable'
import { resolveColormap } from '~~/composables/useColormapResolver'
import { registerEchartsDarkTheme } from '~~/composables/useEchartsTheme'
import { csvMeta, csvTimestamp, provideCsvExport, type CsvContext, type CsvDataset } from '~~/composables/useCsvExport'
import ChartContextBar, { type ContextItem } from '../ChartContextBar.vue'
import DownloadButton from '../ui/DownloadButton.vue'
import SegmentedControl from '../ui/SegmentedControl.vue'
import AutoColorButton from '../ui/AutoColorButton.vue'
import { percentileOf } from '~~/composables/useAnalysisStatistics'
import { useModelSource } from '~~/composables/useModelSource'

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
  castsTruncated: boolean
  castsTotal: number
}

const props = defineProps<{ active: boolean }>()

const mainStore = useMainStore()
const { sourceLabel } = useModelSource()
const config = useRuntimeConfig()
const { nameOf, unitOf, show, fmt } = useObsVariable()

const areas = computed(() => mainStore.obsAreas)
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
  { value: 'mean' as const, label: 'Mean', title: 'Mean across platforms per time bin, each platform counted once' },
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
/** Tilt onto area `i`, or flatten when it's the one tilted onto: the 3D box and seafloor follow the focused area. */
function tilt(i: number) {
  mainStore.focusObsArea(i)
  mainStore.toggleObsAreaTilt()
}

// ── Fetch ───────────────────────────────────────────────────────────────────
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
    lat: a.lat, lon: a.lng, radiusKm: a.radiusKm, depthMin: a.depthMin, depthMax: a.depthMax,
    period,
    diel: p.diel,
    ...sourcesFor(a),
    bin: bin.value,
    byDepth: view.value === 'depth',
    source: mainStore.selected_variable.source,
  }))
})
const requestKeys = computed(() => requestBodies.value.map(b => JSON.stringify(b)))

// Responses by request, so removing area A shows B's without refetching it.
const cache = new Map<string, AreaResponse>()
const errors = new Map<string, string>()
const inflight = new Set<string>()
const loading = ref(false)
/** Each area's latest response; an area keeps its previous one while its new request loads. */
const shown = shallowRef<(AreaResponse | null)[]>([])
const loadErrors = shallowRef<(string | null)[]>([])

function refresh() {
  const keys = requestKeys.value
  shown.value = keys.map((k, i) => cache.get(k) ?? shown.value[i] ?? null)
  loadErrors.value = keys.map(k => errors.get(k) ?? null)
  loading.value = keys.some(k => inflight.has(k))
  for (const k of cache.keys()) if (!keys.includes(k)) cache.delete(k)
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
  refresh()
}

// Debounced for typing a radius or dragging the period's year brush; a
// hidden pane waits until it's shown.
let timer: ReturnType<typeof setTimeout> | null = null
watch([requestKeys, () => props.active], () => {
  refresh()
  if (!props.active) return
  if (timer) clearTimeout(timer)
  timer = setTimeout(loadAll, 300)
}, { immediate: true })

// ── Derived series ──────────────────────────────────────────────────────────
const TYPE_LABEL: Record<PlatformType, string> = {
  sensor: 'Moorings & sensors', glider: 'Gliders', argo: 'Argo floats', ctd: 'CTD casts', bottle: 'Bottle casts',
}
// As in the observation-period strip: sensors, gliders, Argo, then casts.
const TYPE_COLOR: Record<PlatformType, string> = palette.platform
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
      const color = TYPE_COLOR[p.type]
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
  mainStore.obsAreaHover = coords.length ? { coords, color: TYPE_COLOR[pl.type] } : null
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
/** First and last observation across every area (ms). */
const timeSpan = computed<[number, number] | null>(() => {
  if (!loaded.value.length) return null
  return [
    Math.min(...loaded.value.map(d => Date.parse(d.points.time[0]!))),
    Math.max(...loaded.value.map(d => Date.parse(d.points.time[d.points.time.length - 1]!))),
  ]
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

interface MeanBin { t: number, mean: number, lo: number, hi: number, platforms: number }
/** Mean of `values` across platforms per bin: each sensor or glider once, all casts of a kind once; nulls skipped. */
function meanBinsOf(d: AreaResponse, values: (number | null)[], unit: Bin): MeanBin[] {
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
    return {
      t, platforms: means.length,
      mean: means.reduce((a, b) => a + b, 0) / means.length,
      lo: Math.min(...means), hi: Math.max(...means),
    }
  })
}
const meanBins = computed(() => shown.value.map(d => (d ? meanBinsOf(d, d.points.value, meanUnit.value) : [])))

// ── Model at the observations ───────────────────────────────────────────────
const modelMatched = computed(() => shown.value.reduce((n, d) => n + (d?.points.model?.filter(m => m != null).length ?? 0), 0))
const hasModel = computed(() => modelMatched.value > 0)
const modelOn = computed(() => hasModel.value && showModel.value)
const modelBins = computed(() => shown.value.map(d => (d?.points.model && hasModel.value ? meanBinsOf(d, d.points.model, meanUnit.value) : [])))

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
  const casts = c.ctd + c.bottle
  if (casts) parts.push(`${casts.toLocaleString('en-CA')} cast${casts === 1 ? '' : 's'}`)
  return parts.join(' · ') || 'no sources'
}
const hiddenLayers = computed(() => {
  const off: string[] = []
  if (!mainStore.showSensorLayer) off.push('sensors')
  if (!mainStore.showGliderLayer) off.push('gliders')
  if (!mainStore.showArgoLayer) off.push('Argo floats')
  if (!mainStore.showCastLayer) off.push('casts')
  return off
})

const contextItems = computed<ContextItem[]>(() => {
  const items: ContextItem[] = [
    { label: 'Period', value: periodLabel.value, title: 'The observation period, set in the sensor panel' },
  ]
  if (hiddenLayers.value.length) items.push({ label: 'Hidden', value: hiddenLayers.value.join(', '), tone: 'muted', title: 'Layers switched off on the map are left out' })
  if (loaded.value.length) items.push({ label: 'Bin', value: BIN_LABEL[view.value === 'mean' ? meanUnit.value : apiBin.value] })
  if (shown.value.some(d => d?.points.model)) {
    const total = shown.value.reduce((n, d) => n + (d?.points.time.length ?? 0), 0)
    items.push(hasModel.value
      ? { label: 'Model', value: `${sourceLabel()} at ${modelMatched.value === total ? 'every' : `${modelMatched.value.toLocaleString('en-CA')} of ${total.toLocaleString('en-CA')}`} point${total === 1 ? '' : 's'}`,
          title: 'Sampled at each observation\'s nearest grid cell, depth and hour (else day), not averaged over the box. Points outside the model\'s domain, time or water column have none.' }
      : { label: 'Model', value: 'no match', tone: 'muted', title: `No observation here falls inside ${sourceLabel()}'s domain, time and water column` })
  }
  return items
})

function emptyMessage(i: number): string {
  const s = sourcesFor(areas.value[i])
  return s.sensorIds.length || s.gliderIds.length || s.casts
    ? `No ${nameOf(variable.value).toLowerCase()} observations in this circle, depth range and period.`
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
  if (p.type === 'ctd' || p.type === 'bottle') return `${p.type === 'ctd' ? 'CTD' : 'Bottle'} cast · ${p.name}`
  if (p.type === 'argo') return `Argo float ${p.name.replace('argo-', '')}`
  return p.name
}

const MODEL_NAME = 'Model at observations'

function pointsSeries(d: AreaResponse, v: string): echarts.SeriesOption[] {
  const out: echarts.SeriesOption[] = []
  if (modelOn.value && d.points.model) {
    const rows: number[][] = []
    d.points.model.forEach((m, i) => { if (m != null) rows.push([xOf(Date.parse(d.points.time[i]!)), show(v, m) ?? NaN, i]) })
    out.push({
      name: MODEL_NAME, type: 'scatter', data: rows, symbol: 'diamond', symbolSize: 4, z: 1,
      large: rows.length > 5000, largeThreshold: 5000, itemStyle: { color: palette.model, opacity: 0.7 }, encode: { x: 0, y: 1 },
    })
  }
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
    symbolSize: t === 'ctd' || t === 'bottle' ? 5 : 3.5, z: 2,
    large: byType.get(t)!.length > 5000, largeThreshold: 5000,
    itemStyle: { color: TYPE_COLOR[t], opacity: 0.8 },
    encode: { x: 0, y: 1 },
  }))]
}

/** A bin series' points, a null between bins more than 1.5 bins apart so the line breaks there. */
function gapped(rows: MeanBin[], value: (r: MeanBin, i: number) => (number | null)[]): (number | null)[][] {
  const gap = 1.5 * APPROX_MS[meanUnit.value]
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

function meanSeries(v: string, i: number): echarts.SeriesOption[] {
  const rows = meanBins.value[i] ?? []
  const modelRows = modelBins.value[i] ?? []
  // A run of empty bins breaks the line rather than bridging it.
  const lo = gapped(rows, r => [r.t, show(v, r.lo)])
  const span = gapped(rows, r => [r.t, (show(v, r.hi) ?? 0) - (show(v, r.lo) ?? 0)])
  const mean = gapped(rows, (r, k) => [r.t, show(v, r.mean), k])
  const model: echarts.SeriesOption[] = modelOn.value && modelRows.length
    ? [{ name: MODEL_NAME, type: 'line', data: gapped(modelRows, (r, k) => [r.t, show(v, r.mean), k]),
        showSymbol: modelRows.length < 400, symbolSize: 4, lineStyle: { width: 1.5, color: palette.model },
        itemStyle: { color: palette.model }, connectNulls: false }]
    : []
  return [
    { name: '_lo', type: 'line', data: lo, stack: 'band', symbol: 'none', lineStyle: { opacity: 0 }, silent: true, tooltip: { show: false } },
    { name: 'Platform range', type: 'line', data: span, stack: 'band', symbol: 'none', lineStyle: { opacity: 0 },
      areaStyle: { color: palette.sensor, opacity: 0.18 }, silent: true, tooltip: { show: false } },
    { name: 'Mean', type: 'line', data: mean, showSymbol: rows.length < 400, symbolSize: 4,
      lineStyle: { width: 1.5, color: palette.sensor }, itemStyle: { color: palette.sensor },
      connectNulls: false },
    ...model,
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
      for (const rows of [...meanBins.value, ...(modelOn.value ? modelBins.value : [])]) {
        for (const r of rows) { yield show(v, r.lo); yield show(v, r.hi) }
      }
    }())
  }
  return extent(function* () {
    for (const d of loaded.value) {
      for (const x of d.points.value) yield show(v, x)
      if (view.value === 'points' && modelOn.value) for (const m of d.points.model ?? []) if (m != null) yield show(v, m)
    }
  }())
})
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
  const series = view.value === 'mean' ? meanSeries(v, i) : depthView ? depthSeries(d, v) : pointsSeries(d, v)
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
    legend: { show: !depthView, top: 0, right: 4, itemWidth: 12, textStyle: { fontSize: 11 }, data: series.map(s => s.name as string).filter(n => !n.startsWith('_')) },
    grid: { left: 56, right: depthView ? 64 : 18, top: 24, bottom: last ? 46 : (sq ? 34 : 24) },
    ...(depthView ? { visualMap: depthVisualMap() } : {}),
    tooltip: {
      trigger: 'item',
      formatter: (p: unknown) => {
        const { seriesName, value } = p as { seriesName: string, value: number[] }
        const head = letterOf(i) ? `Area ${letterOf(i)} · ` : ''
        if (view.value === 'mean') {
          const isModel = seriesName === MODEL_NAME
          const r = (isModel ? modelBins.value[i] : meanBins.value[i])![value[2]!]!
          return `${head}${timeFmt(r.t, meanUnit.value)} · ${isModel ? 'model at ' : 'mean of '}${r.platforms} platform${r.platforms === 1 ? '' : 's'}<br/>`
            + `${isModel ? 'Model' : name}: ${fmt(v, show(v, r.mean))}`
            + (r.platforms > 1 ? `<br/><span style="opacity:.7">range ${fmt(v, show(v, r.lo), { unit: false })} – ${fmt(v, show(v, r.hi))}</span>` : '')
        }
        const k = value[2]!
        const pl = d.platforms[d.points.platform[k]!]!
        const isCast = pl.type === 'ctd' || pl.type === 'bottle'
        const n = d.points.n[k]!
        const model = d.points.model?.[k]
        const when = isCast ? moment.utc(d.points.time[k]).tz(APP_TIMEZONE).format('YYYY-MM-DD HH:mm z') : timeFmt(Date.parse(d.points.time[k]!), d.bin)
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
    dataZoom: [{ type: 'inside', filterMode: 'none' }, ...(last ? [{ type: 'slider', height: 14, bottom: 6, filterMode: 'none' }] : [])],
    series,
  }, true)
}

// echarts.connect matches dataZoom components by index, and only the last
// chart has the slider, so the slider moved that chart alone. Every chart
// spans the same time, so the same start/end percent lines them all up.
let syncing = false
function syncZoom(source: echarts.ECharts) {
  if (syncing) return
  const z = (source.getOption().dataZoom as { start: number, end: number }[] | undefined)?.[0]
  if (!z) return
  syncing = true
  for (const c of charts) if (c && c !== source) c.dispatchAction({ type: 'dataZoom', start: z.start, end: z.end })
  syncing = false
}

function render() {
  charts.splice(areas.value.length).forEach(c => c?.dispose())
  areas.value.forEach((_, i) => renderOne(i))
}

watch([shown, view, variable, showModel, depthColors, depthRange, squeeze, () => areas.value.length, () => mainStore.unitPreference[variable.value]], () => nextTick(render))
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
  if (!a || !loaded.value.length) return null
  return {
    source: 'sensor',
    sourceLabel: areas.value.length > 1 ? `Observations in ${areas.value.length} areas` : `Observations within ${a.radiusKm} km`,
    variable: variable.value,
    variableName: nameOf(variable.value),
    unit: unitOf(variable.value),
    depth: null,
    locationLabel: areas.value.length > 1 ? `${areas.value.length}-areas` : `${a.radiusKm}km-around-${coordLabel(a.lat, a.lng)}`,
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
    const d = shown.value[i]
    if (!d) return []
    const letter = letterOf(i)
    const tag = letter ? ` · ${letter}` : ''
    const slug = letter ? `area-${letter.toLowerCase()}` : 'area'
    const modelByT = new Map((modelBins.value[i] ?? []).map(r => [r.t, r.mean]))
    const counts = countsOf(d)
    const meta = csvMeta({ ...ctx, sourceLabel: `Observations within ${a.radiusKm} km (${sourcesLabel(i)})`, latitude: a.lat, longitude: a.lng }, [
      ...(letter ? [['area', letter] as [string, string]] : []),
      ['radius_km', a.radiusKm], ['depth_range_m', `${a.depthMin}-${a.depthMax}`],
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
          { header: 'value', accessorKey: 'value', unit: u }, { header: 'min', accessorKey: 'min', unit: u },
          { header: 'max', accessorKey: 'max', unit: u }, { header: 'n', accessorKey: 'n' },
          ...(d.points.model ? [{ header: 'model', accessorKey: 'model', unit: u }] : []),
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
        meta: [...meta, ['bin', BIN_LABEL[d.bin]],
          ...(d.points.model ? [['model', `${sourceLabel()} at each point's nearest grid cell, depth levels and output time (else day)`] as [string, string]] : [])],
      },
      {
        label: `Mean across platforms${tag}`, slug: `${slug}-mean`,
        columns: [
          { header: 'time', accessorKey: 'time' }, { header: 'mean', accessorKey: 'mean', unit: u },
          { header: 'platform_min', accessorKey: 'lo', unit: u }, { header: 'platform_max', accessorKey: 'hi', unit: u },
          { header: 'platforms', accessorKey: 'platforms' },
          ...(d.points.model ? [{ header: 'model_mean', accessorKey: 'model', unit: u }] : []),
        ],
        rows: (meanBins.value[i] ?? []).map((r) => {
          const m = modelByT.get(r.t)
          return { time: csvTimestamp(r.t), mean: show(v, r.mean), lo: show(v, r.lo), hi: show(v, r.hi), platforms: r.platforms,
            model: m != null ? show(v, m) : null }
        }),
        meta: [...meta, ['bin', BIN_LABEL[meanUnit.value]], ['averaging', 'each platform once per bin; all casts of a kind in a bin count as one']],
      },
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
.area-row__head {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 11.5px;
  min-height: 26px;
}
.area-row__sources {
  color: var(--ui-text-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  min-width: 0;
}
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
