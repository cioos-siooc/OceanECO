<template>
  <!-- Short tooltip delay: test users gave up before Reka's 700 ms default. -->
  <UApp :tooltip="{ delayDuration: 200 }">
  <div class="h-screen flex flex-col overflow-hidden bg-default text-default">
    <header class="app-header">
      <NuxtLink to="/" class="app-brand">
        <iconsOceanECOLogo :size="22" :loop="false" style="display:block;" />
        <span class="app-brand__name">OceanECO</span>
        <span class="app-brand__ver oe-num">v{{ useAppConfig().version }}</span>
      </NuxtLink>

      <ApiStatusIndicator />

      <div class="grow" />

      <template v-if="route.path !== '/admin'">
      <UButton variant="ghost" color="neutral" size="xs" href="https://docs.google.com/forms/d/e/1FAIpQLSdGiIclM5wvIbPReZydsXKiRBXbZsQVEdoQPlA0EruKIoNJkg/viewform?usp=dialog" target="_blank" rel="noopener noreferrer">
        Feedback
      </UButton>

      <ShareButton label="Share" />

      <!-- Hidden for v1.0; the /caseStudy pages still exist. -->
      <!-- <NuxtLink to="/caseStudy" target="_blank">
        <UButton variant="ghost">Case Studies</UButton>
      </NuxtLink> -->

      <UButton variant="ghost" color="neutral" size="xs" to="/guide" target="_blank">User Guide</UButton>

      <UButton variant="ghost" color="neutral" size="xs" to="/about" target="_blank">About</UButton>
      </template>

      <UTooltip text="CIOOS Pacific">
        <a href="https://cioospacific.ca/" target="_blank" rel="noopener noreferrer" class="partner-link">
          <img src="/cioos_pacific.png" alt="CIOOS Pacific" class="partner-logo" >
        </a>
      </UTooltip>
    </header>

    <ApiStatusBanner />
    <div v-if="showBanner" class="app-banner" :class="`app-banner--${mainStore.appBanner?.level}`" role="status">
      <UIcon :name="mainStore.appBanner?.level === 'warning' ? 'i-mdi-alert-outline' : 'i-mdi-information-outline'" class="size-4 shrink-0" />
      <span class="grow">{{ mainStore.appBanner?.message }}</span>
      <UButton variant="ghost" color="neutral" size="xs" icon="i-mdi-close" aria-label="Dismiss notice" @click="bannerDismissed = true" />
    </div>

    <NuxtRouteAnnouncer />
    <NuxtPage v-if="!isMobile" />

    <MobileBlocker />
  </div>
  </UApp>
</template>

<script setup lang="ts">
import { computed, onBeforeMount, onMounted, onBeforeUnmount, ref } from 'vue'
import moment from 'moment'
import axios from 'axios'

import { useRuntimeConfig } from '#app'
import { useMainStore, formatDepthLabel } from './stores/main'
import { readShareHash, decodeShareState, applyShareState, applySharedVariable } from '~~/composables/useShareState'
import { loadProtectedPresets } from '@/config/areaPresets'
import ShareButton from './components/ShareButton.vue'
import ApiStatusIndicator from './components/status/ApiStatusIndicator.vue'
import ApiStatusBanner from './components/status/ApiStatusBanner.vue'
import { useApiStatus } from '~~/composables/useApiStatus'
import { loadAppSettings } from '~~/composables/useAppSettings'
const route = useRoute();
const mainStore = useMainStore();
const config = useRuntimeConfig();
const apiBaseUrl = config.public.apiBaseUrl;
const apiStatus = useApiStatus();

const bannerDismissed = ref(false);
const showBanner = computed(() => !!mainStore.appBanner?.message && !bannerDismissed.value && route.path !== '/admin');

// A shared link's payload is decoded before anything is fetched, so
// `getVariables()` below can honour it instead of the cold-start default.
// `shareRestorePending` is flipped synchronously (the decode itself is async —
// it goes through DecompressionStream) so index.vue, which mounts while the
// decode is still in flight, knows to hold its bootstrap map click.
onBeforeMount(async () => {
  loadAppSettings();
  const payload = readShareHash();
  if (payload) {
    mainStore.shareRestorePending = true;
    const shared = await decodeShareState(payload);
    if (shared) {
      mainStore.setPendingShare(shared);
      // A shared protected area needs its outline loaded before applyShareState resolves its id.
      if (JSON.stringify(shared.ar ?? []).includes('"pa-')) await loadProtectedPresets().catch(() => {});
      applyShareState(shared);
    } else {
      mainStore.shareRestorePending = false;
      mainStore.pushSnack({ color: 'warning', text: "This share link couldn't be read — showing the default view." });
    }
  }
  getColormaps();
  // Awaited so the restore flag is only released once the shared variable has
  // been resolved against `/variables` — index.vue's bootstrap map click waits
  // on that flag (see `maybeInitClick`).
  await getVariables();
  mainStore.clearPendingShare();
});

