<template>
  <UPopover v-model:open="open" arrow :content="{ side: 'bottom', align: 'start' }">
    <UTooltip :text="preset ? 'Swap, redraw or remove this area' : 'Move, resize, redraw or remove this area'">
      <button type="button" class="ctx-edit" @click="mainStore.focusObsArea(index)">
        <template v-if="preset"><UIcon name="i-mdi-vector-polygon" class="ctx-edit-icon" />{{ preset.name }}</template>
        <template v-else><UIcon name="i-mdi-circle-outline" class="ctx-edit-icon" />{{ fmtCoord(area.lat, area.lng) }} · {{ radiusLabel }} km</template>
      </button>
    </UTooltip>
    <template #content>
      <form class="area-entry" @submit.prevent="apply">
        <template v-if="preset">
          <div class="text-xs text-muted">{{ preset.name }}: observations inside its outline on the map.</div>
        </template>
        <template v-else>
          <label :for="centreId" class="text-xs text-muted">Centre: latitude, longitude</label>
          <UInput :id="centreId" v-model="text" placeholder="48.6512, -123.4021" class="w-full font-mono" autofocus />
          <label class="flex items-center gap-2 text-xs text-muted">
            Radius
            <UInputNumber invert-wheel-change
              v-model="radius" :min="0.1" :max="200" :step="1" :step-snapping="false"
              :format-options="{ maximumFractionDigits: 1 }" size="sm" class="w-28" aria-label="Radius (km)" />
            km
          </label>
          <div v-if="error" class="text-xs text-error" role="alert">{{ error }}</div>
        </template>
        <div class="flex items-center gap-2 flex-wrap">
          <AreaPresetMenu :index="index" size="sm" @picked="open = false" />
          <UTooltip text="Draw a circle on the map instead">
            <UButton variant="outline" color="neutral" size="sm" icon="i-mdi-circle-outline" @click="redraw">Redraw</UButton>
          </UTooltip>
          <UButton variant="ghost" color="neutral" size="sm" icon="i-mdi-close" @click="remove">Remove</UButton>
          <div class="grow" />
          <UButton v-if="!preset" type="submit" color="primary" size="sm">Apply</UButton>
        </div>
      </form>
    </template>
  </UPopover>
</template>

<script setup lang="ts">
/** An Area circle or named area as a ChartContextBar chip: typed centre and radius, a named area, redraw on the map, or remove. */
import { ref, computed, watch, useId } from 'vue'
import { useMainStore, type ObsArea } from '~/stores/main'
import { MAP_BOUNDS } from '@/config/app'
import { parseLatLng } from '@/utils/coords'
import { fmtCoord } from '@/utils/format'
import { areaPreset } from '@/config/areaPresets'
import AreaPresetMenu from './AreaPresetMenu.vue'

const props = defineProps<{ area: ObsArea, index: number }>()
const mainStore = useMainStore()

const open = ref(false)
const text = ref('')
const radius = ref(props.area.radiusKm)
const error = ref('')
const centreId = useId()
const preset = computed(() => areaPreset(props.area.preset))
const radiusLabel = computed(() => props.area.radiusKm.toLocaleString('en-CA', { maximumFractionDigits: 1 }))

// Start from the circle as drawn, so a small nudge is a small edit.
watch(open, (o) => {
  if (!o) return
  error.value = ''
  text.value = `${props.area.lat.toFixed(5)}, ${props.area.lng.toFixed(5)}`
  radius.value = props.area.radiusKm
})

function apply() {
  const p = parseLatLng(text.value)
  if (!p) { error.value = `Not a coordinate: "${text.value}"`; return }
  const [[w, s], [e, n]] = MAP_BOUNDS
  if (p.lat < s || p.lat > n || p.lng < w || p.lng > e) {
    error.value = 'That point is outside the map. West longitudes are negative, or end in W.'
    return
  }
  mainStore.setObsArea(props.index, { ...props.area, lat: p.lat, lng: p.lng, radiusKm: radius.value ?? props.area.radiusKm })
  open.value = false
}

function redraw() {
  open.value = false
  mainStore.requestObsAreaRedraw(props.index)
}

function remove() {
  open.value = false
  mainStore.setObsArea(props.index, null)
}
</script>

<style scoped>
.area-entry { display: flex; flex-direction: column; gap: 6px; padding: 10px; width: 300px; }
</style>
