import axios from 'axios'
import { useMainStore } from '~/stores/main'

let pending: Promise<void> | null = null

/** Fetch the admin dashboard's banner and feature switches once per page load.
 *  Callers that gate on a feature await this; a failed fetch keeps the defaults (all on). */
export function loadAppSettings(): Promise<void> {
  if (!pending) {
    const store = useMainStore()
    const apiBaseUrl = useRuntimeConfig().public.apiBaseUrl
    pending = axios.get(`${apiBaseUrl}/settings`)
      .then(r => store.setAppSettings(r.data))
      .catch(e => console.warn('Failed to fetch app settings:', e))
  }
  return pending
}
