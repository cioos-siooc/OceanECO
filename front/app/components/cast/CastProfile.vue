<template>
  <div class="flex flex-col h-full min-h-0">
    <div class="flex items-center" style="height: 38px; gap: 4px;">
      <div class="cast-header grow">
        <div class="cast-title truncate">{{ multi ? `${pins.length} casts` : cast ? `${kindLabel} · ${cast.mission || cast.id}` : 'Ship cast' }}</div>
        <div class="cast-subtitle truncate oe-tnum">{{ multi ? `Latest ${timeLabel}` : timeLabel || '–' }}</div>
      </div>
      <UIcon v-if="loading" name="i-mdi-loading" class="animate-spin size-[14px] text-primary shrink-0" />
      <DownloadButton :datasets="csvDatasets" size="xs" class="shrink-0" />
    </div>

    <USelect v-if="varItems.length" v-model="castVar" :items="varItems" size="xs" class="w-full mb-2" aria-label="Cast variable" />

    <div v-if="multi" class="cast-pins">
      <UTooltip v-for="p in pins" :key="p.id" :text="pinTitle(p.id)">
        <span class="cast-pin oe-num" :class="{ 'cast-pin--lacks': lacks(p.id) }">
          <span class="cast-dot" :style="{ background: p.color }" />
          {{ pinLabel(p.id) }}
          <UButton
            variant="link" color="neutral" size="xs" icon="i-mdi-close" class="cast-x"
            :aria-label="`Remove ${pinLabel(p.id)}`" @click="mainStore.selectCast(p.id, true)" />
        </span>
      </UTooltip>
      <UButton variant="outline" color="neutral" size="xs" @click="mainStore.selectCast(mainStore.selectedCastId)">Clear</UButton>
    </div>
    <div v-else-if="cast" class="cast-hint truncate">Shift-click other casts to compare</div>

    <UAlert v-if="loadError" color="error" variant="subtle" class="mb-2 shrink-0" :description="loadError" />

    <template v-else>
      <ChartContextBar :items="contextItems" />
      <div ref="chartEl" class="cast-chart" />
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import axios from 'axios'
import moment from 'moment-timezone'
import * as echarts from '@/utils/echarts'
import { useRuntimeConfig } from '#app'
import { useMainStore } from '~/stores/main'
import { APP_TIMEZONE } from '@/config/app'
import { chart as palette } from '@/config/palette'
import { fmtCoord } from '@/utils/format'
import { castSource } from '@/utils/castSource'
import { useObsVariable } from '~~/composables/useObsVariable'
import { registerEchartsDarkTheme } from '~~/composables/useEchartsTheme'
import { csvMeta, csvTimestamp, provideCsvExport, type CsvContext, type CsvDataset } from '~~/composables/useCsvExport'
import { modelCitations } from '@/config/citations'
import ChartContextBar, { type ContextItem } from '../ChartContextBar.vue'
import DownloadButton from '../ui/DownloadButton.vue'

/**
 * One ship cast (DFO IOS or ONC Community Fishers): a variable's observed profile (value against depth),
 * with the model's profile at the nearest cell and time overlaid when the
 * variable is modelled and the model has data there. Casts reach back to 1930
 * and well past the model's domain, so the model line is a bonus, never a
 * condition: when it's absent the context bar says why.
 *
 * The variable is the app's (`selected_variable.var`), as everywhere else;
 * picking one here sets it.
 */
interface Profile { depth: number[], value: number[] }
interface CastProfileResponse {
  cast: { id: string, dataset: string, kind: 'ctd' | 'bottle', mission: string, time: string, lat: number, lon: number, area: string, maxDepth: number, minDepth: number }
  profiles: Record<string, Profile>
  model: (Profile & { source: string, binMode: 'hourly' | 'daily' }) | null
  modelError: { code: string, message: string } | null
}


const mainStore = useMainStore()
const config = useRuntimeConfig()
const { metaOf, unitOf, show, fmt } = useObsVariable()

