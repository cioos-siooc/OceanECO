<template>
  <div class="flex flex-col h-full min-h-0">
    <div class="flex items-center mb-2" style="gap:8px;">
      <!-- Explore's own sub-view switch, passed in so it stays in one place. -->
      <slot name="views" />
      <SegmentedControl v-model="xAxis" :items="xAxisItems" size="xs" aria-label="Horizontal axis" />
      <UTooltip v-if="!compare" text="Tilt the map onto this track to see the section hanging under it, or back to flat">
        <UButton
size="xs" variant="outline" color="neutral" :class="tilted ? 'oe-on' : ''"
        :aria-pressed="tilted"
        @click="mainStore.toggleGliderTilt()">3D</UButton>
      </UTooltip>
      <UTooltip v-if="!compare && tilted" text="Show the seafloor around the track">
        <UButton
size="xs" variant="outline" color="neutral" :class="mainStore.showSeafloor ? 'oe-on' : ''"
        :aria-pressed="mainStore.showSeafloor"
        @click="mainStore.setShowSeafloor(!mainStore.showSeafloor)">Seafloor</UButton>
      </UTooltip>
      <AutoColorButton v-if="overview && gliderHasVar && view === 'sections'" :values="visibleCells" />
<ColorSettingsButton v-if="overview && gliderHasVar && view === 'sections'" />
      <UIcon v-if="loading" name="i-mdi-loading" class="animate-spin size-[14px] text-primary" />
      <div class="grow" />
      <slot name="actions" />
    </div>

    <ChartContextBar v-if="!loadError && (!glider || gliderHasVar)" :items="contextItems">
      <template #range="{ item }">
        <span class="oe-tnum">{{ item.value }}</span>
        <UTooltip v-if="mainStore.gliderRange" text="Zoom back out to the whole deployment">
          <UButton size="xs" variant="ghost" color="neutral" icon="i-mdi-arrow-expand-horizontal" class="-my-1" @click="mainStore.setGliderRange(null)">Whole track</UButton>
        </UTooltip>
      </template>
    </ChartContextBar>

    <UAlert v-if="loadError" color="error" variant="subtle" class="mb-2 shrink-0" :description="loadError" />

    <!-- A glider measures a handful of fields; anything else gets a pointer to what it does have. -->
    <div v-else-if="glider && !gliderHasVar" class="flex flex-col items-center justify-center grow text-center gap-2">
      <div class="text-muted text-sm">{{ name }} doesn't measure {{ variableLabel(varId) }}.</div>
      <div class="flex gap-1">
        <UButton v-for="v in glider.variables" :key="v" size="xs" variant="outline" @click="mainStore.selectVariable(v)">
          {{ variableLabel(v) }}
        </UButton>
      </div>
    </div>

    <!-- Comparison: model, observation and their difference stacked on one
         zoom window, with the bias by depth beside them. -->
    <template v-else-if="compare">
      <UAlert
        v-if="section && !section.model" color="info" variant="subtle" icon="i-mdi-map-marker-off-outline" class="mb-2 shrink-0"
        :title="`No ${sourceLabel()} model to compare`"
        :description="section.modelError?.message ?? undefined" />
      <!-- Scatter: the same window's matched cells, model against observation. -->
      <div v-else-if="overview && view === 'scatter'" class="grow min-h-0">
        <SectionScatter
          v-if="windowCells?.set.model" :depths="windowCells.set.obs.depths" :model="windowCells.set.model!.values" :obs="windowCells.set.obs.values"
          :cols="windowCells.cols" :format="fmtVal" :obs-name="axisName(obsLabel)" :model-name="axisName(sourceLabel())" />
      </div>
      <div v-else-if="overview" class="flex grow min-h-0" style="gap:12px;">
        <div class="flex flex-col grow min-w-0" style="gap:4px;">
          <div v-for="p in comparePanels" :key="p.key" class="cmp-slot" :class="{ 'cmp-last': p.key === 'diff' }">
            <GliderSectionChart
              :ref="(c) => { charts[p.key] = c as ChartRef }" :key="glider!.id" :label="p.label"
              :overview="p.overview!" :detail="p.detail" :extent="section!.extent" :range="mainStore.gliderRange"
              :rgb-fn="p.rgbFn" :x-label="xLabel" :tooltip-formatter="cellTooltip" :marks="mainStore.gliderPins"
              :x-axis="p.key === 'diff'" :depth-window="depthWindow"
              @depth="depthWindow = $event" @range="mainStore.setGliderRange($event)" :mark-depth="mainStore.selected_variable.depth_nc" @pick="onPick" @hover="onHover" @hover-depth="mainStore.setGliderHoverDepth($event)" />
          </div>
        </div>
        <BiasSidebar :stats="stats" :reach="diffRange" :format="fmtVal" :bottom="depthBottom" :window="depthWindow" />
      </div>
    </template>

    <template v-else>
      <div class="hm-slot">
        <GliderSectionChart
