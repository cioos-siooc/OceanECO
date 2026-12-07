<template>
  <!-- The map's model controls, then every variable at the clicked point at
       once, model and sensor, at the map's time and depth, so comparing pH and temperature doesn't
       mean switching fields. Clicking a card is how the field is picked for
       the map and the charts. -->
  <aside class="snap" :class="{ 'snap--loading': loading }" aria-label="Model and point snapshot">
    <ModelControls />

    <div class="snap__head oe-tnum">
      <span class="snap__title">Point · {{ timeLabel }}</span>
      <span class="snap__key"><i style="background: var(--oe-model)" />Model {{ modelDepthLabel }}</span>
      <span v-if="sensorName" class="snap__key"><i style="background: var(--oe-sensor)" />{{ sensorName }} {{ sensorDepthLabel }}</span>
    </div>

    <div v-if="error" class="snap__note">{{ error }}</div>
    <div v-else-if="outsideDomain" class="snap__note">Outside the model domain: sensor values only.</div>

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
import { useMainStore, formatDepthLabel } from '../../stores/main'
import { fetchPointSnapshot, type PointSnapshot } from '~~/composables/usePointSnapshot'
import { useVariableRegistry } from '~~/composables/useVariableRegistry'
import { depth2txt } from '~~/composables/useSensorFormat'
import { trackEvent } from '~~/composables/useAnalytics'
import { mapBinDt } from '~~/composables/useModelRasterLayer'
import { utc2pst } from '~~/composables/useUTC2PST'
import SnapshotCard from './SnapshotCard.vue'
import ModelControls from './ModelControls.vue'

const mainStore = useMainStore()
const { variableLabel, displayUnit, toDisplayValue, formatDisplayValue } = useVariableRegistry()

const data = ref<PointSnapshot | null>(null)
const loading = ref(false)
const error = ref<string | null>(null)

const point = computed(() => mainStore.lastClickedMapPoint)
const selectedSensor = computed(() => mainStore.selectedSensor?.id
  ? mainStore.sensors.find(s => s.id === mainStore.selectedSensor!.id) ?? null
  : null)

// The map's bin: the instant, day or month the map shows.
const dt = computed(() => mapBinDt(mainStore.exploreBinMode, mainStore.selected_variable.dt))

const timeLabel = computed(() => {
  const d = mainStore.selected_variable.dt
  if (!d) return ''
  if (mainStore.exploreBinMode === 'daily') return `${d.format('D MMM YYYY')} daily mean`
  if (mainStore.exploreBinMode === 'monthly') return `${d.format('MMM YYYY')} monthly mean`
  return utc2pst(d)
})

const params = computed(() => {
  const sv = mainStore.selected_variable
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
  timer = setTimeout(load, 400)
}, { immediate: true, deep: true })

onBeforeUnmount(() => { if (timer) clearTimeout(timer); controller?.abort() })

const outsideDomain = computed(() => !!data.value?.modelError)

const modelDepthLabel = computed(() => {
  const d = data.value?.model?.depth ?? mainStore.selected_variable.depth_nc
  return d == null ? '' : d === -1 ? 'bottom' : `${formatDepthLabel(d)} m`
})

const sensorName = computed(() => selectedSensor.value?.name ?? '')
const sensorDepthLabel = computed(() => {
  const s = selectedSensor.value
  if (!s) return ''
  // A profiler is read at the model's level; say so rather than "variable depth".
  if (s.depth == null || s.depth < 0) return data.value?.sensor?.depth != null ? `${formatDepthLabel(data.value.sensor.depth)} m` : 'profiler'
  return depth2txt(s)
})

// Fixed order: the API's, which follows variable_config.yml.
const varIds = computed(() => {
  const fromModel = data.value?.model ? Object.keys(data.value.model.values) : []
  if (fromModel.length) return fromModel
  const fromConfig = mainStore.variables.filter(v => v.source === mainStore.selected_variable.source).map(v => v.var)
  return fromConfig
})

const cards = computed(() => varIds.value.map(varId => {
  const vars = data.value?.sensor?.variables
  const hasSensor = !!vars && varId in vars
  const sensorValue = hasSensor ? toDisplayValue(varId, vars[varId] ?? null) : null

  return {
    varId,
    props: {
      label: variableLabel(varId),
      unit: displayUnit(varId),
      active: mainStore.selected_variable.var === varId,
      modelText: formatDisplayValue(varId, toDisplayValue(varId, data.value?.model?.values[varId] ?? null)),
      modelDepthLabel: modelDepthLabel.value,
      sensorSelected: !!selectedSensor.value,
      hasSensor,
      sensorText: sensorValue == null ? '—' : formatDisplayValue(varId, sensorValue),
      sensorTitle: sensorValue == null
        ? `${sensorName.value}: no readings at ${timeLabel.value}`
        : `${sensorName.value}, ${timeLabel.value}`,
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
