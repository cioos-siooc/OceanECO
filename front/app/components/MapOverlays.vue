<template>
  <!-- Map controls, grouped: one row per group, related buttons side by side.
       Each button's name is in its tooltip; the row caption says what the
       group is for. -->
  <div class="tb">
    <div class="tb__row">
      <span class="tb__cap">Panel</span>
      <UTooltip text="Show or hide the left panel" :content="{ side: 'right' }">
        <button
type="button" class="tb__btn" :class="{ 'tb__btn--on': isControlPanelOpen }"
          aria-label="Left panel" :aria-pressed="isControlPanelOpen" @click="mainStore.toggleIsControlPanelOpen">
          <UIcon name="i-mdi-dock-left" class="size-[15px]" />
        </button>
      </UTooltip>
    </div>

    <div class="tb__row">
      <span class="tb__cap">Data</span>
      <UTooltip v-for="b in dataLayerButtons" :key="b.label" :text="b.label" :content="{ side: 'bottom' }">
        <button type="button" class="tb__btn" :class="{ 'tb__btn--on': b.on }" :aria-label="b.label" :aria-pressed="b.on" @click="b.toggle">
          <!-- eslint-disable-next-line vue/no-v-html -- our own SVG from utils/mapMarkers -->
          <span v-if="b.svg" class="tb__marker" v-html="b.svg" />
          <UIcon v-else :name="b.icon!" class="size-[15px]" />
        </button>
      </UTooltip>
      <span class="tb__sep" aria-hidden="true" />
      <UPopover :content="{ side: 'bottom', align: 'start' }">
        <UTooltip text="Map key" :content="{ side: 'bottom' }">
          <button type="button" class="tb__btn" aria-label="Map key">
            <UIcon name="i-mdi-help" class="size-[15px]" />
          </button>
        </UTooltip>
        <template #content>
          <MapKey />
        </template>
      </UPopover>
    </div>

    <div class="tb__row">
      <span class="tb__cap">Context</span>
      <UTooltip v-for="b in contextLayerButtons" :key="b.label" :text="b.label" :content="{ side: 'bottom' }">
        <button type="button" class="tb__btn" :class="{ 'tb__btn--on': b.on }" :aria-label="b.label" :aria-pressed="b.on" @click="b.toggle">
          <!-- eslint-disable-next-line vue/no-v-html -- our own SVG from utils/mapMarkers -->
          <span class="tb__marker" v-html="b.svg" />
        </button>
      </UTooltip>
      <span class="tb__sep" aria-hidden="true" />
      <UPopover v-model:open="siteSearchOpen" :content="{ side: 'bottom', align: 'start' }">
        <UTooltip text="Find a farm or protected area" :content="{ side: 'bottom' }">
          <button type="button" class="tb__btn" aria-label="Find a farm or protected area">
            <UIcon name="i-mdi-magnify" class="size-[15px]" />
          </button>
        </UTooltip>
        <template #content>
          <SiteSearch @done="siteSearchOpen = false" />
        </template>
      </UPopover>
    </div>

    <div class="tb__row">
      <span class="tb__cap">Basemap</span>
      <UTooltip v-for="b in layerButtons" :key="b.label" :text="b.label" :content="{ side: 'bottom' }">
        <button type="button" class="tb__btn" :class="{ 'tb__btn--on': b.on }" :aria-label="b.label" :aria-pressed="b.on" @click="b.toggle">
          <component :is="b.component" v-if="b.component" />
          <UIcon v-else :name="b.icon!" class="size-[15px]" />
        </button>
      </UTooltip>
    </div>

    <div class="tb__row">
      <span class="tb__cap">Readout</span>
      <UTooltip v-for="b in readoutButtons" :key="b.label" :text="b.label" :content="{ side: 'bottom' }">
        <button type="button" class="tb__btn" :class="{ 'tb__btn--on': b.on }" :aria-label="b.label" :aria-pressed="b.on" @click="b.toggle">
          <component :is="b.component" v-if="b.component" />
          <UIcon v-else :name="b.icon!" class="size-[15px]" />
        </button>
      </UTooltip>
    </div>

    <div class="tb__row">
      <span class="tb__cap">Colour</span>
      <UTooltip :text="mainStore.unmodelled ? 'No model field on the map to fit' : 'Fit the colour range to the visible data'" :content="{ side: 'bottom' }">
        <!-- The span lets the tooltip show while the button is disabled. -->
        <span class="inline-flex">
          <button type="button" class="tb__btn" aria-label="Auto colour range" :disabled="autoRangeUnavailable" @click="autorange">
            <IconsAutorange />
          </button>
        </span>
      </UTooltip>
      <UTooltip :text="mainStore.unmodelled ? 'No model field on the map to colour' : 'Colour settings'" :content="{ side: 'bottom' }">
        <span class="inline-flex">
          <button
            type="button" class="tb__btn" :class="{ 'tb__btn--on': showColorbarSettings }" aria-label="Colour settings" :disabled="mainStore.unmodelled"
            :aria-pressed="showColorbarSettings" @click="showColorbarSettings = !showColorbarSettings">
            <UIcon name="i-mdi-tune-variant" class="size-[15px]" />
          </button>
        </span>
      </UTooltip>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, resolveComponent, watch, type Component } from "vue";