v-if="overview" :ref="(c) => { charts.single = c as ChartRef }" :key="glider!.id" :label="`${obsLabel === 'Float' ? 'Argo float' : 'Glider'} · ${xAxis === 'time' ? 'by time' : 'along track'}`"
          :overview="overview" :detail="detail" :extent="section!.extent" :range="mainStore.gliderRange"
          :rgb-fn="rgbFn" :x-label="xLabel" :tooltip-formatter="cellTooltip" :marks="mainStore.gliderPins"
          @range="mainStore.setGliderRange($event)" :mark-depth="mainStore.selected_variable.depth_nc" @pick="onPick" @hover="onHover" @hover-depth="mainStore.setGliderHoverDepth($event)" />
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onBeforeUnmount } from 'vue'
import { useMainStore, formatDepthLabel, isRealtime } from '~/stores/main'
import moment from 'moment'
import { binInstant, nearestLevelIdx } from '~~/composables/useTimeDepthWindow'
import { useVariableRegistry } from '~~/composables/useVariableRegistry'
import { useFieldColorRamp } from '~~/composables/useFieldColorRamp'
import { useModelSource } from '~~/composables/useModelSource'
import { csvFilename, csvMeta, csvModelColumn, csvTimestamp, useCsvExport, type CsvDataset } from '~~/composables/useCsvExport'
import { modelCitations } from '@/config/citations'
import { fetchGliderSection, sectionInPeriod, type GliderSectionResponse } from '~~/composables/useGliderSectionFetch'
import { residualReach, residualRgb, residualStats } from '@/utils/residuals'
import { fmtCoord } from '@/utils/format'
import GliderSectionChart, { type SectionLayer } from './GliderSectionChart.vue'
import BiasSidebar from '../comparison/BiasSidebar.vue'
import SectionScatter from '../comparison/SectionScatter.vue'
import ChartContextBar, { type ContextItem } from '../ChartContextBar.vue'
import SegmentedControl from '../ui/SegmentedControl.vue'
import AutoColorButton from '../ui/AutoColorButton.vue'
import ColorSettingsButton from '../ui/ColorSettingsButton.vue'

/**
 * One glider deployment or Argo float (its cycles as profiles) as a depth x profile section. The x-axis runs
 * over profile numbers, labelled with their time or their distance along the
 * track — the glider moves, which is why this isn't Explore's time-binned view.
 * The whole deployment comes averaged to panel resolution; zooming in (the
 * x slider, or the wheel) asks again for just the window, down to single
 * profiles, and the map highlights that stretch of the track. Colours follow
 * the map's colorbar for the selected field.
 *
 * With `compare` (the Comparison pane) it also asks for the selected model at
 * every column and stacks model, observation and model − observation, sharing
 * the zoom window, with the bias by depth over the window beside them.
 */
const props = withDefaults(defineProps<{
  compare?: boolean
  active?: boolean
  /** With `compare`: the stacked sections, or a scatter of the same window's matched cells. */
  view?: 'sections' | 'scatter'
}>(), { view: 'sections' })
const mainStore = useMainStore()
const { sourceLabel } = useModelSource()
const { variableLabel, toDisplayValue, formatDisplayValue, displayUnit } = useVariableRegistry()
const { rgbFn } = useFieldColorRamp()
type ChartRef = InstanceType<typeof GliderSectionChart> | null
const charts: Record<string, ChartRef> = {}
// The difference panel has its own scale.
const visibleCells = () => Object.entries(charts).flatMap(([k, c]) => (k === 'diff' || !c ? [] : c.visibleValues()))
const glider = computed(() => mainStore.gliders.find(g => g.id === mainStore.selectedGliderId) ?? null)
const varId = computed(() => mainStore.selected_variable.var)
const name = computed(() => (glider.value?.kind === 'argo' ? `Float ${glider.value.glider}` : glider.value?.id ?? ''))
const gliderHasVar = computed(() => !!glider.value?.variables.includes(varId.value))
// Any tilt counts, however it got there: the button then flattens the map.
const tilted = computed(() => (mainStore.mapView?.pitch ?? 0) > 10)

