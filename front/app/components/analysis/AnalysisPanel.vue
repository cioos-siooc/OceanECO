<template>
  <div class="flex flex-col h-full p-3" style="overflow:hidden;">
    <div class="flex items-center mb-2 shrink-0" style="gap:8px; flex-wrap:wrap;">
      <!-- The target follows the map: a sensor pick switches to it, a water
           click back to the model point. The toggle reads the model at a
           sensor's selection instead. -->
      <SegmentedControl v-model="sourceModel" :items="sourceItems" size="xs" aria-label="Analysis source" />
      <SegmentedControl v-model="activeTab" :items="tabItems" size="xs" aria-label="Analysis" />
      <SegmentedControl v-model="selectedSeason" :items="seasonItems" size="xs" aria-label="Season" />
      <div class="grow" />
      <DownloadButton :datasets="csvDatasets" size="xs" class="shrink-0" />
    </div>

    <ChartContextBar :items="contextItems">
      <template #point>
        <CoordinateEntry :points="mainStore.lastClickedMapPoint ? [mainStore.lastClickedMapPoint] : null" @apply="goToPoint">
          <UTooltip text="Go to coordinates">
            <button type="button" class="ctx-edit"><UIcon name="i-mdi-crosshairs-gps" class="ctx-edit-icon" />{{ contextLabel || 'Enter coordinates' }}</button>
          </UTooltip>
        </CoordinateEntry>
      </template>
    </ChartContextBar>

    <div class="grow" style="min-height:0; overflow:hidden;">
      <!-- Overview keeps its own fetch and chart; the deep-dive tabs share one
           series fetched here. v-show so switching tabs never refetches. -->
      <div v-show="activeTab === 'builder'" style="height:100%;">
        <AnalysisBuilder :active="active && activeTab === 'builder'" :source="source" :season="selectedSeason" />
      </div>

      <div v-if="activeTab !== 'builder'" class="h-full flex flex-col" style="overflow:hidden;">
        <UAlert v-if="primaryError" color="error" variant="subtle" class="m-4" :description="primaryError" />

        <div
v-else-if="!location || !variable || depth == null"
          class="grow flex flex-col items-center justify-center text-center px-6" style="min-height:0;">
          <UIcon name="i-mdi-poll" class="size-[56px] text-gray-500" />
          <div class="text-gray-500 mt-2">
            {{ source === 'sensor' ? 'Select a sensor and a depth first.' : 'Click a point on the map, or select a sensor.' }}
          </div>
        </div>

        <div
v-else-if="primaryLoading && !primarySeries.length"
          class="grow flex items-center justify-center" style="min-height:0;">
          <UIcon name="i-mdi-loading" class="animate-spin size-[40px] text-primary" />
        </div>

        <div v-else class="grow" style="min-height:0;">
          <ExtremeEvents
v-if="activeTab === 'extremes'" :series="primarySeries" :season="selectedSeason" :variable="variable"
            :depth="depth" :location="location" :fetch-series="fetchSeriesFor" :variables="variableChoices" />
          <Trend v-else-if="activeTab === 'trend'" :series="primarySeries" :season="selectedSeason" :variable="variable" />
          <Climatology v-else-if="activeTab === 'climatology'" :series="primarySeries" :season="selectedSeason" :variable="variable" />
          <Correlation
