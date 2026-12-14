<template>
  <!-- Tab strip atop the footer: top-level views, each a footer pane. All write the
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
  { value: 'explore' as const, label: 'Explore', disabled: false, title: 'The clicked point over time' },
  { value: 'crossSection' as const, label: 'Cross-section', disabled: false, title: 'Depth along a line you draw' },
  { value: 'area' as const, label: 'Area', disabled: false, title: 'Every visible observation inside a circle you draw' },
  { value: 'analysis' as const, label: 'Analysis', disabled: false, title: 'Trends, extremes and climatology at the clicked point or sensor' },
  { value: 'comparison' as const, label: 'Comparison', disabled: !hasSensor.value, title: hasSensor.value ? 'Compare the model against the selected observations' : 'Select a sensor, glider or Argo float first' },
].filter(t => t.value !== 'area' || mainStore.features.area))
</script>

<style scoped>
.app-nav {
  display: flex;
  align-items: stretch;
  height: 100%;
  gap: 2px;
}

.app-nav__item {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 0 14px;
  font-size: 13px;
  font-weight: 500;
  color: var(--ui-text-muted);
  border-radius: 6px 6px 0 0;
  cursor: pointer;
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

/* Folder tab: same fill as the pane below, so it reads as joined to it. */
.app-nav__item--active,
.app-nav__item--active:hover:not([aria-disabled="true"]) {
  color: var(--ui-text-highlighted);
  background: var(--ui-bg-muted);
  box-shadow: inset 0 2px 0 var(--ui-primary), 1px 0 0 var(--ui-border), -1px 0 0 var(--ui-border);
  margin-bottom: -1px;
}

.app-nav__item:focus-visible {
  outline: 2px solid var(--ui-primary);
  outline-offset: -2px;
}
</style>