const xAxis = ref<'time' | 'distance'>('time')
const xAxisItems = [
  { value: 'time', label: 'Time' },
  { value: 'distance', label: 'Distance' },
]

const section = ref<GliderSectionResponse | null>(null)
const detailSection = ref<GliderSectionResponse | null>(null)
const loading = ref(false)
const loadError = ref<string | null>(null)

const source = computed(() => (props.compare ? mainStore.selected_variable.source : null))

let requestSeq = 0
watch([() => glider.value?.id, varId, source], async ([id, v, src]) => {
  section.value = null
  loadError.value = null
  if (!id || !gliderHasVar.value) return
  const seq = ++requestSeq
  loading.value = true
  try {
    const data = await fetchGliderSection(id, v, null, src)
    if (seq === requestSeq) section.value = data
  } catch (e: any) {
    if (seq === requestSeq) loadError.value = e?.response?.data?.detail ?? String(e)
  } finally {
    if (seq === requestSeq) loading.value = false
  }
}, { immediate: true })

// The zoomed window at finer resolution; the overview fills in until it lands.
// Not needed when the overview is already one profile per column.
let detailSeq = 0
watch([section, () => mainStore.gliderRange], async ([s, range]) => {
  const seq = ++detailSeq
  if (!s || !range || s.perColumn === 1) { detailSection.value = null; return }
  try {
    const data = await fetchGliderSection(glider.value!.id, varId.value, range, source.value)
    if (seq === detailSeq) detailSection.value = data
  } catch (e) {
    console.warn('glider section window failed:', e)
  }
}, { immediate: true })

/** One response as observation, model and model − observation layers, in the display unit. */
type LayerSet = { obs: SectionLayer, model: SectionLayer | null, diff: SectionLayer | null }
/** Which response, and which set, each layer came from: for times, positions and the tooltip. */
const origin = new WeakMap<SectionLayer, { s: GliderSectionResponse, set: LayerSet }>()

// Columns outside the observation period are blanked, as the map clips the track.
function toLayers(raw: GliderSectionResponse): LayerSet {
  const s = sectionInPeriod(raw, mainStore.obsResolved)
  const disp = (grid: (number | null)[][]) => grid.map(row => row.map(v => v == null ? null : toDisplayValue(varId.value, v)))
  const layer = (values: (number | null)[][]): SectionLayer => ({ profiles: s.profiles, profileEnd: s.profileEnd, depths: s.depths, values })
  const obs = layer(disp(s.values))
  const model = s.model ? layer(disp(s.model)) : null
  const diff = model
    ? layer(model.values.map((row, r) => row.map((m, c) => { const o = obs.values[r]![c]; return m == null || o == null ? null : m - o })))
    : null
  const set = { obs, model, diff }
  for (const l of [obs, model, diff]) if (l) origin.set(l, { s, set })
  return set
}
const overviewSet = computed(() => section.value ? toLayers(section.value) : null)
const detailSet = computed(() => detailSection.value ? toLayers(detailSection.value) : null)
const overview = computed(() => overviewSet.value?.obs ?? null)
const detail = computed(() => detailSet.value?.obs ?? null)

/** The response a layer came from, for its columns' times and positions. */
const sourceOf = (layer: SectionLayer) => origin.get(layer)!.s

/** The finest column covering profile number `p` (clamped to the ends). */
function columnAt(p: number): { s: GliderSectionResponse, i: number } | null {
  const d = detailSection.value
  const s = d && p >= d.profiles[0]! && p <= d.profileEnd[d.profileEnd.length - 1]! ? d : section.value
  if (!s) return null
  let i = s.profiles.findIndex(start => start > p) - 1
  if (i < 0) i = p < s.profiles[0]! ? 0 : s.profiles.length - 1
  return { s, i }
}

