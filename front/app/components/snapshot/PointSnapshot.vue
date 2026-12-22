<template>
  <!-- The map's model controls, then every variable the app knows at the
       clicked point at once, model and sensor, at the map's time and depth, so
       comparing pH and temperature doesn't mean switching fields. Clicking a
       card picks the app's variable: the map's field and every chart's. Those
       the selected model lacks follow, marked "No model". A selected glider,
       float or cast replaces the point: its last profile, the one pinned, or
       the section cell under the cursor. -->
  <aside class="snap" :class="{ 'snap--loading': loading && !mainStore.gliderHover }" aria-label="Model and point snapshot">
    <ModelControls />

    <div class="snap__head oe-tnum">
      <span class="snap__title">{{ platform?.title ?? 'Point' }} · {{ timeLabel }}</span>
      <span class="snap__key"><i style="background: var(--oe-model)" />Model {{ modelDepthLabel }}</span>
      <span v-if="sensorName" class="snap__key"><i style="background: var(--oe-sensor)" />{{ sensorName }} {{ sensorDepthLabel }}</span>
    </div>

    <div v-if="error" class="snap__note">{{ error }}</div>
    <div v-else-if="outsideDomain" class="snap__note">Outside the model domain: {{ platform ? 'observed' : 'sensor' }} values only.</div>

    <div class="snap__cards">
      <SnapshotCard
        v-for="c in cards"
        :key="c.varId"
        v-bind="c.props"
        @select="select(c.varId)"
      />
    </div>
  </aside>
</template>

<script setup lang="ts">
import { computed, ref, watch, onBeforeUnmount } from 'vue'
import axios from 'axios'
import moment from 'moment'
import { useMainStore, formatDepthLabel } from '../../stores/main'
import { fetchPointSnapshot, type PointSnapshot } from '~~/composables/usePointSnapshot'
import { useVariableRegistry } from '~~/composables/useVariableRegistry'
import { useObsVariable } from '~~/composables/useObsVariable'
import { useModelSource } from '~~/composables/useModelSource'
import { depth2txt } from '~~/composables/useSensorFormat'
import { trackEvent } from '~~/composables/useAnalytics'
import { mapBinDt } from '~~/composables/useModelRasterLayer'
import { utc2pst } from '~~/composables/useUTC2PST'
import SnapshotCard from './SnapshotCard.vue'
import ModelControls from './ModelControls.vue'

const mainStore = useMainStore()
const { toDisplayValue, formatDisplayValue } = useVariableRegistry()
const { nameOf, unitOf, show, fmt } = useObsVariable()
const { sourceLabel } = useModelSource()

const data = ref<PointSnapshot | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)

const point = computed(() => mainStore.lastClickedMapPoint)
const selectedSensor = computed(() => mainStore.selectedSensor?.id
  ? mainStore.sensors.find(s => s.id === mainStore.selectedSensor!.id) ?? null
  : null)

// The map's bin: the instant, day or month the map shows.
const dt = computed(() => mapBinDt(mainStore.exploreBinMode, mainStore.selected_variable.dt))

