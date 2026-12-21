<template>
  <!-- Tab rail at the footer's left edge: top-level views, each a footer pane. All write the
       `activeBottomTab` the footer reads. -->
  <nav class="app-nav" aria-label="Views">
    <!-- aria-disabled, not disabled: a disabled button gets no hover, so its
         tooltip (which says why it's unavailable) would never show. -->
    <UTooltip v-for="t in tabs" :key="t.value" :text="t.title">
      <button
        type="button"
        class="app-nav__item"
        :class="{ 'app-nav__item--active': mainStore.activeBottomTab === t.value }"
        :aria-disabled="t.disabled"
        :aria-current="mainStore.activeBottomTab === t.value ? 'page' : undefined"
        @click="!t.disabled && mainStore.setActiveBottomTab(t.value)"
      >
        <UIcon :name="t.icon" class="app-nav__icon" />
        {{ t.label }}
      </button>
    </UTooltip>
  </nav>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useMainStore } from '../stores/main'

const mainStore = useMainStore()

const hasSensor = computed(() => !!mainStore.selectedSensor?.id || !!mainStore.selectedGliderId)

const tabs = computed(() => [
  { value: 'explore' as const, icon: 'i-mdi-chart-line', label: 'Explore', disabled: false, title: 'The clicked point over time' },
  { value: 'crossSection' as const, icon: 'i-mdi-vector-polyline', label: 'Cross-section', disabled: mainStore.unmodelled, title: mainStore.unmodelled ? 'Only for model variables: pick one the selected model has' : 'Depth along a line you draw' },
  { value: 'area' as const, icon: 'i-mdi-selection-ellipse', label: 'Area', disabled: false, title: 'Every visible observation inside a circle you draw' },
  { value: 'analysis' as const, icon: 'i-mdi-sigma', label: 'Analysis', disabled: false, title: 'Trends, extremes and climatology at the clicked point or sensor' },
  { value: 'comparison' as const, icon: 'i-mdi-scale-balance', label: 'Comparison', disabled: !hasSensor.value, title: hasSensor.value ? 'Compare the model against the selected observations' : 'Select a sensor, glider or Argo float first' },
].filter(t => t.value !== 'area' || mainStore.features.area))
</script>

<style scoped>
.app-nav {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.app-nav__item {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  padding: 7px 2px;
  font-size: 11px;
  font-weight: 600;
  line-height: 1.1;
  text-align: center;
  color: var(--ui-text-muted);
  border-radius: 6px;
  cursor: pointer;
}

.app-nav__icon {
  width: 20px;
  height: 20px;
}

.app-nav__item:hover:not([aria-disabled="true"]) {
  color: var(--ui-text);
  background: var(--ui-bg-elevated);
}

.app-nav__item[aria-disabled="true"] {
  /* Readable, not "broken": the tooltip says why it's unavailable. */
  color: var(--ui-text-dimmed);
  cursor: not-allowed;
}

.app-nav__item--active,
.app-nav__item--active:hover:not([aria-disabled="true"]) {
  color: var(--ui-text-highlighted);
  background: color-mix(in oklab, var(--ui-primary) 10%, var(--ui-bg-muted));
}

.app-nav__item:focus-visible {
  outline: 2px solid var(--ui-primary);
  outline-offset: -2px;
}
</style>
