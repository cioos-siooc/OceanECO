import axios from 'axios'
import { computed, reactive } from 'vue'

/** State and API calls for the admin dashboard (pages/admin.vue, components/admin/).
 *  One module-level instance: the page and its sections share it. */

export interface AdminSensor {
  id: string
  name: string
  organization: string
  latitude: number
  longitude: number
  depth: number
  active: boolean
  auto_harvest: boolean
  note: string
  api: string
  source: { api?: string, link?: string, constraints?: string, archive?: boolean, site?: string }
  variables: Record<string, { name?: string, unit?: string, conversion_factor?: number }>
  /** variable → [first, last, rows] */
  coverage: Record<string, [string, string, number]>
  updated_at: string
}

/** A glider deployment, Argo float or cast mission (GET /manage/observations/{kind}). */
export interface AdminObservation {
  id: string
  name: string
  /** provider, Argo project, or the mission's datasets */
  group: string
  /** At sea / Recovered, Reporting / Inactive, or the mission's area */
  detail: string
  first: string
  last: string
  /** profiles, or casts */
  count: number
  hidden: boolean
}

export type HideKind = 'glider' | 'argo' | 'cast_mission'
export const HIDE_KINDS: HideKind[] = ['glider', 'argo', 'cast_mission']

export interface Settings {
  banner: { message: string, level: 'info' | 'warning', until: string | null }
  features: { gliders: boolean, argo: boolean, casts: boolean, area: boolean, maintenance: boolean }
  freshness: { live_hours: number, lagging_days: number, stale_days: number }
}

export type Change =
  | { kind: 'sensor', id: string, field: SensorField, value: unknown, summary: string }
  | { kind: 'setting', key: keyof Settings, value: unknown, summary: string }
  | { kind: 'sensor_new', value: Record<string, unknown>, summary: string }
  | { kind: 'hide', field: HideKind, id: string, value: boolean, summary: string }

export type SensorField = 'active' | 'auto_harvest' | 'name' | 'organization' | 'depth' | 'note' | 'variables'

export type Freshness = 'live' | 'lag' | 'stale' | 'silent' | 'none'
export const FRESHNESS: Record<Freshness, { label: string, color: string }> = {
  live: { label: 'Live', color: 'var(--ui-success)' },
  lag: { label: 'Lagging', color: '#d6c25f' },
  stale: { label: 'Stale', color: 'var(--oe-model)' },
  silent: { label: 'Silent', color: '#d16a5c' },
  none: { label: 'No data', color: 'var(--ui-text-dimmed)' },
}

const UNLOCK_MS = 15 * 60e3

const state = reactive({
  status: 'loading' as 'loading' | 'signedOut' | 'denied' | 'ready',
  message: '',
  email: '',
  prefect: false,
  logoutPath: null as string | null,
  unlockedUntil: 0,
  now: Date.now(),
  sensors: [] as AdminSensor[],
  observations: { glider: [], argo: [], cast_mission: [] } as Record<HideKind, AdminObservation[]>,
  settings: null as Settings | null,
  pending: new Map<string, Change>(),
  applying: false,
  /** Bumped after every write so sections refetch what they show. */
  revision: 0,
})

function client() {
  return axios.create({ baseURL: `${useRuntimeConfig().public.apiBaseUrl}/manage`, withCredentials: true })
}

export function errorText(e: any): string {
  const d = e?.response?.data?.detail
  return typeof d === 'string' ? d : e?.message ?? String(e)
}

function changeKey(c: Change): string {
  if (c.kind === 'sensor') return `sensor:${c.id}:${c.field}`
  if (c.kind === 'setting') return `setting:${c.key}`
  if (c.kind === 'hide') return `hide:${c.field}:${c.id}`
  return `new:${(c.value as any)._key}`
}