// Deployments and floats span years, so every date carries one.
const fmtDate = (iso: string, withTime = false) => new Date(iso).toLocaleString('en-US', {
  month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC',
  ...(withTime ? { hour: '2-digit', minute: '2-digit', hour12: false } : {}),
})
/** Axis label: the date (and time) over its year, to stay narrow. */
const axisDate = (iso: string, withTime: boolean) => {
  const d = new Date(iso)
  const md = d.toLocaleString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' })
  const hm = withTime ? ` ${d.toLocaleString('en-US', { hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'UTC' })}` : ''
  return `${md}${hm}\n${d.getUTCFullYear()}`
}

/** Times at the ends of the zoom window (the whole deployment when not zoomed). */
const windowTimes = computed(() => {
  const s = section.value
  if (!s) return null
  const r = mainStore.gliderRange ?? s.extent
  const a = columnAt(r[0]), b = columnAt(r[1])
  return a && b ? [a.s.time[a.i]!, b.s.time[b.i]!] as const : null
})

const rangeLabel = computed(() => {
  const t = windowTimes.value
  return t ? `${fmtDate(t[0])} – ${fmtDate(t[1])}` : ''
})

// A new function per axis mode / window, so the chart relabels.
const xLabel = computed(() => {
  const mode = xAxis.value
  const t = windowTimes.value
  // Profiles come unevenly in time, so a few weeks' window can already put
  // two labels on one day: give them the hour.
  const withTime = !!t && Date.parse(t[1]) - Date.parse(t[0]) < 45 * 86_400_000
  return (p: number) => {
    const c = columnAt(p)
    if (!c) return ''
    return mode === 'distance' ? `${Math.round(c.s.distanceKm[c.i]!)} km` : axisDate(c.s.time[c.i]!, withTime)
  }
})

function cellTooltip(layer: SectionLayer, col: number, row: number, value: number | null): string {
  const s = sourceOf(layer)
  const step = s.depths.length > 1 ? s.depths[1]! - s.depths[0]! : 1
  const d = s.depths[row]!
  const depth = step > 1.5 ? `${Math.max(0, d - step / 2).toFixed(0)}–${(d + step / 2).toFixed(0)} m` : `${d.toFixed(0)} m`
  const p0 = s.profiles[col]!, p1 = s.profileEnd[col]!
  const profiles = p1 > p0 ? `profiles ${p0}–${p1}, averaged` : `profile ${p0}`
  const fmt = (v: number | null | undefined) => v == null ? 'no data' : formatDisplayValue(varId.value, v, { unit: true })
  const head = `<div style="opacity:.7;margin-bottom:2px;">${fmtDate(s.time[col]!, true)} UTC &middot; ${depth}</div>`
    + `<div style="opacity:.7;margin-bottom:2px;">${fmtCoord(s.lat[col]!, s.lon[col]!)} &middot; ${s.distanceKm[col]!.toFixed(1)} km along track &middot; ${profiles}</div>`
  const { set } = origin.get(layer)!
  if (!props.compare || !set.model) return head + `<div>${variableLabel(varId.value)}: <b>${fmt(value)}</b></div>`
  const diff = set.diff!.values[row]?.[col]
  return head
    + `<div>${obsLabel.value}: <b>${fmt(set.obs.values[row]?.[col])}</b></div>`
    + `<div>${sourceLabel()}: <b>${fmt(set.model.values[row]?.[col])}</b></div>`
    + `<div>Model − ${obsLabel.value.toLowerCase()}: <b>${diff == null ? '—' : fmtVal(diff)}</b></div>`
}

// A click pins the profile (the drawer draws it) and, like a profiler's section,
// moves the map to that profile's time and the model level nearest the click.
function onPick(profile: number, add: boolean, at: { layer: SectionLayer, col: number, depth: number | null }) {
  mainStore.pinGliderProfile(profile, add)
  const sv = mainStore.selected_variable
  const meta = mainStore.variables.find(v => v.source === sv.source && v.var === sv.var)
  const levels = meta?.depths?.filter(d => d >= 0) ?? []
  const level = at.depth != null && levels.length ? levels[nearestLevelIdx(at.depth, levels)]! : null
  const time = sourceOf(at.layer).time[at.col]
  mainStore.updateSelectedVariable({
    ...(level != null ? { depth: formatDepthLabel(level), depth_nc: level } : {}),
    ...(time ? { dt: moment.utc(binInstant(new Date(time), mainStore.exploreBinMode, meta?.dts)) } : {}),
  })
}

