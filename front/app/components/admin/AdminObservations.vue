<template>
  <div>
    <div class="adm-head">
      <div>
        <h1>{{ meta.title }}</h1>
        <p>{{ meta.intro }} <b>On map</b> shows it to visitors: a hidden one leaves the map, the sensor list and the Area tab.
          The data stays, and the next harvest doesn't bring it back.</p>
      </div>
    </div>

    <div class="toolbar">
      <SegmentedControl v-model="filter" :items="filterItems" size="xs" aria-label="Filter by visibility" />
      <USelect v-model="group" :items="groupItems" size="xs" class="w-56" :aria-label="meta.group" />
      <UInput v-model="q" size="xs" icon="i-mdi-magnify" :placeholder="`Search ${meta.noun}s`" :aria-label="`Search ${meta.noun}s`" />
      <span v-if="rows.length > LIMIT" class="text-muted text-xs">Showing the newest {{ LIMIT }} of {{ rows.length.toLocaleString('en-CA') }}; search to narrow.</span>
    </div>

    <table class="adm-table">
      <thead>
        <tr>
          <th>Name</th><th>{{ meta.group }}</th><th>{{ meta.detail }}</th><th>From</th><th>To</th>
          <th class="num">{{ meta.count }}</th><th>On map</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="o in rows.slice(0, LIMIT)" :key="o.id">
          <td class="name oe-num">{{ o.name }}</td>
          <td class="text-muted clip">{{ o.group || '—' }}</td>
          <td class="text-muted clip">{{ o.detail || '—' }}</td>
          <td class="oe-num">{{ fmtDay(o.first) }}</td>
          <td class="oe-num">{{ fmtDay(o.last) }}</td>
          <td class="num">{{ o.count.toLocaleString('en-CA') }}</td>
          <td>
            <USwitch size="sm" :model-value="!hiddenValue(kind, o)" :disabled="!unlocked"
              :class="{ 'adm-staged': state.pending.has(`hide:${kind}:${o.id}`) }"
              :aria-label="`On map: ${o.name}`" @update:model-value="v => toggle(o, v)" />
          </td>
        </tr>
        <tr v-if="!rows.length"><td colspan="7" class="text-muted">Nothing matches.</td></tr>
      </tbody>
    </table>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import SegmentedControl from '~/components/ui/SegmentedControl.vue'
import { useAdmin, fmtDay, type AdminObservation, type HideKind } from '~~/composables/useAdmin'

const props = defineProps<{ kind: HideKind }>()
const { state, unlocked, hiddenValue, stage } = useAdmin()

// shortcut: renders at most LIMIT rows (casts have ~2k missions); paginate if search isn't enough.
const LIMIT = 300

const META: Record<HideKind, { title: string, intro: string, noun: string, group: string, detail: string, count: string }> = {
  glider: {
    title: 'Gliders', noun: 'deployment', group: 'Provider', detail: 'Status', count: 'Profiles',
    intro: 'Every glider deployment harvested from C-PROOF and the IOOS Glider DAC, newest first.',
  },
  argo: {
    title: 'Argo floats', noun: 'float', group: 'Project', detail: 'Status', count: 'Profiles',
    intro: 'Every Argo float in Canadian Pacific waters, newest profile first. Reporting means a profile in the last 30 days.',
  },
  cast_mission: {
    title: 'Ship casts', noun: 'mission', group: 'Datasets', detail: 'Area', count: 'Casts',
    intro: 'IOS CTD and bottle casts and ONC Community Fishers casts, one row per mission (cruise), newest first. Casts are hidden a mission at a time.',
  },
}
const meta = computed(() => META[props.kind])

const filter = ref<'shown' | 'hidden'>('shown')
const group = ref('all')
const q = ref('')
watch(() => props.kind, () => { filter.value = 'shown'; group.value = 'all'; q.value = '' })

const items = computed(() => state.observations[props.kind])
const filterItems = computed(() => {
  const hidden = items.value.filter(o => o.hidden).length
  return [
    // Name the unit: a cast row is a mission (~2k), not a cast (~135k).
    { value: 'shown', label: `On map ${(items.value.length - hidden).toLocaleString('en-CA')} ${meta.value.noun}s` },
    { value: 'hidden', label: `Hidden ${hidden} ${meta.value.noun}s` },
  ]
})
const groupItems = computed(() => [
  { label: `All ${meta.value.group.toLowerCase()}`, value: 'all' },
  ...[...new Set(items.value.map(o => o.group).filter(Boolean))].sort().map(g => ({ label: g, value: g })),
])

const rows = computed(() => {
  const needle = q.value.trim().toLowerCase()
  return items.value.filter(o =>
    // Stored state, so a row stays put (marked staged) when toggled.
    o.hidden === (filter.value === 'hidden')
    && (group.value === 'all' || o.group === group.value)
    && (!needle || `${o.name} ${o.detail}`.toLowerCase().includes(needle)))
})

function toggle(o: AdminObservation, show: boolean) {
  stage({ kind: 'hide', field: props.kind, id: o.id, value: !show, summary: `${show ? 'Show' : 'Hide'} ${meta.value.noun} ${o.name}` })
}
</script>

<style scoped>
.toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 10px; }
.name { max-width: 300px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.clip { max-width: 220px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
</style>
