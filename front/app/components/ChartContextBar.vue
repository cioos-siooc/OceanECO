<template>
  <div class="chart-context-bar">
    <template v-for="(item, i) in items" :key="item.label">
      <UTooltip :text="item.title" :disabled="!item.title">
        <span class="ctx-item" :class="`ctx-item--${item.tone ?? 'normal'}`">
          <span class="ctx-label">{{ item.label }}</span>
          <!-- A pane may make an item editable by passing a slot named after it
               (lowercased label, e.g. #point): the value becomes its own trigger. -->
          <slot :name="item.label.toLowerCase()" :item="item">
            <button v-if="item.action" type="button" class="ctx-edit" @click="item.action">{{ item.value }}</button>
            <span v-else class="ctx-value">{{ item.value }}</span>
          </slot>
        </span>
      </UTooltip>
      <span v-if="i < items.length - 1" class="ctx-sep">&middot;</span>
    </template>
  </div>
</template>

<script setup lang="ts">
/**
 * Readout of what a chart is actually plotting — field, depth,
 * datetime range, coordinate(s) — as opposed to selectedInfo.vue's map-corner
 * box, which only ever describes the map's current raster layer. The two can
 * legitimately disagree: a depth-time heatmap plots every depth against one
 * map depth layer, and Cross-Section plots a whole line against one map point
 * — each pane passes only the items that apply to what it's showing.
 *
 * Depth in particular is never shown unlabelled here. A chart can carry a
 * model depth and a sensor depth at once (a deep-ocean mooring at 1257 m
 * overlaid on a model level at 442 m), and one bare "Depth 442 m" beside a
 * line drawn from the other source reads as a contradiction — so callers pass
 * one item per source and let `tone` mark the one that has nothing to draw.
 */
export type ContextItem = {
  label: string
  value: string
  /** 'muted' = present but empty; 'warn' = the reason the chart looks wrong. */
  tone?: 'normal' | 'muted' | 'warn'
  /** Native tooltip for the long-form explanation the bar has no room for. */
  title?: string
  /** Renders the value as a button that fixes what the item reports (e.g. a depth with no readings). */
  action?: () => void
}

defineProps<{ items: ContextItem[] }>()
</script>

<style scoped>
.chart-context-bar {
  display: flex; align-items: center; flex-wrap: wrap; gap: 10px;
  margin-bottom: 6px; padding: 4px 10px; min-height: 26px;
  background: rgba(255,255,255,0.03); border-radius: 4px; font-size: 11.5px;
}
/* centre, not baseline: a slotted control (Explore's range chevrons) has no text baseline. */
.ctx-item { display: flex; align-items: center; gap: 5px; }
.ctx-label { color: rgba(255,255,255,0.4); font-size: 11px; }
.ctx-value { color: rgba(255,255,255,0.75); font-variant-numeric: tabular-nums; }
.ctx-item--muted .ctx-value { color: rgba(255,255,255,0.4); font-style: italic; }
.ctx-item--warn .ctx-label { color: var(--oe-warn); opacity: 0.65; }
.ctx-item--warn .ctx-value, .ctx-item--warn .ctx-edit { color: var(--oe-warn); }
.ctx-sep { color: rgba(255,255,255,0.2); }
</style>

<style>
/* Unscoped: the triggers are slot content nested inside the pane's own popover
   components, which :slotted() does not reach.
   Editable values: a bordered chip with an icon, so it reads
   as a control at first sight, not only once hovered. */
.ctx-edit {
  display: inline-flex; align-items: center; gap: 5px; padding: 1px 7px; margin-block: -2px;
  color: rgba(255,255,255,0.85); font-variant-numeric: tabular-nums; cursor: pointer;
  background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.16); border-radius: 4px;
  transition: background-color .12s, border-color .12s, color .12s;
}
.ctx-edit:hover, .ctx-edit:focus-visible {
  color: #fff; background: rgba(255,255,255,0.1); border-color: rgba(255,255,255,0.35);
}
.ctx-edit-icon { width: 12px; height: 12px; opacity: 0.6; }
</style>