/** Every shown cast's response; the selected (latest) one carries the model. */
const responses = ref<Record<string, CastProfileResponse>>({})
const loading = ref(false)
const loadError = ref<string | null>(null)
const pins = computed(() => mainStore.shownCasts)
const multi = computed(() => pins.value.length > 1)
const data = computed(() => responses.value[mainStore.selectedCastId ?? ''] ?? null)
const cast = computed(() => data.value?.cast ?? null)

// ── Variable ────────────────────────────────────────────────────────────────
const available = computed(() => {
  const present = new Set(Object.keys(data.value?.profiles ?? {}))
  // Registry order (model variables first), so every cast lists them alike.
  return Object.keys(mainStore.variableRegistry).filter(v => present.has(v))
})
// The app's variable when this cast measured it, else its first; picking one sets the app's.
const castVar = computed<string>({
  get: () => {
    const vars = available.value
    const field = mainStore.selected_variable.var
    return vars.includes(field) ? field : vars[0] ?? ''
  },
  set: (v: string) => { if (v !== mainStore.selected_variable.var) mainStore.selectVariable(v) },
})
const varItems = computed(() => available.value.map(v => ({ value: v, label: metaOf(v)?.name ?? v })))
/** Whether the selected model has this variable. */
const inModel = (v: string) => mainStore.variables.some(m => m.source === mainStore.selected_variable.source && m.var === v)
const modelled = computed(() => inModel(castVar.value))

// ── Fetch ───────────────────────────────────────────────────────────────────
// Every variable's profile comes in one response; the model half only for the
// one asked about, so a variable change refetches (cheap, and cached here).
const cache = new Map<string, CastProfileResponse>()
async function fetchCast(body: { castId: string, source: string | null, modelVar: string | null }) {
  const key = JSON.stringify(body)
  if (!cache.has(key)) cache.set(key, (await axios.post(`${config.public.apiBaseUrl}/castProfile`, body)).data)
  return cache.get(key)!
}
let request = 0
async function load() {
  const id = mainStore.selectedCastId
  const ids = pins.value.map(p => p.id)
  if (!id) { responses.value = {}; return }
  // The variable on show once this cast's data is in; before that, the map's field.
  const shown = data.value?.cast.id === id ? castVar.value : mainStore.selected_variable.var
  const modelVar = inModel(shown) ? shown : null
  const req = ++request
  loadError.value = null
  loading.value = true
  try {
    // The model overlays the latest cast only: one comparison stays readable.
    const got = await Promise.all(ids.map(c => fetchCast(c === id
      ? { castId: c, source: modelVar ? mainStore.selected_variable.source : null, modelVar }
      : { castId: c, source: null, modelVar: null })))
    if (req !== request) return
    responses.value = Object.fromEntries(ids.map((c, i) => [c, got[i]!]))
  } catch (e) {
    if (req !== request) return
    loadError.value = (axios.isAxiosError(e) && e.response?.data?.detail) || 'Could not load this cast.'
  } finally {
    if (req === request) loading.value = false
  }
}
watch(() => pins.value.map(p => p.id).join(), () => load(), { immediate: true })
watch([castVar, () => mainStore.selected_variable.source], () => load())

// ── Labels ──────────────────────────────────────────────────────────────────
const kindLabel = computed(() => (cast.value?.kind === 'bottle' ? 'Bottle cast' : 'CTD cast'))
const timeLabel = computed(() => (cast.value ? moment.utc(cast.value.time).tz(APP_TIMEZONE).format('YYYY-MM-DD HH:mm z') : ''))
const coordLabel = computed(() => {
  const c = cast.value
  if (!c) return ''
  return fmtCoord(c.lat, c.lon)
})
const pinLabel = (id: string) => { const c = responses.value[id]?.cast; return c ? moment.utc(c.time).tz(APP_TIMEZONE).format('YYYY-MM-DD') : id }
const pinTitle = (id: string) => {
  const c = responses.value[id]?.cast
  if (!c) return id
  const t = moment.utc(c.time).tz(APP_TIMEZONE).format('YYYY-MM-DD HH:mm z')
  return `${c.kind === 'bottle' ? 'Bottle' : 'CTD'} cast ${c.mission || c.id} · ${t} · ${fmtCoord(c.lat, c.lon)}${lacks(id) ? ` · no ${metaOf(castVar.value)?.name ?? castVar.value}` : ''}`
}
/** Loaded, but without the variable on show. */
const lacks = (id: string) => !!responses.value[id] && !responses.value[id]!.profiles[castVar.value]
const model = computed(() => (modelled.value ? data.value?.model ?? null : null))
const modelLabel = computed(() => (model.value ? `${model.value.source}${model.value.binMode === 'daily' ? ' · daily mean' : ' · nearest output'}` : ''))

