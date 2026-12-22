<template>
  <UTooltip :text="modelled ? `Show ${label} on the map and charts` : `Show ${label} in the charts (no model field for the map)`">
    <button
    type="button"
    class="card"
    :class="{ 'card--on': active }"
    :aria-pressed="active"
    @click="$emit('select')"
  >
    <span class="card__name"><b>{{ label }}</b><span v-if="unit">{{ unit }}</span></span>
    <span class="card__vals oe-num">
      <UTooltip v-if="modelled" :text="`Model at ${modelDepthLabel}`">
        <span class="card__model">{{ modelText }}</span>
      </UTooltip>
      <UTooltip v-else :text="noModelTitle">
        <span class="card__nomodel">No model</span>
      </UTooltip>
      <template v-if="sensorSelected">
        <UTooltip v-if="hasSensor" :text="sensorTitle">
          <span class="card__sensor">{{ sensorText }}</span>
        </UTooltip>
        <UTooltip v-else :text="noSensorTitle">
          <span class="card__none">—</span>
        </UTooltip>
      </template>
    </span>
  </button>
  </UTooltip>
</template>

<script setup lang="ts">
/**
 * One variable in the point snapshot: the model value over the sensor's, each
 * in its series colour, for the map's time, depth and point. A variable the
 * selected model lacks says "No model" in the model's place.
 */
defineProps<{
  label: string
  unit: string
  active: boolean
  /** Whether the selected model has this variable. */
  modelled: boolean
  /** Why there's no model value, when not `modelled`. */
  noModelTitle: string
  modelText: string
  modelDepthLabel: string
  /** Whether a sensor, glider, float or cast is selected at all; without one there's no second line. */
  sensorSelected: boolean
  hasSensor: boolean
  sensorText: string
  sensorTitle: string
  /** Why there's no sensor value, when not `hasSensor`. */
  noSensorTitle: string
}>()

defineEmits<{ select: [] }>()
</script>

<style scoped>
.card {
  display: grid;
  grid-template-rows: auto 1fr;
  min-width: 0;
  padding: 4px 6px;
  text-align: left;
  background: var(--ui-bg-muted);
  border: 1px solid var(--ui-border);
  cursor: pointer;
}

.card:hover {
  background: var(--ui-bg-elevated);
}

.card:focus-visible {
  outline: 2px solid var(--ui-primary);
  outline-offset: -2px;
}

.card--on,
.card--on:hover {
  background: var(--ui-bg-elevated);
  border-color: var(--ui-primary);
}

.card__name {
  display: flex;
  justify-content: space-between;
  gap: 4px;
  font-size: 10.5px;
  color: var(--ui-text-muted);
  white-space: nowrap;
}

.card__name b {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-weight: 500;
  color: var(--ui-text);
}

.card__vals {
  display: grid;
  justify-items: start;
  align-content: center;
  font-size: 12px;
  line-height: 1.25;
  white-space: nowrap;
}

.card__model { color: var(--oe-model); }
.card__sensor { color: var(--oe-sensor); }
.card__none { color: var(--ui-text-dimmed); }
.card__nomodel {
  padding: 0 4px;
  font-size: 10px;
  color: var(--ui-text-dimmed);
  border: 1px solid var(--ui-border-accented);
  border-radius: 3px;
}
</style>