/** The glider, float or cast on show, and which of its readings to read. */
const platform = computed(() => {
  const mapDepth = mainStore.selected_variable.depth_nc ?? 0
  if (mainStore.obsOnShow === 'cast') {
    const c = mainStore.casts.find(x => x.id === mainStore.selectedCastId)
    if (!c) return null
    return { title: 'Cast', name: c.kind === 'bottle' ? 'Bottle' : 'CTD', variables: c.variables, at: { castId: c.id, lat: c.lat, lon: c.lon, depth: mapDepth, dt: snapDt(c.time) } }
  }
  const g = mainStore.obsOnShow === 'glider' ? mainStore.gliders.find(x => x.id === mainStore.selectedGliderId) : null
  if (!g) return null
  const base = { name: g.kind === 'argo' ? `Float ${g.glider}` : g.id, variables: g.variables }
  const hover = mainStore.gliderHover, hoverDepth = mainStore.gliderHoverDepth
  if (hover) {
    return { ...base, title: 'Under the cursor', at: {
      gliderId: g.id, profiles: hover.profiles, lat: hover.lat, lon: hover.lon, dt: snapDt(hover.time),
      depth: hoverDepth ?? mapDepth, depthSpan: hoverDepth == null ? null : hover.rowStep,
    } }
  }
  const pin = mainStore.gliderPins[mainStore.gliderPins.length - 1]
  if (pin?.fix) {
    return { ...base, title: `Profile ${pin.profile}`, at: {
      gliderId: g.id, profiles: [pin.profile, pin.profile] as [number, number], lat: pin.fix.lat, lon: pin.fix.lon, dt: snapDt(pin.fix.time), depth: mapDepth,
    } }
  }
  // Its last profile, or the last inside the observation period, where the map draws its marker.
  const end = g.track[g.track.length - 1]!
  return { ...base, title: 'Last profile', at: { gliderId: g.id, lat: end[1], lon: end[0], dt: snapDt(mainStore.gliderClips?.[g.id]?.end ?? end[2] * 1000), depth: mapDepth } }
})
const SNAP_DT = 'YYYY-MM-DDTHHmmss'
const snapDt = (t: string | number) => moment.utc(t).format(SNAP_DT)

const timeLabel = computed(() => {
  const p = platform.value
  if (p) {
    // The last profile's own time comes with its values.
    const last = 'gliderId' in p.at && !('profiles' in p.at) ? data.value?.dt : null
    const t = moment.utc(last ?? p.at.dt, SNAP_DT)
    // UTC as on the glider's chart; the cast's drawer is in local time.
    return 'castId' in p.at ? utc2pst(t) : `${t.format('MMM D, YYYY, HH:mm')} UTC`
  }
  const d = mainStore.selected_variable.dt
  if (!d) return ''
  if (mainStore.exploreBinMode === 'daily') return `${d.format('D MMM YYYY')} daily mean`
  if (mainStore.exploreBinMode === 'monthly') return `${d.format('MMM YYYY')} monthly mean`
  return utc2pst(d)
})

const params = computed(() => {
  const sv = mainStore.selected_variable
  if (mainStore.obsOnShow) return platform.value && { source: sv.source, ...platform.value.at }
  if (!point.value || sv.depth_nc == null || !dt.value) return null
  return {
    source: sv.source,
    lat: point.value.lat,
    lon: point.value.lng,
    depth: sv.depth_nc,
    dt: dt.value,
    sensorId: selectedSensor.value?.id ?? null,
    sensorDepth: selectedSensor.value?.depth ?? null,
  }
})

let timer: ReturnType<typeof setTimeout> | null = null
let controller: AbortController | null = null

async function load() {
  const p = params.value
  if (!p) { data.value = null; return }
  controller?.abort()
  controller = new AbortController()
  loading.value = true
  try {
    data.value = await fetchPointSnapshot(p, controller.signal)
    error.value = null
  } catch (e: unknown) {
    if (axios.isCancel(e)) return
    error.value = "Couldn't load the snapshot for this point."
  } finally {
    loading.value = false
  }
}

watch(params, () => {
  if (timer) clearTimeout(timer)
  // Under the cursor the boxes keep up with the mouse.
  timer = setTimeout(load, mainStore.gliderHover ? 80 : 400)
}, { immediate: true, deep: true })

onBeforeUnmount(() => { if (timer) clearTimeout(timer); controller?.abort() })

const outsideDomain = computed(() => !!data.value?.modelError)

const modelDepthLabel = computed(() => {
  const d = data.value?.model?.depth ?? (platform.value && data.value?.sensor?.depth) ?? mainStore.selected_variable.depth_nc
  return d == null ? '' : d === -1 ? 'bottom' : `${formatDepthLabel(d)} m`
})

