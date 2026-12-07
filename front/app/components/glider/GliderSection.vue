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
      <UTooltip v-if="!compare" text="Show the seafloor around the track when the map is tilted">
        <UButton
size="xs" variant="outline" color="neutral" :class="mainStore.showSeafloor ? 'oe-on' : ''"
        :aria-pressed="mainStore.showSeafloor"
        @click="mainStore.setShowSeafloor(!mainStore.showSeafloor)">Seafloor</UButton>
      </UTooltip>
      <UTooltip v-if="mainStore.gliderRange" text="Zoom back out to the whole deployment">
        <UButton size="xs" variant="ghost" color="neutral" icon="i-mdi-arrow-expand-horizontal" @click="mainStore.setGliderRange(null)">Whole track</UButton>
      </UTooltip>
      <UIcon v-if="loading" name="i-mdi-loading" class="animate-spin size-[14px] text-primary" />
      <div class="grow" />
      <span v-if="glider" class="range-label oe-tnum">{{ name }} · {{ rangeLabel }}</span>
      <slot name="actions" />
    </div>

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
      <ChartContextBar :items="contextItems" />
      <UAlert
        v-if="section && !section.model" color="info" variant="subtle" icon="i-mdi-map-marker-off-outline" class="mb-2 shrink-0"
        :title="`No ${sourceLabel()} model to compare`"
        :description="section.modelError?.message ?? undefined" />
      <div v-else-if="overview" class="flex grow min-h-0" style="gap:12px;">
        <div class="flex flex-col grow min-w-0" style="gap:4px;">
          <div v-for="p in comparePanels" :key="p.key" class="cmp-slot" :class="{ 'cmp-last': p.key === 'diff' }">
            <GliderSectionChart
              :key="glider!.id" :label="p.label"
              :overview="p.overview!" :detail="p.detail" :extent="section!.extent" :range="mainStore.gliderRange"
              :rgb-fn="p.rgbFn" :x-label="xLabel" :tooltip-formatter="cellTooltip" :marks="mainStore.gliderPins"
              :x-axis="p.key === 'diff'" :depth-window="depthWindow"
              @depth="depthWindow = $event" @range="mainStore.setGliderRange($event)" @pick="(pr, add) => mainStore.pinGliderProfile(pr, add)" @hover="onHover" />
          </div>
        </div>
        <aside class="cmp-side">
          <div class="text-xs font-semibold">Bias by depth</div>
          <div v-if="stats" class="cmp-stats oe-tnum">
            bias {{ fmtVal(stats.bias) }} · r {{ stats.r.toFixed(2) }}<br>
            RMSE {{ fmtVal(stats.rmse) }} · n {{ stats.n.toLocaleString() }}
          </div>
          <div v-else class="text-xs text-muted">No cells where both have a value in this window.</div>
          <div class="cmp-legend oe-tnum" aria-label="Difference colour scale">
            <span class="cmp-ramp" :style="{ background: rampCss }" />
            <span class="flex justify-between"><span>{{ fmtVal(-diffRange) }}</span><span>0</span><span>{{ fmtVal(diffRange) }}</span></span>
          </div>
          <div class="grow min-h-[120px]">
            <GliderBiasProfile v-if="stats" :rows="stats.rows" :bottom="depthBottom" :format="fmtVal" :window="depthWindow" />
          </div>
        </aside>
      </div>
    </template>

    <template v-else>
      <ChartContextBar :items="contextItems" />
      <div class="hm-slot">
        <GliderSectionChart
v-if="overview" :key="glider!.id" :label="`${glider!.kind === 'argo' ? 'ARGO FLOAT' : 'GLIDER'} · ${xAxis === 'time' ? 'BY TIME' : 'ALONG TRACK'}`"
          :overview="overview" :detail="detail" :extent="section!.extent" :range="mainStore.gliderRange"
          :rgb-fn="rgbFn" :x-label="xLabel" :tooltip-formatter="cellTooltip" :marks="mainStore.gliderPins"
          @range="mainStore.setGliderRange($event)" @pick="(p, add) => mainStore.pinGliderProfile(p, add)" @hover="onHover" />
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onBeforeUnmount } from 'vue'
import { useMainStore } from '~/stores/main'
import { useVariableRegistry } from '~~/composables/useVariableRegistry'
import { useFieldColorRamp, hexToRgb } from '~~/composables/useFieldColorRamp'
import { useModelSource } from '~~/composables/useModelSource'
import { csvFilename, csvMeta, csvTimestamp, useCsvExport, type CsvDataset } from '~~/composables/useCsvExport'
import { fetchGliderSection, sectionInPeriod, type GliderSectionResponse } from '~~/composables/useGliderSectionFetch'
import { chart as palette } from '@/config/palette'
import GliderSectionChart, { type SectionLayer } from './GliderSectionChart.vue'
import GliderBiasProfile, { type BiasRow } from './GliderBiasProfile.vue'
import ChartContextBar, { type ContextItem } from '../ChartContextBar.vue'
import SegmentedControl from '../ui/SegmentedControl.vue'

