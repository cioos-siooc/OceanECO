<template>
  <div>
    <div class="adm-head">
      <div>
        <h1>Model runs</h1>
        <p>What this API serves. PROCESS runs each model's pipeline and syncs finished days here; this page only shows the result.</p>
      </div>
      <UButton variant="ghost" icon="i-mdi-refresh" :loading="loading" @click="load">Refresh</UButton>
    </div>
    <UAlert v-if="error" color="error" variant="subtle" :description="error" class="mb-4" />

    <template v-if="data">
      <h2 class="model-name">SalishSeaCast</h2>
      <div class="adm-grid adm-grid--4">
        <div class="adm-panel adm-stat">
          <span class="k">Latest day in the app</span>
          <span class="v">{{ latest ? fmtDay(latest.date) : '—' }}</span>
          <span class="n">{{ latest ? `synced ${fmtTime(latest.updated_at)}` : 'nothing synced yet' }}</span>
        </div>
        <div class="adm-panel adm-stat">
          <span class="k">Hourly table</span>
          <span class="v">{{ fmtDay(data.bounds.SalishSeaCast_hourly.first) }}</span>
          <span class="n">→ {{ fmtTime(data.bounds.SalishSeaCast_hourly.last) }} · {{ rowsText(data.bounds.SalishSeaCast_hourly.rows) }}</span>
        </div>
        <div class="adm-panel adm-stat">
          <span class="k">Daily table</span>
          <span class="v">{{ fmtDay(data.bounds.SalishSeaCast_daily.first) }}</span>
          <span class="n">→ {{ fmtDay(data.bounds.SalishSeaCast_daily.last) }} · {{ rowsText(data.bounds.SalishSeaCast_daily.rows) }}</span>
        </div>
        <div class="adm-panel adm-stat">
          <span class="k">Failed syncs, last 120 days</span>
          <span class="v" :style="{ color: failed.length ? '#d16a5c' : undefined }">{{ failed.length }}</span>
          <span class="n">{{ failed.length ? `latest ${fmtDay(failed[0].date)}` : 'none' }}</span>
        </div>
      </div>

      <section v-for="log in logs" :key="log.table" class="adm-panel">
        <h2>{{ log.title }}</h2>
        <p v-if="!log.rows.length" class="text-muted text-sm">No syncs recorded.</p>
        <div v-else class="strip">
          <UTooltip v-for="r in log.rows" :key="r.date" :text="`${fmtDay(r.date)} · ${r.status} · ${fmtTime(r.updated_at)}`">
            <span class="cell" :style="{ background: STATUS[r.status]?.color ?? 'var(--ui-text-dimmed)' }" />
          </UTooltip>
        </div>
        <div class="legend">
          <span v-for="(s, k) in STATUS" :key="k"><i class="adm-dot" :style="{ background: s.color }" />{{ s.label }}</span>
          <span class="text-dimmed">oldest left, newest right</span>
        </div>
      </section>

      <h2 class="model-name">LiveOcean</h2>
      <div class="adm-grid adm-grid--4">
        <div class="adm-panel adm-stat">
          <span class="k">Latest run in the app</span>
          <span class="v">{{ loLatest ? fmtDay(loLatest.run_date) : '—' }}</span>
          <span class="n">{{ loLatest ? `synced ${fmtTime(loLatest.updated_at)}` : 'nothing synced yet' }}</span>
        </div>
        <div class="adm-panel adm-stat">
          <span class="k">4-hourly table</span>
          <span class="v">{{ fmtDay(data.bounds.LiveOcean_4h.first) }}</span>
          <span class="n">→ {{ fmtTime(data.bounds.LiveOcean_4h.last) }} · {{ rowsText(data.bounds.LiveOcean_4h.rows) }}</span>
        </div>
        <div class="adm-panel adm-stat">
          <span class="k">Daily table</span>
          <span class="v">{{ fmtDay(data.bounds.LiveOcean_daily.first) }}</span>
          <span class="n">→ {{ fmtDay(data.bounds.LiveOcean_daily.last) }} · {{ rowsText(data.bounds.LiveOcean_daily.rows) }}</span>
        </div>
        <div class="adm-panel adm-stat">
          <span class="k">Past days without their own run</span>
          <span class="v" :style="{ color: loMissed.length ? '#d16a5c' : undefined }">{{ loMissed.length }}</span>
          <span class="n">{{ loMissed.length ? `latest ${fmtDay(loMissed[0].day)}` : 'none in the last 120 days' }}</span>
        </div>
      </div>

      <section class="adm-panel">
        <h2>Days held, by forecast day</h2>
        <p v-if="!loDays.length" class="text-muted text-sm">No days synced.</p>
        <div v-else class="strip">
          <UTooltip v-for="d in loDays" :key="d.day" :text="`${fmtDay(d.day)} · from the ${fmtDay(d.run_date)} run · ${fmtTime(d.updated_at)}`">
            <span class="cell" :style="{ background: LEAD[Math.min(lead(d), 2)]!.color }" />
          </UTooltip>
        </div>
        <div class="legend">
          <span v-for="l in LEAD" :key="l.label"><i class="adm-dot" :style="{ background: l.color }" />{{ l.label }}</span>
          <span class="text-dimmed">oldest left, newest right; each run forecasts 3 days, so the newest two are always day 2–3</span>
        </div>
      </section>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useAdmin, errorText, fmtDay, fmtTime } from '~~/composables/useAdmin'