v-else-if="activeTab === 'correlation'"
            :primary-series="primarySeries" :primary-variable="variable" :season="selectedSeason"
            :depth="depth" :location="location" :year-range="yearRange" :fetch-series="fetchSeriesFor"
            :variables="variableChoices" />
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import { useMainStore } from '../../stores/main'
import { useModelSource } from '~~/composables/useModelSource'
import { fetchAnalysisSeries, type SeriesPoint, type AnalysisLocation } from '~~/composables/useAnalysisFetch'
import { fetchSensorAnalysisSeries } from '~~/composables/useSensorAnalysisFetch'
import { useVariableRegistry } from '~~/composables/useVariableRegistry'
import { csvBinMeta, csvMeta, provideCsvExport, type CsvContext, type CsvDataset } from '~~/composables/useCsvExport'
import { modelCitations } from '@/config/citations'
import { sensorSourceUrl } from '~~/composables/useSensorDownloadLinks'
import DownloadButton from '../ui/DownloadButton.vue'
import AnalysisBuilder from './AnalysisBuilder.vue'
import ExtremeEvents from './ExtremeEvents.vue'
import Trend from './Trend.vue'
import Climatology from './Climatology.vue'
import Correlation from './Correlation.vue'
import SegmentedControl from '../ui/SegmentedControl.vue'
import CoordinateEntry from '../ui/CoordinateEntry.vue'
import type { LatLng } from '~/utils/coords'
import { fmtCoord, fmtDepth } from '~/utils/format'
import ChartContextBar, { type ContextItem } from '../ChartContextBar.vue'
const seasonItems = [{ value: 'full_year', label: 'All', title: 'All months' }, { value: 'mam', label: 'MAM', title: 'Spring: March, April, May' }, { value: 'jja', label: 'JJA', title: 'Summer: June, July, August' }, { value: 'son', label: 'SON', title: 'Autumn: September, October, November' }, { value: 'djf', label: 'DJF', title: 'Winter: December, January, February' }]
// Trend and Anomaly need a multi-year record, which a model like LiveOcean
// (archive from mid-2025) doesn't have; a sensor's own series still can.
const shortRecord = computed(() => source.value === 'model' && !(hasCapability('trend') && hasCapability('climatology')))
const SHORT_RECORD_TITLE = 'Needs a multi-year record; this model\'s archive is too short'
const tabItems = computed(() => [
  { value: 'builder', label: 'Overview' },
  { value: 'extremes', label: 'Extremes', title: 'Extreme and compound events' },
  { value: 'trend', label: 'Trend', disabled: shortRecord.value, title: shortRecord.value ? SHORT_RECORD_TITLE : undefined },
  { value: 'climatology', label: 'Anomaly', disabled: shortRecord.value, title: shortRecord.value ? SHORT_RECORD_TITLE : 'Climatology anomaly' },
  { value: 'correlation', label: 'Correlation' },
])

/**
 * Analysis pane — a footer pane beside the map, so picking another point or
 * sensor retargets it in place (it used to be a fullscreen modal that had to be
 * closed for every new pick). Its tabs are lenses over one series.
 */

const props = defineProps<{ active?: boolean }>()

const mainStore = useMainStore()
const { sourceLabel: modelLabel, hasCapability, modelYearRange } = useModelSource()

const source = computed(() => mainStore.analysisSource)
const hasSensor = computed(() => !!mainStore.selectedSensor?.id)
const sensorInfo = computed(() => mainStore.sensors.find(s => s.id === mainStore.selectedSensor?.id) ?? null)

// A map pick replaces the target: selecting a sensor analyses it, a water
// click (which clears the sensor) the model point. Direct write, not
// setAnalysisSource: auto-firing paths aren't tracked.
watch(() => mainStore.selectedSensor?.id, (id) => { mainStore.analysisSource = id ? 'sensor' : 'model' })
// A variable the model lacks has only the sensor's series (index.vue shows the note without one).
watch(() => mainStore.unmodelled && hasSensor.value, (sensorOnly) => { if (sensorOnly) mainStore.analysisSource = 'sensor' }, { immediate: true })
const sourceItems = computed(() => [
  { value: 'model', label: 'Model', disabled: mainStore.unmodelled, title: mainStore.unmodelled ? `${modelLabel()} doesn't model ${varName.value}` : 'Model' },
  { value: 'sensor', label: 'Sensor', disabled: !hasSensor.value, title: hasSensor.value ? 'Sensor' : 'Select a sensor first' },
])
const sourceModel = computed<string>({
  get: () => source.value,
  set: (v) => mainStore.setAnalysisSource(v as 'model' | 'sensor'),
})

const variable = computed(() => mainStore.selected_variable.var)
const varName = computed(() => variable.value ? variableLabel(variable.value) : 'Variable')

// What can be added or compared: the sensor's own variables when analysing a
// sensor, every model variable otherwise.
const { variableLabel, variablesOf, displayUnit, modelVariables } = useVariableRegistry()
const variableChoices = computed(() => source.value === 'sensor' && sensorInfo.value
  ? variablesOf(sensorInfo.value.variables).map(id => ({ id, name: variableLabel(id) }))
  : modelVariables.value)