/**
 * One C-PROOF glider deployment or Argo float (its cycles as profiles) as a depth x profile section. The x-axis runs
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
const props = defineProps<{ compare?: boolean, active?: boolean }>()
const mainStore = useMainStore()
const { sourceLabel } = useModelSource()
const { variableLabel, toDisplayValue, formatDisplayValue, displayUnit } = useVariableRegistry()
const { rgbFn } = useFieldColorRamp()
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
    + `<div style="opacity:.7;margin-bottom:2px;">${s.lat[col]!.toFixed(3)}°N ${Math.abs(s.lon[col]!).toFixed(3)}°W &middot; ${s.distanceKm[col]!.toFixed(1)} km along track &middot; ${profiles}</div>`
  const { set } = origin.get(layer)!
  if (!props.compare || !set.model) return head + `<div>${variableLabel(varId.value)}: <b>${fmt(value)}</b></div>`
  const diff = set.diff!.values[row]?.[col]
  return head
    + `<div>${obsLabel.value}: <b>${fmt(set.obs.values[row]?.[col])}</b></div>`
    + `<div>${sourceLabel()}: <b>${fmt(set.model.values[row]?.[col])}</b></div>`
    + `<div>Model − ${obsLabel.value.toLowerCase()}: <b>${diff == null ? '—' : fmtVal(diff)}</b></div>`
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
    ...(averaged ? [{ label: 'Cell', value: `${s!.perColumn} profile${s!.perColumn > 1 ? 's' : ''} × ${step} m, averaged`, tone: 'muted' as const }] : []),
    { label: 'Data', value: g.kind === 'argo' ? "Argo QC'd, adjusted where available" : g.variant === 'grid' ? 'C-PROOF real-time, unscreened' : 'C-PROOF delayed mode', tone: 'muted' },
    ...(props.compare && s?.model ? [{ label: 'Model', value: `${sourceLabel()} · nearest output, else daily mean` }] : []),
  ]
})

// ── COMPARISON ───────────────────────────────────────────────────────────────
// The panels' shared depth zoom; back to the whole column for another deployment.
const depthWindow = ref<[number, number] | null>(null)
watch(() => glider.value?.id, () => { depthWindow.value = null })
const obsLabel = computed(() => (glider.value?.kind === 'argo' ? 'Float' : 'Glider'))
const fmtVal = (v: number) => formatDisplayValue(varId.value, v, { unit: true })

const depthBottom = computed(() => {
  const d = section.value?.depths ?? [1]
  return d[d.length - 1]! + (d.length > 1 ? (d[1]! - d[0]!) / 2 : 0.5)
})

/** ± the difference scale's reach: the 95th percentile of |model − obs| over the deployment, rounded up. */
const diffRange = computed(() => {
  const abs = (overviewSet.value?.diff?.values ?? []).flat().filter((v): v is number => v != null).map(Math.abs).sort((a, b) => a - b)
  const p95 = abs[Math.floor(abs.length * 0.95)] ?? 0
  if (!(p95 > 0)) return 1
  const mag = 10 ** Math.floor(Math.log10(p95))
  return Math.ceil(p95 / mag) * mag
})
const RAMP = palette.residualRamp.map(hexToRgb)
const diffRgb = computed(() => {
  const R = diffRange.value
  return (v: number): number[] => {
    const t = Math.max(0, Math.min(1, (v + R) / (2 * R))) * (RAMP.length - 1)
    const i = Math.min(Math.floor(t), RAMP.length - 2), f = t - i
    return RAMP[i]!.map((a, k) => a + (RAMP[i + 1]![k]! - a) * f)
  }
})
const rampCss = `linear-gradient(to right, ${palette.residualRamp.join(', ')})`

const comparePanels = computed(() => {
  const ov = overviewSet.value, dt = detailSet.value
  const obsName = glider.value?.kind === 'argo' ? 'ARGO FLOAT' : 'GLIDER'
  return [
    { key: 'model', label: `MODEL · ${sourceLabel().toUpperCase()}`, overview: ov?.model, detail: dt?.model ?? null, rgbFn: rgbFn.value },
    { key: 'obs', label: obsName, overview: ov?.obs, detail: dt?.obs ?? null, rgbFn: rgbFn.value },
    { key: 'diff', label: `MODEL − ${obsName}`, overview: ov?.diff, detail: dt?.diff ?? null, rgbFn: diffRgb.value },
  ]
})