// The column under the cursor, previewed in the profile drawer from the
// section's own (averaged) values: no request, so it keeps up with the mouse.
function onHover(cell: { layer: SectionLayer, col: number } | null) {
  if (!cell) { mainStore.setGliderHover(null); return }
  const s = sourceOf(cell.layer)
  const p0 = s.profiles[cell.col]!, p1 = s.profileEnd[cell.col]!
  mainStore.setGliderHover({
    label: `${fmtDate(s.time[cell.col]!, true)} UTC · ${p1 > p0 ? `profiles ${p0}–${p1}` : `profile ${p0}`}`,
    lon: s.lon[cell.col]!,
    lat: s.lat[cell.col]!,
    depths: cell.layer.depths,
    // The observation, whichever comparison panel is hovered.
    values: origin.get(cell.layer)!.set.obs.values.map(row => row[cell.col] ?? null),
    time: s.time[cell.col]!,
    profiles: [p0, p1],
    rowStep: s.depths.length > 1 ? s.depths[1]! - s.depths[0]! : 1,
  })
}
onBeforeUnmount(() => mainStore.setGliderHover(null))

const contextItems = computed<ContextItem[]>(() => {
  const g = glider.value
  if (!g) return []
  const s = detailSection.value ?? section.value
  const step = s && s.depths.length > 1 ? Math.round(s.depths[1]! - s.depths[0]!) : 1
  const averaged = s && (s.perColumn > 1 || step > 1)
  return [
    { label: 'Field', value: variableLabel(varId.value) },
    { label: g.kind === 'argo' ? 'Argo' : 'Glider', value: `${name.value} · ${g.profiles} profiles · ${Math.round(g.distanceKm)} km` },
    ...(rangeLabel.value ? [{ label: 'Range', value: rangeLabel.value }] : []),
    ...(averaged ? [{ label: 'Cell', value: `${s!.perColumn} profile${s!.perColumn > 1 ? 's' : ''} × ${step} m, averaged`, tone: 'muted' as const }] : []),
    { label: 'Data', value: g.kind === 'argo' ? "Argo QC'd, adjusted where available" : `${g.provider} ${isRealtime(g) ? 'real-time, unscreened' : 'delayed mode'}`, tone: 'muted' },
    ...(props.compare && s?.model ? [{ label: 'Model', value: `${sourceLabel()} · nearest output, else daily mean` }] : []),
  ]
})

// ── COMPARISON ───────────────────────────────────────────────────────────────
// The panels' shared depth zoom; back to the whole column for another deployment.
const depthWindow = ref<[number, number] | null>(null)
watch(() => glider.value?.id, () => { depthWindow.value = null })
const obsLabel = computed(() => (glider.value?.kind === 'argo' ? 'Float' : 'Glider'))
const fmtVal = (v: number) => formatDisplayValue(varId.value, v, { unit: true })
const axisName = (who: string) => { const u = displayUnit(varId.value); return u ? `${who} (${u})` : who }

const depthBottom = computed(() => {
  const d = section.value?.depths ?? [1]
  return d[d.length - 1]! + (d.length > 1 ? (d[1]! - d[0]!) / 2 : 0.5)
})

/** ± the difference scale's reach over the whole deployment, so zooming doesn't rescale it. */
const diffRange = computed(() => residualReach(overviewSet.value?.diff?.values ?? []))
const diffRgb = computed(() => residualRgb(diffRange.value))

const comparePanels = computed(() => {
  const ov = overviewSet.value, dt = detailSet.value
  const obsName = glider.value?.kind === 'argo' ? 'Argo float' : 'Glider'
  return [
    { key: 'model', label: `Model · ${sourceLabel()}`, overview: ov?.model, detail: dt?.model ?? null, rgbFn: rgbFn.value },
    { key: 'obs', label: obsName, overview: ov?.obs, detail: dt?.obs ?? null, rgbFn: rgbFn.value },
    { key: 'diff', label: `Model − ${obsName.toLowerCase()}`, overview: ov?.diff, detail: dt?.diff ?? null, rgbFn: diffRgb.value },
  ]
})