import { useMainStore } from "../stores/main";
import { areaSvg, castSvg, fieldSvg, markerSvg, siteSvg } from "../utils/mapMarkers";

const mainStore = useMainStore();

const siteSearchOpen = ref(false);

const emit = defineEmits<{
  (e: "autorange"): void;
}>();

////////////////////////////////////// COMPUTED //////////////////////////////////////

const showColorbarSettings = computed({
  get: () => mainStore.showColorbarSettings,
  set: (val: boolean) => mainStore.setShowColorbarSettings(val),
});

const selectedVariableName = computed(() => mainStore.selected_variable.var);

// Nothing to set colours for without a field.
watch(() => mainStore.unmodelled, (u) => { if (u) showColorbarSettings.value = false; });


const showModelLayer = computed(() => mainStore.showModelLayer);

const showBathymetryContours = computed(() => mainStore.showBathymetryContours);

const showMapLabels = computed(() => mainStore.showMapLabels);

const showSatellite = computed(() => mainStore.showSatellite);

const showCursorCoords = computed(() => mainStore.showCursorCoords);

const showCursorValue = computed(() => mainStore.showCursorValue);

const isControlPanelOpen = computed(() => mainStore.isControlPanelOpen);

const autoRangeUnavailable = computed(() =>
  !selectedVariableName.value || selectedVariableName.value === "bathymetry" || mainStore.unmodelled || mainStore.autoRangeDisabled
);

type ToolButton = { label: string; on: boolean; toggle: () => void; icon?: string; svg?: string; component?: Component | string };

// Icons components are auto-imported globally (components/icons/*).
const contourIcon = resolveComponent("IconsContour");
const profileIcon = resolveComponent("IconsProfile");

// Data on the map: the model raster and each observation kind, the latter
// drawn as their own map markers. Argo and Casts appear once they've loaded,
// as the left panel's tabs do.
const dataLayerButtons = computed<ToolButton[]>(() => [
  { label: "Model layer", svg: fieldSvg(), on: showModelLayer.value, toggle: () => mainStore.setShowModelLayer(!showModelLayer.value) },
  { label: "Stations", svg: markerSvg("square", false), on: mainStore.showSensorLayer, toggle: () => mainStore.setShowSensorLayer(!mainStore.showSensorLayer) },
  ...(mainStore.features.gliders ? [{ label: "Gliders", svg: markerSvg("triangle", false), on: mainStore.showGliderLayer, toggle: () => mainStore.setShowGliderLayer(!mainStore.showGliderLayer) }] : []),
  ...(mainStore.gliders.some(g => g.kind === "argo")
    ? [{ label: "Argo floats", svg: markerSvg("capsule", false), on: mainStore.showArgoLayer, toggle: () => mainStore.setShowArgoLayer(!mainStore.showArgoLayer) }]
    : []),
  ...(mainStore.features.casts && mainStore.castYears.length
    ? [{ label: "Ship casts", svg: castSvg("ctd"), on: mainStore.showCastLayer, toggle: () => mainStore.setShowCastLayer(!mainStore.showCastLayer) }]
    : []),
]);