const isVariableDepth = computed(() => sensorInfo.value?.depth === -1)
const depth = computed(() => {
  if (source.value === 'sensor' && !isVariableDepth.value) return mainStore.selectedSensor?.depth ?? null
  return mainStore.selected_variable.depth_nc
})

const contextLabel = computed(() => {
  if (source.value === 'sensor') return sensorInfo.value?.name ?? ''
  const pt = mainStore.lastClickedMapPoint
  return pt ? fmtCoord(pt.lat, pt.lng) : ''
})

// One item per source, as in Explore: the depth is always the model's level or the sensor's own.
const contextItems = computed<ContextItem[]>(() => {
  const d = depth.value
  const depthStr = d == null ? '' : d === -1 ? (source.value === 'sensor' ? 'profiler' : 'bottom') : fmtDepth(d)
  const items: ContextItem[] = [{ label: 'Field', value: varName.value }]
  if (source.value === 'sensor') {
    items.push({ label: 'Sensor', value: [sensorInfo.value?.name ?? 'none selected', depthStr].filter(Boolean).join(' · '), tone: sensorInfo.value ? 'normal' : 'muted' })
  } else {
    items.push({ label: 'Model', value: [modelLabel(), depthStr].filter(Boolean).join(' · ') })
    items.push({ label: 'Point', value: contextLabel.value })
  }
  return items
})

// Same as Explore's typed point: it replaces any sensor, so the source falls back to model.
function goToPoint([p]: LatLng[]) {
  mainStore.setSelectedSensor(null)
  mainStore.selectGlider(null)
  mainStore.selectCast(null)
  mainStore.setLastClickedMapPoint(p!)
  mainStore.setMapCenter(p!)
}

const location = computed<AnalysisLocation | null>(() => {
  if (source.value === 'sensor') return sensorInfo.value ? { sensorId: sensorInfo.value.id } : null
  const pt = mainStore.lastClickedMapPoint
  return pt ? { lat: pt.lat, lon: pt.lng } : null
})

const currentYear = new Date().getFullYear()
const yearRange = computed<[number, number]>(() => {
  if (source.value !== 'sensor') return modelYearRange()
  const from = sensorInfo.value?.first_data_at ? parseInt(sensorInfo.value.first_data_at.slice(0, 4), 10) : currentYear
  const to = sensorInfo.value?.latest_data_at ? parseInt(sensorInfo.value.latest_data_at.slice(0, 4), 10) : currentYear
  return [from, to]
})

// Tab and season live on the store rather than in local refs so a share link
// can restore which analysis the sender was looking at — same reasoning that
// moved `exploreView`/`exploreBinMode` out of ExplorePanel.
type AnalysisTab = 'builder' | 'extremes' | 'trend' | 'climatology' | 'correlation'
const activeTab = computed<AnalysisTab>({
  get: () => mainStore.analysisTab as AnalysisTab,
  set: (t) => mainStore.setAnalysisTab(t),
})
const selectedSeason = computed<string>({
  get: () => mainStore.analysisSeason,
  set: (v) => mainStore.setAnalysisSeason(v),
})

// ── CSV EXPORT ──────────────────────────────────────────────────────────────
// The workspace owns the query (point/sensor, variable, depth, window) so it
// provides the context; each deep-dive tab registers the files it can produce
// and the single header button offers whatever the active tab registered.

/** '49.283N 123.121W' — hemisphere letters keep the sign out of filenames. */
function formatLatLon(lat: number, lon: number) {
  return `${Math.abs(lat).toFixed(3)}${lat >= 0 ? 'N' : 'S'} ${Math.abs(lon).toFixed(3)}${lon >= 0 ? 'E' : 'W'}`
}

