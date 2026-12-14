<template>
  <div v-if="state.settings">
    <div class="adm-head">
      <div>
        <h1>App controls</h1>
        <p>What every visitor's app reads when it loads. Changes are staged; visitors see them on their next page load.</p>
      </div>
    </div>

    <section class="adm-panel flex flex-col gap-3">
      <h2>Notice banner</h2>
      <label class="adm-field">Message (empty = no banner)
        <UInput v-model="banner.message" :disabled="!unlocked" placeholder="e.g. Model maps for 16 Nov are delayed while SalishSeaCast's server recovers." />
      </label>
      <div class="flex flex-wrap gap-2 items-end">
        <label class="adm-field">Level<USelect v-model="banner.level" :items="levelItems" :disabled="!unlocked" class="w-36" /></label>
        <label class="adm-field">Show
          <USelect v-model="duration" :items="durationItems" :disabled="!unlocked" class="w-48" />
        </label>
        <UButton variant="outline" :disabled="!unlocked" @click="stageBanner">Stage</UButton>
      </div>
      <p class="adm-note">
        <template v-if="current.banner.message">Now: “{{ current.banner.message }}”{{ current.banner.until ? `, until ${fmtTime(current.banner.until)}` : '' }}.</template>
        <template v-else>No banner is showing.</template>
      </p>
    </section>

    <section class="adm-panel">
      <h2>Features</h2>
      <div class="adm-list">
        <div v-for="f in FEATURES" :key="f.key">
          <p>{{ f.label }}<small>{{ f.detail }}</small></p>
          <USwitch :model-value="features[f.key]" :disabled="!unlocked" :class="{ 'adm-staged': state.pending.has('setting:features') && features[f.key] !== current.features[f.key] }"
            :aria-label="f.label" @update:model-value="v => toggleFeature(f.key, v)" />
        </div>
      </div>
    </section>

    <section class="adm-panel flex flex-col gap-3">
      <h2>Sensor freshness thresholds</h2>
      <div class="flex flex-wrap gap-3 items-end">
        <label class="adm-field">Live, under (hours)<UInput v-model="fresh.live_hours" type="number" :disabled="!unlocked" class="w-32" /></label>
        <label class="adm-field">Lagging, under (days)<UInput v-model="fresh.lagging_days" type="number" :disabled="!unlocked" class="w-32" /></label>
        <label class="adm-field">Stale, under (days)<UInput v-model="fresh.stale_days" type="number" :disabled="!unlocked" class="w-32" /></label>
        <UButton variant="outline" :disabled="!unlocked" @click="stageFreshness">Stage</UButton>
      </div>
      <p class="adm-note">Used by this dashboard's sensor status. Older than “stale” is silent.</p>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { useAdmin, fmtTime, type Settings } from '~~/composables/useAdmin'

const { state, unlocked, stage, settingValue } = useAdmin()
const toast = useToast()

type FeatureKey = keyof Settings['features']
const FEATURES: Array<{ key: FeatureKey, label: string, detail: string }> = [
  { key: 'gliders', label: 'Gliders', detail: 'C-PROOF and IOOS Glider DAC tracks on the map and the Gliders tab in the sensor list.' },
  { key: 'argo', label: 'Argo floats', detail: 'Argo float tracks on the map and the Argo tab in the sensor list.' },
  { key: 'casts', label: 'Ship casts', detail: 'IOS and ONC Community Fishers CTD and bottle casts: the map layer and the Casts tab.' },
  { key: 'area', label: 'Area tab', detail: '4D observation box under a drawn circle.' },
  { key: 'maintenance', label: 'Maintenance mode', detail: 'Pauses every CSV download. Pair it with a banner saying why.' },
]
const levelItems = [{ label: 'Info', value: 'info' }, { label: 'Warning', value: 'warning' }]
const durationItems = [
  { label: 'Until I turn it off', value: 0 }, { label: 'For 24 hours', value: 24 },
  { label: 'For 3 days', value: 72 }, { label: 'For 7 days', value: 168 },
]

const current = computed(() => state.settings!)
const banner = reactive({ message: '', level: 'info' as 'info' | 'warning' })
const duration = ref(0)
const features = computed(() => settingValue('features')!)
const fresh = reactive({ live_hours: 24, lagging_days: 7, stale_days: 90 })

watch(() => state.revision, () => {
  const b = settingValue('banner')!
  banner.message = b.message
  banner.level = b.level
  Object.assign(fresh, settingValue('freshness'))
}, { immediate: true })

function stageBanner() {
  const until = duration.value ? new Date(Date.now() + duration.value * 36e5).toISOString() : null
  const message = banner.message.trim()
  stage({
    kind: 'setting', key: 'banner', value: { message, level: banner.level, until },
    summary: message ? `Show banner: “${message.slice(0, 60)}${message.length > 60 ? '…' : ''}”` : 'Remove the notice banner',
  })
}

function toggleFeature(key: FeatureKey, on: boolean) {
  const next = { ...features.value, [key]: on }
  const changed = FEATURES.filter(f => next[f.key] !== current.value.features[f.key]).map(f => `${f.label} ${next[f.key] ? 'on' : 'off'}`)
  stage({ kind: 'setting', key: 'features', value: next, summary: `Features: ${changed.join(', ') || 'unchanged'}` })
}

function stageFreshness() {
  const v = { live_hours: Number(fresh.live_hours), lagging_days: Number(fresh.lagging_days), stale_days: Number(fresh.stale_days) }
  if (!(v.live_hours > 0 && v.live_hours < v.lagging_days * 24 && v.lagging_days < v.stale_days)) {
    toast.add({ title: 'Thresholds must increase: live < lagging < stale', color: 'error' })
    return
  }
  stage({ kind: 'setting', key: 'freshness', value: v, summary: `Freshness: live < ${v.live_hours} h, lagging < ${v.lagging_days} d, stale < ${v.stale_days} d` })
}
</script>
