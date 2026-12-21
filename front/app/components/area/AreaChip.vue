<template>
  <span class="inline-flex items-center gap-x-4 gap-y-1 flex-wrap">
    <template v-if="preset">
      <span class="inline-flex items-center gap-1"><UIcon name="i-mdi-vector-polygon" class="ctx-edit-icon" />{{ preset.name }}</span>
    </template>
    <template v-else>
      <span class="inline-flex items-center gap-1.5">
      <span class="area-ctl-label">Centre</span>
      <UPopover v-model:open="open" arrow :content="{ side: 'bottom', align: 'start' }">
        <UTooltip text="Type a new centre (or drag the centre dot on the map)">
          <button type="button" class="ctx-edit" @click="mainStore.focusObsArea(index)">
            <UIcon name="i-mdi-crosshairs-gps" class="ctx-edit-icon" />{{ fmtCoord(area.lat, area.lng) }}
          </button>
        </UTooltip>
        <template #content>
          <form class="area-entry" @submit.prevent="apply">
            <label :for="centreId" class="text-xs text-muted">Centre: latitude, longitude</label>
            <div class="flex items-center gap-2">
              <UInput :id="centreId" v-model="text" placeholder="48.6512, -123.4021" size="sm" class="grow font-mono" autofocus />
              <UButton type="submit" color="primary" size="sm">Apply</UButton>
            </div>
            <div v-if="error" class="text-xs text-error" role="alert">{{ error }}</div>
          </form>
        </template>
      </UPopover>
      </span>
      <UTooltip text="Radius (or drag the circle's edge on the map)">
        <span class="inline-flex items-center gap-1.5">
          <span class="area-ctl-label">Radius</span>
          <UInputNumber
invert-wheel-change
            :model-value="area.radiusKm" :min="0.1" :max="200" :step="1" :step-snapping="false"
            :format-options="{ maximumFractionDigits: 1 }" size="xs" class="w-24" aria-label="Radius (km)"
            @update:model-value="(v) => v != null && mainStore.setObsArea(index, { ...area, radiusKm: v })" />
          <span class="text-muted">km</span>
        </span>
      </UTooltip>
    </template>
    <slot />
    <AreaPresetMenu :index="index" :label="preset ? 'Swap' : 'Named area'" />
    <UTooltip text="Remove this area">
      <UButton variant="ghost" color="neutral" size="xs" icon="i-mdi-trash-can-outline" aria-label="Remove this area" @click="mainStore.setObsArea(index, null)" />
    </UTooltip>
  </span>
</template>

<script setup lang="ts">
/** An Area circle's controls in its chart's context bar: centre (typed), radius, a named area instead, remove; a named area shows its name. */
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
const error = ref('')
const centreId = useId()
const preset = computed(() => areaPreset(props.area.preset))

// Start from the centre as drawn, so a small nudge is a small edit.
watch(open, (o) => {
  if (!o) return
  error.value = ''
  text.value = `${props.area.lat.toFixed(5)}, ${props.area.lng.toFixed(5)}`
})

function apply() {
  const p = parseLatLng(text.value)
  if (!p) { error.value = `Not a coordinate: "${text.value}"`; return }
  const [[w, s], [e, n]] = MAP_BOUNDS
  if (p.lat < s || p.lat > n || p.lng < w || p.lng > e) {
    error.value = 'That point is outside the map. West longitudes are negative, or end in W.'
    return
  }
  mainStore.setObsArea(props.index, { ...props.area, lat: p.lat, lng: p.lng })
  open.value = false
}
</script>

<style scoped>
.area-entry { display: flex; flex-direction: column; gap: 6px; padding: 10px; width: 280px; }
</style>

<style>
/* Unscoped: AreaDepth uses it too. */
.area-ctl-label { color: rgba(255,255,255,0.45); font-size: 11px; }
</style>