const csvContext = computed<CsvContext | null>(() => {
  if (!variable.value || !location.value) return null
  const pt = mainStore.lastClickedMapPoint
  return {
    source: source.value,
    sourceLabel: source.value === 'sensor'
      ? `sensor — ${sensorInfo.value?.name ?? ''}`
      : `${modelLabel()} model`,
    sourceUrl: source.value === 'sensor' ? sensorSourceUrl(sensorInfo.value) : null,
    citation: source.value === 'sensor' ? undefined : modelCitations(mainStore.selected_variable.source),
    variable: variable.value,
    variableName: varName.value,
    unit: displayUnit(variable.value),
    depth: depth.value,
    locationLabel: source.value === 'sensor'
      ? (sensorInfo.value?.name ?? sensorInfo.value?.id ?? '')
      : (pt ? formatLatLon(pt.lat, pt.lng) : ''),
    // The sensor's own position when the series is a sensor's, the clicked
    // model point otherwise — the two rarely coincide exactly.
    latitude: source.value === 'sensor' ? sensorInfo.value?.latitude : pt?.lat,
    longitude: source.value === 'sensor' ? sensorInfo.value?.longitude : pt?.lng,
    timeRange: [`${yearRange.value[0]}-01-01`, `${yearRange.value[1]}-12-31`],
    season: selectedSeason.value,
  }
})

const csvExport = provideCsvExport(csvContext)
const csvDatasets = csvExport.datasets
// ── PRIMARY SERIES — fetched once per point/variable/depth, shared by the
// deep-dive tabs (the Overview tab runs its own, since it also varies by stat).
const primarySeries = ref<SeriesPoint[]>([])
const primaryLoading = ref(false)
const primaryError = ref<string | null>(null)
let primaryRequestId = 0

function fetchSeriesFor(variableId: string, depthVal: number, loc: AnalysisLocation): Promise<SeriesPoint[]> {
  if ('sensorId' in loc) {
    const [from, to] = [`${yearRange.value[0]}-01-01T000000`, `${yearRange.value[1]}-12-31T235959`]
    return fetchSensorAnalysisSeries(loc.sensorId, variableId, 'mean', depthVal, from, to,
      isVariableDepth.value ? mainStore.selected_variable.source : null)
  }
  return fetchAnalysisSeries({ variable: variableId, depth: depthVal, location: loc, yearRange: yearRange.value })
}

async function fetchPrimary() {
  if (!variable.value || depth.value == null || !location.value) return
  const requestId = ++primaryRequestId
  primaryLoading.value = true
  primaryError.value = null
  try {
    const data = await fetchSeriesFor(variable.value, depth.value, location.value)
    if (requestId !== primaryRequestId) return
    primarySeries.value = data
  } catch (err: any) {
    if (requestId !== primaryRequestId) return
    primaryError.value = err?.response?.data?.detail || err?.message || 'Failed to load data.'
  } finally {
    if (requestId === primaryRequestId) primaryLoading.value = false
  }
}

// Only fetch once a deep-dive tab is actually asked for — the Overview tab
// doesn't use this series, and most visits never leave it. mainStore.unitPreference
// is included so toggling the display unit re-fetches (a cheap cache hit — see
// useAnalysisFetch.ts/useSensorAnalysisFetch.ts) rather than every deep-dive tab
// showing stale numbers under the old unit.
watch(shortRecord, (short) => { if (short && (activeTab.value === 'trend' || activeTab.value === 'climatology')) activeTab.value = 'builder' }, { immediate: true })

watch([() => props.active, activeTab, location, variable, depth, () => mainStore.unitPreference[variable.value], () => mainStore.selected_variable.source], () => {
  if (props.active && activeTab.value !== 'builder') fetchPrimary()
})

// The series every deep-dive tab charts, offered from all of them — each tab
// then adds whatever it derives on top. Not on Overview: that tab runs its own
// fetch (it varies by stat too) and registers its own file.
csvExport.register((): CsvDataset[] => {
  if (activeTab.value === 'builder' || !primarySeries.value.length) return []
  const unit = displayUnit(variable.value)
  return [{
    label: 'Daily series',
    slug: 'daily-series',
    columns: [
      { header: 'time', accessorKey: 'time' },
      { header: 'value', unit, accessorKey: 'value' },
    ],
    rows: primarySeries.value as unknown as Record<string, unknown>[],
    meta: csvMeta(csvContext.value, csvBinMeta('daily')),
  }]
})

// Secondary variables (Extremes' added conditions / Correlation) call fetchSeriesFor
// directly — fetchAnalysisSeries/fetchSensorAnalysisSeries already dedupe and
// cache underneath (see composables/useRequestCache.ts), so no component-local
// cache is needed here.
</script>