const contextItems = computed<ContextItem[]>(() => {
  const c = cast.value
  if (!c) return []
  const items: ContextItem[] = [
    { label: multi.value ? 'Latest' : 'Point', value: coordLabel.value, title: `${castSource(c).label} cast ${c.id}${c.area ? ` · ${c.area}` : ''}` },
    { label: 'Range', value: `${Math.round(c.minDepth)}–${Math.round(c.maxDepth)} m` },
  ]
  if (!modelled.value) items.push({ label: 'Model', value: 'not modelled', tone: 'muted' })
  else if (model.value) items.push({ label: 'Model', value: modelLabel.value })
  else items.push({ label: 'Model', value: 'no data here', tone: 'muted', title: data.value?.modelError?.message })
  return items
})

// ── Chart ───────────────────────────────────────────────────────────────────
const chartEl = ref<HTMLElement | null>(null)
let chart: echarts.ECharts | null = null
let resizeObserver: ResizeObserver | null = null

function render() {
  if (!chartEl.value || !data.value) return
  if (!chart) chart = echarts.init(chartEl.value, 'dark', { renderer: 'canvas' })
  const v = castVar.value
  const label = metaOf(v)?.name ?? v
  const unit = unitOf(v)
  const series: echarts.SeriesOption[] = []
  for (const p of pins.value) {
    const r = responses.value[p.id]
    const obs = r?.profiles[v]
    if (!obs) continue
    // One cast keeps the observation blue; several take their pins' colours.
    const color = multi.value ? p.color : palette.sensor
    series.push({
      name: multi.value ? pinTitle(p.id) : 'Cast', type: 'line', data: obs.depth.map((d, i) => [show(v, obs.value[i]!), d]),
      showSymbol: r.cast.kind === 'bottle', symbolSize: 6,
      lineStyle: { width: 1.5, color }, itemStyle: { color },
    })
  }
  if (model.value) {
    const m = model.value
    series.push({
      name: 'Model', type: 'line', data: m.depth.map((d, i) => [show(v, m.value[i]!), d]),
      showSymbol: true, symbolSize: 3,
      lineStyle: { width: 1.5, color: palette.model }, itemStyle: { color: palette.model },
    })
  }
  chart.setOption({
    animation: false,
    // Several casts: the chips above are their legend.
    legend: { top: 0, right: 4, itemWidth: 14, textStyle: { fontSize: 11 }, data: multi.value ? ['Model'] : undefined },
    grid: { left: 40, right: 30, top: 26, bottom: 40 },
    dataZoom: echarts.profileDepthZoom(),
    tooltip: echarts.profileTooltip(() => chart, x => fmt(v, x)),
    xAxis: {
      type: 'value', scale: true, name: unit ? `${label} (${unit})` : label,
      // A 300px-wide drawer fits about four labels, as the model profile's does.
      nameLocation: 'middle', nameGap: 26, splitNumber: 4, axisLabel: { hideOverlap: true },
    },
    yAxis: { type: 'value', inverse: true, name: 'Depth (m)', nameLocation: 'middle', nameGap: 28, min: 0 },
    series,
  }, true)
}

watch([responses, castVar, () => mainStore.unitPreference[castVar.value]], () => nextTick(render))

