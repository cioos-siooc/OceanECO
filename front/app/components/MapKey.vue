<template>
  <!-- What each marker and area means, for the layers that are on. Opened
       from the toolbar's Data row (MapOverlays.vue). -->
  <div class="key">
    <span class="oe-label">Map key</span>
    <p v-if="!rows.length" class="text-xs text-muted">Turn on a data layer to see its markers.</p>
    <ul v-else class="key__list">
      <li v-for="r in rows" :key="r.label" class="key__row">
        <!-- eslint-disable-next-line vue/no-v-html -- our own SVG from utils/mapMarkers -->
        <span class="key__swatch" v-html="r.svg" />
        <span>{{ r.label }}</span>
      </li>
    </ul>
    <template v-if="hasStatus">
      <span class="oe-label mt-1">Fill</span>
      <ul class="key__list">
        <li class="key__row"><span class="key__chip" :style="{ background: chart.sensor, borderColor: MARKER_INK }" />Filled: reporting now</li>
        <li class="key__row"><span class="key__chip" :style="{ borderColor: chart.sensor, borderWidth: '2px' }" />Hollow: past data only</li>
      </ul>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";

import { chart } from "../config/palette";
import { useMainStore } from "../stores/main";
import { areaSvg, castSvg, MARKER_INK, markerSvg, siteSvg } from "../utils/mapMarkers";

const mainStore = useMainStore();

const CLUSTER_SVG = `<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32">
  <circle cx="16" cy="16" r="12" fill="${chart.sensor}" fill-opacity="0.25" stroke="${chart.sensor}" stroke-width="2"/>
  <text x="16" y="20" text-anchor="middle" font-size="11" font-family="sans-serif" fill="#d4d9de">12</text></svg>`;

const rows = computed(() => [
  ...(mainStore.showSensorLayer ? [
    { svg: markerSvg("square", false), label: "Station at a fixed depth" },
    { svg: markerSvg("diamond", false), label: "Profiling station (several depths)" },
  ] : []),
  ...(mainStore.showGliderLayer ? [{ svg: markerSvg("triangle", false), label: "Glider, at its latest position" }] : []),
  ...(mainStore.showArgoLayer ? [{ svg: markerSvg("capsule", false), label: "Argo float, at its latest profile" }] : []),
  ...(mainStore.showCastLayer ? [
    { svg: castSvg("ctd"), label: "CTD cast" },
    { svg: castSvg("bottle"), label: "Bottle samples" },
    { svg: CLUSTER_SVG, label: "Several casts: zoom in to split" },
  ] : []),
  ...(mainStore.showProtectedAreas ? [{ svg: areaSvg(), label: "Marine protected or conserved area (hover for its name)" }] : []),
  ...(mainStore.showShellfish ? [{ svg: siteSvg("shellfish"), label: "Shellfish farm" }] : []),
  ...(mainStore.showFinfish ? [{ svg: siteSvg("finfish"), label: "Finfish farm (net pens)" }] : []),
]);

// Casts are one-off samples: only stations, gliders and floats have a live state.
const hasStatus = computed(() => mainStore.showSensorLayer || mainStore.showGliderLayer || mainStore.showArgoLayer);
</script>

<style scoped>
.key {
  display: grid;
  gap: 6px;
  padding: 10px 12px;
  min-width: 220px;
}

.key__list {
  display: grid;
  gap: 4px;
  font-size: 12px;
}

.key__row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.key__swatch {
  display: grid;
  place-items: center;
  width: 20px;
  height: 20px;
}

.key__swatch :deep(svg) {
  width: 20px;
  height: 20px;
}

.key__chip {
  width: 12px;
  height: 12px;
  margin: 0 4px;
  border: 1.5px solid;
}
</style>