// Reference layers: context under the observations, not data.
const contextLayerButtons = computed<ToolButton[]>(() => [
  { label: "Protected areas", svg: areaSvg(), on: mainStore.showProtectedAreas, toggle: () => mainStore.setShowProtectedAreas(!mainStore.showProtectedAreas) },
  { label: "Shellfish farms", svg: siteSvg("shellfish"), on: mainStore.showShellfish, toggle: () => mainStore.setShowShellfish(!mainStore.showShellfish) },
  { label: "Finfish farms", svg: siteSvg("finfish"), on: mainStore.showFinfish, toggle: () => mainStore.setShowFinfish(!mainStore.showFinfish) },
]);

const layerButtons = computed<ToolButton[]>(() => [
  { label: "Bathymetry contours", component: contourIcon, on: showBathymetryContours.value, toggle: () => mainStore.setShowBathymetryContours(!showBathymetryContours.value) },
  { label: "Map labels", icon: "i-mdi-format-text", on: showMapLabels.value, toggle: () => mainStore.setShowMapLabels(!showMapLabels.value) },
  { label: "Photo basemap", icon: "i-mdi-image-filter-hdr", on: showSatellite.value, toggle: () => mainStore.setShowSatellite(!showSatellite.value) },
]);

const readoutButtons = computed<ToolButton[]>(() => [
  { label: "Cursor coordinates", icon: "i-mdi-crosshairs-gps", on: showCursorCoords.value, toggle: () => mainStore.setShowCursorCoords(!showCursorCoords.value) },
  { label: "Cursor value", icon: "i-mdi-eyedropper", on: showCursorValue.value, toggle: () => mainStore.setShowCursorValue(!showCursorValue.value) },
  // Area hides the profile drawer (index.vue), so no toggle there.
  ...(mainStore.activeBottomTab === "area"
    ? []
    : [{ label: "Vertical profile", component: profileIcon, on: mainStore.isVerticalProfileOpen, toggle: () => mainStore.toggleIsVerticalProfileOpen() }]),
]);

////////////////////////////////////// METHODS //////////////////////////////////////

function autorange() {
  mainStore.setAutoRangeDisabled(true);
  emit("autorange");
}

</script>

<style scoped>
.tb {
  display: grid;
  gap: 4px;
  justify-items: start;
}

.tb__row {
  display: flex;
  align-items: stretch;
  background: rgba(19, 22, 26, 0.94);
  border: 1px solid var(--ui-border);
}

.tb__cap {
  width: 58px;
  padding-left: 7px;
  display: flex;
  align-items: center;
  font-size: 9.5px;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--ui-text-muted);
}

/* Splits data layers from basemap layers; the next button's own border-left
   completes the double rule. */
.tb__sep {
  width: 3px;
  border-left: 1px solid var(--ui-border-accented);
}

.tb__btn {
  width: 30px;
  height: 28px;
  display: grid;
  place-items: center;
  border-left: 1px solid var(--ui-border);
  color: var(--ui-text-muted);
  cursor: pointer;
}

/* Marker icons keep their map colours; off, they fade like the other icons. */
.tb__marker {
  display: grid;
  opacity: 0.45;
}

.tb__btn .tb__marker :deep(svg) {
  width: 18px;
  height: 18px;
}

.tb__btn--on .tb__marker,
.tb__btn:hover .tb__marker {
  opacity: 1;
}

/* Custom SVG icons (contour, profile, autorange) size themselves. */
.tb__btn :deep(svg) {
  width: 15px;
  height: 15px;
}

.tb__btn:hover:not(:disabled) {
  color: var(--ui-text);
  background: var(--ui-bg-elevated);
}

.tb__btn--on {
  color: var(--ui-primary);
  background: var(--ui-bg-elevated);
  box-shadow: inset 0 -2px 0 var(--ui-primary);
}

.tb__btn:disabled {
  color: var(--ui-text-dimmed);
  cursor: not-allowed;
}

.tb__btn:focus-visible {
  outline: 2px solid var(--ui-primary);
  outline-offset: -2px;
}
</style>
