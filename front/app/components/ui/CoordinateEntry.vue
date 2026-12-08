<template>
  <UPopover v-model:open="open" arrow :content="{ side: 'bottom', align: 'end' }">
    <!-- The trigger: a ChartContextBar value, or this button where there's no bar yet. -->
    <slot>
      <UTooltip :text="title">
        <UButton :icon="icon" size="xs" variant="outline" color="neutral" :aria-label="title">
        {{ label }}
      </UButton>
      </UTooltip>
    </slot>
    <template #content>
      <form class="coord-entry" @submit.prevent="apply">
        <label :for="inputId" class="text-xs text-muted">
          {{ multi ? 'One point per line: latitude, longitude' : 'Latitude, longitude' }}
        </label>
        <UTextarea
          v-if="multi" :id="inputId" v-model="text" :rows="6" autoresize :maxrows="12"
          placeholder="48.6512, -123.4021&#10;48.7201, -123.2950" class="w-full font-mono" autofocus
          @keydown.enter.ctrl.prevent="apply" @keydown.enter.meta.prevent="apply"
        />
        <UInput v-else :id="inputId" v-model="text" placeholder="48.6512, -123.4021" class="w-full font-mono" autofocus />
        <div class="text-[11px] text-dimmed">
          Decimal degrees or 48°39.07'N 123°24.13'W. {{ multi ? 'Pasted spreadsheet columns work too.' : '' }}
        </div>
        <div v-if="error" class="text-xs text-error" role="alert">{{ error }}</div>
        <div class="flex items-center gap-2">
          <div class="grow" />
          <UButton variant="outline" color="neutral" size="sm" @click="open = false">Cancel</UButton>
          <UButton type="submit" color="primary" size="sm">{{ multi ? 'Draw line' : 'Go' }}</UButton>
        </div>
      </form>
    </template>
  </UPopover>
</template>

<script setup lang="ts">
/** Typed coordinates for the Explore point (one) or the Cross-Section line (several). */
import { ref, watch, useId } from 'vue'
import { MAP_BOUNDS } from '@/config/app'
import { parseLatLngLines, type LatLng } from '@/utils/coords'
import { useModelSource } from '~~/composables/useModelSource'

const { unionBounds } = useModelSource()

const props = withDefaults(defineProps<{
  points: LatLng[] | null
  multi?: boolean
  label?: string
  icon?: string
  title?: string
}>(), { multi: false, label: undefined, icon: 'i-mdi-crosshairs-gps', title: 'Enter coordinates' })
const emit = defineEmits<{ apply: [points: LatLng[]] }>()

const open = ref(false)
const text = ref('')
const error = ref('')
const inputId = useId()

// Start from what's selected, so a small nudge is a small edit.
watch(open, (o) => {
  if (!o) return
  error.value = ''
  text.value = (props.points ?? []).map(p => `${p.lat.toFixed(5)}, ${p.lng.toFixed(5)}`).join('\n')
})

// Every model's domain (LiveOcean's reaches past SalishSeaCast's), rounded
// outwards for the message; the initial map extent until /variables loads.
function extent() {
  const [w, s, e, n] = unionBounds.value ?? [MAP_BOUNDS[0][0], MAP_BOUNDS[0][1], MAP_BOUNDS[1][0], MAP_BOUNDS[1][1]]
  return { west: Math.floor(w * 10) / 10, south: Math.floor(s * 10) / 10, east: Math.ceil(e * 10) / 10, north: Math.ceil(n * 10) / 10 }
}

function apply() {
  const { west, south, east, north } = extent()
  const inBounds = (p: LatLng) => p.lat >= south && p.lat <= north && p.lng >= west && p.lng <= east
  const r = parseLatLngLines(text.value)
  if ('badLine' in r) {
    error.value = props.multi ? `Line ${r.badLine} isn't a coordinate: "${r.text}"` : `Not a coordinate: "${r.text}"`
    return
  }
  const pts = r.points
  if (props.multi ? pts.length < 2 : pts.length !== 1) {
    error.value = props.multi ? 'A line needs at least two points.' : 'Enter one latitude, longitude pair.'
    return
  }
  const out = pts.findIndex(p => !inBounds(p))
  if (out >= 0) {
    error.value = `${props.multi ? `Point ${out + 1} is` : 'That point is'} outside the map `
      + `(${south}–${north}°N, ${-east}–${-west}°W). West longitudes are negative, or end in W.`
    return
  }
  emit('apply', pts)
  open.value = false
}
</script>

<style scoped>
.coord-entry { display: flex; flex-direction: column; gap: 6px; padding: 10px; width: 300px; }
</style>