/** The finest layer set and its columns inside the zoom window: what the stats and the CSV cover. */
const windowCells = computed(() => {
  const set = detailSet.value ?? overviewSet.value
  if (!set?.model || !section.value) return null
  const [r0, r1] = mainStore.gliderRange ?? section.value.extent
  const cols = set.obs.profiles.map((_, c) => c).filter(c => set.obs.profileEnd[c]! >= r0 && set.obs.profiles[c]! <= r1)
  return { set, cols }
})

const stats = computed(() => {
  const w = windowCells.value
  if (!w) return null
  const { obs, model } = w.set
  let n = 0, sd = 0, sdd = 0, so = 0, sm = 0, soo = 0, smm = 0, som = 0
  const rows: BiasRow[] = []
  obs.depths.forEach((depth, r) => {
    let rn = 0, rs = 0, rss = 0
    for (const c of w.cols) {
      const o = obs.values[r]![c], m = model!.values[r]![c]
      if (o == null || m == null) continue
      const d = m - o
      rn++; rs += d; rss += d * d
      so += o; sm += m; soo += o * o; smm += m * m; som += o * m
    }
    n += rn; sd += rs; sdd += rss
    // Rows with a handful of cells would wiggle on noise alone.
    if (rn >= 3) rows.push({ depth, mean: rs / rn, sd: Math.sqrt(Math.max(0, rss / rn - (rs / rn) ** 2)) })
  })
  if (!n) return null
  const cov = som / n - (so / n) * (sm / n)
  const r = cov / Math.sqrt((soo / n - (so / n) ** 2) * (smm / n - (sm / n) ** 2))
  return { n, bias: sd / n, rmse: Math.sqrt(sdd / n), r: Number.isFinite(r) ? r : NaN, rows }
})

// One file of the matched window: time and place per column, then each depth row.
const csv = useCsvExport()
if (csv) csv.register((): CsvDataset[] => {
  const w = windowCells.value
  if (!props.compare || !props.active || !w) return []
  const s = origin.get(w.set.obs)!.s
  const rows: Record<string, unknown>[] = []
  for (const c of w.cols) {
    const t = csvTimestamp(s.time[c]!)
    w.set.obs.depths.forEach((depth, r) => {
      const o = w.set.obs.values[r]![c] ?? null, m = w.set.model!.values[r]![c] ?? null
      if (o == null && m == null) return
      rows.push({ time: t, latitude: s.lat[c], longitude: s.lon[c], profiles: `${s.profiles[c]}-${s.profileEnd[c]}`, depth, obs: o, model: m, difference: o != null && m != null ? m - o : null })
    })
  }
  if (!rows.length) return []
  const u = displayUnit(varId.value) || null
  const t0 = csvTimestamp(s.time[w.cols[0]!]!), t1 = csvTimestamp(s.time[w.cols[w.cols.length - 1]!]!)
  return [{
    label: `${sourceLabel()} vs ${obsLabel.value.toLowerCase()} section`,
    slug: 'comparison-glider-section',
    filename: csvFilename(['comparison-section', varId.value, name.value, sourceLabel(), t0.slice(0, 10), t1.slice(0, 10)]),
    columns: [
      { header: 'time', accessorKey: 'time' },
      { header: 'latitude', accessorKey: 'latitude' },
      { header: 'longitude', accessorKey: 'longitude' },
      { header: 'profiles', accessorKey: 'profiles' },
      { header: 'depth_m', accessorKey: 'depth' },
      { header: obsLabel.value.toLowerCase(), unit: u, accessorKey: 'obs' },
      { header: 'model', unit: u, accessorKey: 'model' },
      { header: 'difference', unit: u, accessorKey: 'difference' },
    ],
    rows,
    meta: csvMeta(null, [
      ['source', `${sourceLabel()} model vs ${name.value}`],
      ['variable', variableLabel(varId.value)],
      ['time_range', `${t0} .. ${t1}`],
      ['note', `each column averages its profiles onto ${Math.round(s.depths[1]! - s.depths[0]!)} m rows; the model is the nearest grid cell at the nearest output (else that day's mean), interpolated between its levels`],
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

.cmp-side {
  width: 220px; flex-shrink: 0; display: flex; flex-direction: column; gap: 6px;
  border-left: 1px solid var(--ui-border); padding-left: 12px;
}
.cmp-stats { font-family: var(--font-mono); font-size: 11px; line-height: 1.5; }
.cmp-legend { display: flex; flex-direction: column; gap: 2px; font-size: 10px; color: var(--ui-text-muted); }
.cmp-ramp { height: 6px; border-radius: 1px; }

.range-label {
  font-size: 11px;
  color: var(--ui-text-muted);
}
</style>