/** The finest layer set and its columns inside the zoom window: what the stats and the CSV cover. */
const windowCells = computed(() => {
  const set = detailSet.value ?? overviewSet.value
  if (!set || !section.value) return null
  const [r0, r1] = mainStore.gliderRange ?? section.value.extent
  const cols = set.obs.profiles.map((_, c) => c).filter(c => set.obs.profileEnd[c]! >= r0 && set.obs.profiles[c]! <= r1)
  return { set, cols }
})

const stats = computed(() => {
  const w = windowCells.value
  return w?.set.model ? residualStats(w.set.obs.depths, w.set.model.values, w.set.obs.values, w.cols) : null
})

// One file of the window: time and place per column, then each depth row; the model and difference only in Comparison.
const csv = useCsvExport()
if (csv) csv.register((): CsvDataset[] => {
  const w = windowCells.value
  if (!w || (props.compare && (!props.active || !w.set.model))) return []
  const m = props.compare ? w.set.model : null
  const s = origin.get(w.set.obs)!.s
  const rows: Record<string, unknown>[] = []
  for (const c of w.cols) {
    const t = csvTimestamp(s.time[c]!)
    w.set.obs.depths.forEach((depth, r) => {
      const o = w.set.obs.values[r]![c] ?? null, mv = m?.values[r]![c] ?? null
      if (o == null && mv == null) return
      rows.push({ time: t, latitude: s.lat[c], longitude: s.lon[c], profiles: `${s.profiles[c]}-${s.profileEnd[c]}`, depth, obs: o, model: mv, difference: o != null && mv != null ? mv - o : null })
    })
  }
  if (!rows.length) return []
  const u = displayUnit(varId.value) || null
  const t0 = csvTimestamp(s.time[w.cols[0]!]!), t1 = csvTimestamp(s.time[w.cols[w.cols.length - 1]!]!)
  const averaging = `each column averages its profiles onto ${Math.round(s.depths[1]! - s.depths[0]!)} m rows`
  return [{
    label: m ? `${sourceLabel()} vs ${obsLabel.value.toLowerCase()} section` : `${obsLabel.value} section`,
    slug: m ? 'comparison-glider-section' : 'glider-section',
    filename: m
      ? csvFilename(['comparison-section', varId.value, name.value, sourceLabel(), t0.slice(0, 10), t1.slice(0, 10)])
      : csvFilename(['section', varId.value, name.value, t0.slice(0, 10), t1.slice(0, 10)]),
    columns: [
      { header: 'time', accessorKey: 'time' },
      { header: 'latitude', accessorKey: 'latitude' },
      { header: 'longitude', accessorKey: 'longitude' },
      { header: 'profiles', accessorKey: 'profiles' },
      { header: 'depth', unit: 'm', accessorKey: 'depth' },
      { header: obsLabel.value.toLowerCase(), unit: u, accessorKey: 'obs' },
      ...(m ? [
        { header: csvModelColumn(sourceLabel()), unit: u, accessorKey: 'model' },
        { header: `model_minus_${obsLabel.value.toLowerCase()}`, unit: u, accessorKey: 'difference' },
      ] : []),
    ],
    rows,
    meta: csvMeta(null, [
      ['source', m ? `${sourceLabel()} model vs ${name.value}` : name.value],
      ...(m ? modelCitations(mainStore.selected_variable.source).map((c): [string, string] => ['citation', c]) : []),
      ['variable', variableLabel(varId.value)],
      ['time_range', `${t0} .. ${t1}`],
      ['time', 'time and position of the middle profile in each column'],
      ['note', m ? `${averaging}; the model is the nearest grid cell at the nearest output (else that day's mean), interpolated between its levels` : averaging],
    ]),
  }]
})
</script>

<style scoped>
.hm-slot {
  flex: 1 1 auto;
  min-height: 120px;
  position: relative;
}

/* Stacked comparison panels: the last also holds the x axis and slider (38 px
   more than the others' bottom inset), so the three plots come out equal. */
.cmp-slot { flex: 1 1 0; min-height: 70px; position: relative; }
.cmp-slot.cmp-last { flex-basis: 38px; }

</style>
