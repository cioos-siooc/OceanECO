<template>
  <UTooltip text="Fit the colour range to the visible cells (2nd–98th percentile); the map follows">
    <UButton size="xs" variant="ghost" color="neutral" aria-label="Auto colour range" @click="autoFit(values())">
      <IconsAutorange />
    </UButton>
  </UTooltip>
</template>

<script setup lang="ts">
import { useFieldColorRamp } from '~~/composables/useFieldColorRamp'

/**
 * The heatmap counterpart of the map's Auto Colour: `values` returns the cells now in view, in the display unit.
 */
defineProps<{ values: () => (number | null)[] }>()
const { autoFit } = useFieldColorRamp()
</script>