export function useAdmin() {
  const toast = useToast()
  const api = client()

  const unlocked = computed(() => state.unlockedUntil > state.now)
  const unlockLeft = computed(() => Math.max(0, Math.ceil((state.unlockedUntil - state.now) / 1000)))

  function noteLocked(e: any) {
    if (e?.response?.status === 423) state.unlockedUntil = 0
  }

  async function init() {
    state.status = 'loading'
    try {
      const me = (await api.get('/me')).data
      state.email = me.email
      state.prefect = me.prefect
      state.logoutPath = me.logoutPath
      state.unlockedUntil = me.unlockedFor ? Date.now() + me.unlockedFor * 1000 : 0
      await Promise.all([loadSensors(), loadSettings(), loadObservations()])
      state.status = 'ready'
    } catch (e: any) {
      const code = e?.response?.status
      // No response at all is what an Access redirect looks like to fetch: not signed in.
      state.status = code === 403 || code === 503 ? 'denied' : 'signedOut'
      state.message = code ? errorText(e) : ''
    }
  }

  async function loadSensors() {
    state.sensors = (await api.get('/sensors')).data
  }

  async function loadObservations() {
    const lists = await Promise.all(HIDE_KINDS.map(k => api.get(`/observations/${k}`).then(r => r.data)))
    HIDE_KINDS.forEach((k, i) => { state.observations[k] = lists[i] })
  }

  async function loadSettings() {
    state.settings = (await api.get('/settings')).data
  }

  function signInUrl() {
    return `${useRuntimeConfig().public.apiBaseUrl}/manage/login?next=${encodeURIComponent(location.href)}`
  }

  function signOutUrl() {
    return state.logoutPath ? `${useRuntimeConfig().public.apiBaseUrl}${state.logoutPath}` : null
  }

  async function unlock() {
    const r = (await api.post('/unlock')).data
    state.unlockedUntil = Date.now() + r.unlockedFor * 1000
  }

  async function lock() {
    await api.post('/lock')
    state.unlockedUntil = 0
  }

  // ── Staged changes ──
  function stage(c: Change) {
    const key = changeKey(c)
    // Staging a value back to what's stored drops the change instead.
    if (c.kind === 'sensor') {
      const s = state.sensors.find(x => x.id === c.id)
      if (s && JSON.stringify(s[c.field]) === JSON.stringify(c.value)) { state.pending.delete(key); return }
    } else if (c.kind === 'hide') {
      const o = state.observations[c.field].find(x => x.id === c.id)
      if (o && o.hidden === c.value) { state.pending.delete(key); return }
    } else if (c.kind === 'setting' && state.settings
      && JSON.stringify(state.settings[c.key]) === JSON.stringify(c.value)) {
      state.pending.delete(key); return
    }
    state.pending.set(key, c)
  }

  function unstage(key: string) { state.pending.delete(key) }
  function discard() { state.pending.clear() }

  /** A sensor field as it will be once staged changes apply. */
  function sensorValue<F extends SensorField>(s: AdminSensor, field: F): AdminSensor[F] {
    const c = state.pending.get(`sensor:${s.id}:${field}`)
    return (c ? c.value : s[field]) as AdminSensor[F]
  }

  function isStaged(s: AdminSensor, field: SensorField) {
    return state.pending.has(`sensor:${s.id}:${field}`)
  }

  /** Whether an item will be hidden once staged changes apply. */
  function hiddenValue(kind: HideKind, o: AdminObservation): boolean {
    const c = state.pending.get(`hide:${kind}:${o.id}`)
    return c ? c.value as boolean : o.hidden
  }

  function settingValue<K extends keyof Settings>(key: K): Settings[K] | undefined {
    const c = state.pending.get(`setting:${key}`)
    return (c ? c.value : state.settings?.[key]) as Settings[K] | undefined
  }

  async function apply() {
    if (!state.pending.size) return
    state.applying = true
    try {
      const changes = [...state.pending.values()].map(c =>
        c.kind === 'sensor_new' ? { ...c, value: { ...c.value, _key: undefined } } : c)
      const r = (await api.post('/apply', { changes })).data
      state.unlockedUntil = Date.now() + r.unlockedFor * 1000
      state.pending.clear()
      toast.add({ title: `Applied ${r.applied} change${r.applied === 1 ? '' : 's'}`, color: 'success' })
    } catch (e) {
      noteLocked(e)
      toast.add({ title: 'Apply stopped', description: `${errorText(e)}. Changes before the failing one were applied; reload to see them.`, color: 'error' })
    } finally {
      state.applying = false
      await Promise.all([loadSensors(), loadSettings(), loadObservations()]).catch(() => {})
      state.revision++
    }
  }

  /** An immediate (not staged) write: harvest, job control, delete, drop, undo, cache. */
  async function act(label: string, fn: (a: typeof api) => Promise<unknown>, reload = false) {
    try {
      await fn(api)
      if (unlocked.value) state.unlockedUntil = Math.max(state.unlockedUntil, Date.now() + UNLOCK_MS)
      toast.add({ title: label, color: 'success' })
      if (reload) await Promise.all([loadSensors(), loadSettings(), loadObservations()])
      state.revision++
      return true
    } catch (e) {
      noteLocked(e)
      toast.add({ title: `${label} failed`, description: errorText(e), color: 'error' })
      return false
    }
  }

  // ── Freshness ──
  function lastValue(s: AdminSensor): number | null {
    const ends = Object.values(s.coverage).map(c => Date.parse(c[1]))
    return ends.length ? Math.max(...ends) : null
  }

  function freshness(s: AdminSensor): Freshness {
    const last = lastValue(s)
    if (last == null) return 'none'
    const f = settingValue('freshness') ?? { live_hours: 24, lagging_days: 7, stale_days: 90 }
    const h = (state.now - last) / 36e5
    return h < f.live_hours ? 'live' : h < f.lagging_days * 24 ? 'lag' : h < f.stale_days * 24 ? 'stale' : 'silent'
  }

  return {
    state, api, unlocked, unlockLeft,
    init, loadSensors, loadSettings, signInUrl, signOutUrl, unlock, lock,
    stage, unstage, discard, apply, act, sensorValue, isStaged, settingValue, hiddenValue,
    lastValue, freshness,
  }
}

export function ageText(ms: number | null, now = Date.now()): string {
  if (ms == null) return '—'
  const h = (now - ms) / 36e5
  return h < 1 ? 'now' : h < 48 ? `${Math.round(h)} h` : h < 24 * 60 ? `${Math.round(h / 24)} d`
    : h < 24 * 730 ? `${Math.round(h / 24 / 30.4)} mo` : `${(h / 24 / 365).toFixed(1)} y`
}

export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  return new Date(iso).toLocaleString('en-CA', { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

export function fmtDay(iso: string | null | undefined): string {
  if (!iso) return '—'
  return new Date(iso.length === 10 ? `${iso}T00:00:00Z` : iso)
    .toLocaleDateString('en-CA', { year: 'numeric', month: 'short', day: 'numeric', timeZone: 'UTC' })
}

export function fmtBytes(b: number): string {
  const u = ['B', 'KiB', 'MiB', 'GiB', 'TiB']
  let i = 0
  while (b >= 1024 && i < u.length - 1) { b /= 1024; i++ }
  return `${b < 10 && i ? b.toFixed(1) : Math.round(b)} ${u[i]}`
}