const sensorName = computed(() => platform.value?.name ?? selectedSensor.value?.name ?? '')
const sensorDepthLabel = computed(() => {
  if (platform.value) return data.value?.sensor?.depth != null ? `${formatDepthLabel(data.value.sensor.depth)} m` : ''
  const s = selectedSensor.value
  if (!s) return ''
  // A profiler is read at the model's level; say so rather than "variable depth".
  if (s.depth == null || s.depth < 0) return data.value?.sensor?.depth != null ? `${formatDepthLabel(data.value.sensor.depth)} m` : 'profiler'
  return depth2txt(s)
})

// The model's variables first, in the API's fixed order (which follows
// variable_config.yml), then every other registry variable in registry order.
const modelIds = computed(() => {
  const fromModel = data.value?.model ? Object.keys(data.value.model.values) : []
  if (fromModel.length) return fromModel
  return mainStore.variables.filter(v => v.source === mainStore.selected_variable.source).map(v => v.var)
})
const varIds = computed(() => {
  const inModel = new Set(modelIds.value)
  return [...modelIds.value, ...Object.keys(mainStore.variableRegistry).filter(v => !inModel.has(v))]
})

const cards = computed(() => varIds.value.map(varId => {
  const vars = data.value?.sensor?.variables
  // A deployment can measure a variable without having it in this profile.
  const hasSensor = platform.value ? platform.value.variables.includes(varId) : !!vars && varId in vars
  const raw = vars?.[varId]
  const sensorValue = hasSensor && raw != null ? show(varId, raw) : null
  const modelled = modelIds.value.includes(varId)

  return {
    varId,
    props: {
      label: nameOf(varId),
      unit: unitOf(varId),
      active: mainStore.selected_variable.var === varId,
      modelled,
      noModelTitle: mainStore.variableRegistry[varId]?.modelled
        ? `Not in ${sourceLabel(mainStore.selected_variable.source)}`
        : 'Observations only: no model has this variable',
      modelText: modelled ? formatDisplayValue(varId, toDisplayValue(varId, data.value?.model?.values[varId] ?? null)) : '',
      modelDepthLabel: modelDepthLabel.value,
      sensorSelected: !!platform.value || !!selectedSensor.value,
      hasSensor,
      sensorText: sensorValue == null ? '—' : fmt(varId, sensorValue, { unit: false }),
      sensorTitle: sensorValue == null
        ? `${sensorName.value}: no readings at ${timeLabel.value}`
        : `${sensorName.value}, ${timeLabel.value}`,
      noSensorTitle: platform.value ? `${sensorName.value} doesn't measure this` : "The selected sensor doesn't measure this",
    },
  }
}))

function select(varId: string) {
  if (varId === mainStore.selected_variable.var) return
  trackEvent('variable_changed', { variable: varId, source: mainStore.selected_variable.source })
  mainStore.selectVariable(varId)
}
</script>

<style scoped>
.snap {
  display: grid;
  grid-template-rows: auto auto auto 1fr;
  gap: 8px;
  min-height: 0;
  padding: 8px 10px 6px;
  border-left: 1px solid var(--ui-border);
  transition: opacity 0.2s;
}

.snap--loading {
  opacity: 0.7;
}

.snap__head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 2px 10px;
  font-size: 10.5px;
  color: var(--ui-text-muted);
}

.snap__title {
  color: var(--ui-text);
}

.snap__key {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  white-space: nowrap;
}

.snap__key i {
  width: 10px;
  height: 2px;
}

.snap__note {
  font-size: 11px;
  color: var(--ui-text-muted);
}

.snap__cards {
  display: grid;
  grid-template-columns: 1fr 1fr;
  grid-auto-rows: minmax(min-content, 1fr);
  gap: 4px;
  min-height: 0;
  overflow-y: auto;
}
</style>