const { api } = useAdmin()
const data = ref<any>(null)
const loading = ref(false)
const error = ref('')

const STATUS: Record<string, { label: string, color: string }> = {
  success: { label: 'Synced', color: 'var(--ui-success)' },
  in_progress: { label: 'Syncing', color: 'var(--oe-sensor)' },
  failed: { label: 'Failed', color: '#d16a5c' },
  superseded: { label: 'Superseded', color: 'var(--ui-text-dimmed)' },
}

async function load() {
  loading.value = true
  try {
    data.value = (await api.get('/model')).data
    error.value = ''
  } catch (e) {
    error.value = errorText(e)
  } finally {
    loading.value = false
  }
}
onMounted(load)

const hourly = computed(() => data.value?.sync?.SalishSeaCast_sync_log ?? [])
const latest = computed(() => hourly.value.find((r: any) => r.status === 'success') ?? null)
const failed = computed(() => [...hourly.value, ...(data.value?.sync?.SalishSeaCast_daily_sync_log ?? [])]
  .filter((r: any) => r.status === 'failed').sort((a: any, b: any) => b.date.localeCompare(a.date)))
const logs = computed(() => [
  { table: 'hourly', title: 'Hourly syncs', rows: [...hourly.value].reverse() },
  { table: 'daily', title: 'Daily syncs', rows: [...(data.value?.sync?.SalishSeaCast_daily_sync_log ?? [])].reverse() },
])

// A day's forecast lead: 0 when its own run supplied it, 1–2 when a later run never came.
const DAY_MS = 86_400_000
const lead = (d: { day: string, run_date: string }) => Math.round((Date.parse(d.day) - Date.parse(d.run_date)) / DAY_MS)
const LEAD = [
  { label: 'Forecast day 1', color: 'var(--ui-success)' },
  { label: 'Day 2', color: 'var(--oe-sensor)' },
  { label: 'Day 3', color: '#d16a5c' },
]
const loDays = computed<Array<{ day: string, run_date: string, updated_at: string }>>(() => [...(data.value?.liveocean_days ?? [])].reverse())
const loLatest = computed(() => loDays.value.reduce<typeof loDays.value[number] | null>((m, d) => (!m || d.run_date > m.run_date ? d : m), null))
const loMissed = computed(() => loDays.value
  .filter(d => loLatest.value && d.day < loLatest.value.run_date && lead(d) > 0)
  .reverse())

function rowsText(n: number) {
  return n >= 1e9 ? `${(n / 1e9).toFixed(1)} B rows` : n >= 1e6 ? `${(n / 1e6).toFixed(1)} M rows` : `${n.toLocaleString('en-CA')} rows`
}
</script>

<style scoped>
.model-name { margin: 18px 0 10px; font-size: 15px; font-weight: 600; }
.model-name:first-of-type { margin-top: 0; }
.strip { display: flex; gap: 2px; flex-wrap: wrap; margin-bottom: 10px; }
.cell { width: 10px; height: 18px; }
.legend { display: flex; flex-wrap: wrap; gap: 6px 16px; font-size: 12px; color: var(--ui-text-toned); }
.legend span { display: inline-flex; align-items: center; gap: 6px; }
</style>