// Block phones / small tablets: this map- and chart-heavy dashboard needs a large
// screen. Keep the initial value `false` so SSR/first client render match (avoids a
// hydration mismatch); the real decision happens on the client after mount. The
// MobileBlocker overlay hides everything via CSS, and unmounting NuxtPage below stops
// the heavy MapboxGL page from initializing on unsupported devices.
const isMobile = ref(false);
// Must stay in sync with MobileBlocker.vue's media query.
const MOBILE_QUERY = '(max-width: 900px), (pointer: coarse) and (max-width: 1024px)';
let mql: MediaQueryList | null = null;
const updateIsMobile = () => { if (mql) isMobile.value = mql.matches; };

onMounted(() => {
  mql = window.matchMedia(MOBILE_QUERY);
  updateIsMobile();
  mql.addEventListener('change', updateIsMobile);
  apiStatus.start();
});

onBeforeUnmount(() => {
  mql?.removeEventListener('change', updateIsMobile);
  apiStatus.stop();
});

async function getVariables() {
  try {
    const [r, registry] = await Promise.all([
      axios.get(`${apiBaseUrl}/variables`),
      axios.get(`${apiBaseUrl}/variables/registry`),
    ]);
    const data = r.data;
    mainStore.setVariableRegistry(registry.data);

    // Convert datetimes to epoch ms numbers (plain numbers avoid deep Vue proxy overhead)
    data.forEach((v: any) => {
      v.dts = v.dts?.map((dtstr: string) => moment.utc(dtstr).valueOf());
    });

    mainStore.setVariables(data);

    // A shared link picks the variable; its selection is validated field by
    // field against the list just fetched, so a retired variable or a depth
    // level that no longer exists degrades to the nearest sensible thing
    // rather than to a blank map.
    const shared = mainStore.pendingShare;
    if (shared) {
      const resolved = applySharedVariable(shared, data, registry.data);
      // `dt` is the one field with no usable fallback — without an instant
      // there is nothing to render — so a payload that can't resolve one drops
      // through to the cold-start default below.
      if (resolved && resolved.patch.var && resolved.patch.dt) {
        mainStore.updateSelectedVariable(resolved.patch);
        for (const issue of resolved.issues) {
          mainStore.pushSnack({ color: 'warning', text: `Shared view: ${issue}.` });
        }
        return;
      }
      if (resolved?.issues.length) {
        for (const issue of resolved.issues) {
          mainStore.pushSnack({ color: 'warning', text: `Shared view: ${issue} — falling back to the default.` });
        }
      }
    }

    if (data.length > 0) {
      const varId = 'temperature';
      const varMeta = data.find((v: any) => v.var === varId);
      const source = varMeta?.source ?? '';
      const dts = varMeta?.dts ?? [];
      const precision = varMeta?.precision || 0.1;
      const depthNc = (varMeta?.depths && varMeta.depths.length > 0) ? varMeta.depths[0] : 0.5;
      const depth = formatDepthLabel(depthNc);
      const colormap = varMeta?.colormap ?? null;
      const colormapMin = varMeta?.colormapMin ?? null;
      const colormapMax = varMeta?.colormapMax ?? null;
      if (dts.length > 0) {
        mainStore.updateSelectedVariable({
          var: varId,
          source: source,
          dt: moment.utc(dts[dts.length - 1]),
          depth: depth,
          depth_nc: depthNc,
          precision: precision,
          colormap: colormap,
          colormapMin: colormapMin,
          colormapMax: colormapMax
        });
      }
    }


  } catch (e) {
    console.error('Failed to fetch variables:', e);
  }
}


async function getColormaps() {
  try {
    const r = await axios.get(`${apiBaseUrl}/colormaps`);
    const list = r.data;
    const map: Record<string, any> = {};
    for (const c of list) map[c.name] = c;
    // colormaps.value = map;
    mainStore.setColormaps(map);
    return map;
  } catch (e) {
    console.error('Failed to fetch colormaps:', e);
    mainStore.setColormaps({});
    return {};
  }
}
</script>

<style scoped>
/* Fonts and base type live in assets/css/main.css with the other tokens. */
.app-header {
  display: flex;
  align-items: center;
  gap: 12px;
  height: 36px;
  padding: 0 12px 0 14px;
  flex-shrink: 0;
  background: var(--ui-bg-muted);
  border-bottom: 1px solid var(--ui-border);
}

.app-brand {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-right: 12px;
}

.app-brand__name {
  font-weight: 600;
  font-size: 13.5px;
  letter-spacing: 0.02em;
}

.app-brand__ver {
  font-size: 11px;
  color: var(--ui-text-muted);
}

.app-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 2px 8px 2px 14px;
  font-size: 13px;
  flex-shrink: 0;
  border-bottom: 1px solid var(--ui-border);
}

.app-banner--info { background: color-mix(in oklab, var(--oe-sensor) 14%, var(--ui-bg-muted)); }
.app-banner--warning { background: color-mix(in oklab, var(--oe-model) 18%, var(--ui-bg-muted)); }

.partner-link {
  display: flex;
  align-items: center;
  margin-left: 8px;
  padding-left: 12px;
  border-left: 1px solid var(--ui-border);
}

/* The partner mark sits quietly in the corner rather than centre stage. */
.partner-logo {
  height: 20px;
  opacity: 0.7;
  transition: opacity 0.2s;
}

.partner-link:hover .partner-logo {
  opacity: 1;
}
</style>