onMounted(() => {
  registerEchartsDarkTheme()
  resizeObserver = new ResizeObserver(() => chart?.resize())
  if (chartEl.value) resizeObserver.observe(chartEl.value)
  nextTick(render)
})
onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  chart?.dispose()
  chart = null
})

// ── CSV ─────────────────────────────────────────────────────────────────────
const csvContext = computed<CsvContext | null>(() => {
  const c = cast.value
  if (!c || !castVar.value) return null
  return {
    source: 'sensor',
    sourceLabel: `${castSource(c).label} ${c.kind === 'bottle' ? 'bottle' : 'CTD'} cast ${c.id}`,
    sourceUrl: castSource(c).url,
    variable: castVar.value,
    variableName: metaOf(castVar.value)?.name ?? castVar.value,
    unit: unitOf(castVar.value),
    depth: null,
    locationLabel: c.id,
    latitude: c.lat,
    longitude: c.lon,
    timeRange: [csvTimestamp(c.time), csvTimestamp(c.time)],
  }
})
const csvExport = provideCsvExport(csvContext)
const csvDatasets = csvExport.datasets
csvExport.register((): CsvDataset[] => {
  const ctx = csvContext.value
  const v = castVar.value
  if (!ctx) return []
  const u = unitOf(v) || null
  const files: CsvDataset[] = pins.value.flatMap((p) => {
    const r = responses.value[p.id]
    const obs = r?.profiles[v]
    if (!obs) return []
    const c = r.cast
    return [{
      label: multi.value ? pinTitle(p.id) : kindLabel.value, slug: multi.value ? `cast-${c.id}` : 'cast',
      columns: [{ header: 'depth', accessorKey: 'depth', unit: 'm' }, { header: 'value', accessorKey: 'value', unit: u }],
      rows: obs.depth.map((d, i) => ({ depth: d, value: show(v, obs.value[i]!) })),
      meta: csvMeta({
        ...ctx, sourceLabel: `${castSource(c).label} ${c.kind === 'bottle' ? 'bottle' : 'CTD'} cast ${c.id}`, sourceUrl: castSource(c).url,
        locationLabel: c.id, latitude: c.lat, longitude: c.lon, timeRange: [csvTimestamp(c.time), csvTimestamp(c.time)],
      }, [['mission', c.mission], ['area', c.area]]),
    }]
  })
  const m = model.value
  if (m) {
    files.push({
      label: `Model (${modelLabel.value})`, slug: 'cast-model',
      columns: [{ header: 'depth', accessorKey: 'depth', unit: 'm' }, { header: 'value', accessorKey: 'value', unit: u }],
      rows: m.depth.map((d, i) => ({ depth: d, value: show(v, m.value[i]!) })),
      meta: csvMeta({ ...ctx, source: 'model', sourceLabel: `${m.source} model, nearest cell to cast ${cast.value?.id}`, sourceUrl: null, citation: modelCitations(m.source) },
        [['bin', m.binMode === 'daily' ? 'daily mean' : 'nearest output']]),
    })
  }
  return files
})
</script>

<style scoped>
.cast-header { min-width: 0; line-height: 1.25; }
.cast-title { font-weight: 500; font-size: 12.5px; color: var(--ui-text); }
.cast-subtitle { font-size: 11px; color: var(--ui-text-muted); }
.cast-pins { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; margin-bottom: 4px; }
.cast-pin {
  display: inline-flex; align-items: center; gap: 4px;
  font-size: 11px; padding: 1px 0 1px 6px; border-radius: 3px;
  border: 1px solid var(--ui-border); color: var(--ui-text);
}
.cast-pin--lacks { color: var(--ui-text-dimmed); border-style: dashed; }
.cast-dot { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }
.cast-x { padding: 1px; }
.cast-hint { font-size: 11px; color: var(--ui-text-muted); margin-bottom: 4px; }
.cast-chart {
  flex: 1 1 0;
  min-height: 0;
  width: 100%;
  overflow: hidden; /* the canvas's stale px size must never push the drawer into scrollbars */
}
</style>
