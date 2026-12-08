<template>
  <UTooltip :text="`Fit the colour range to the visible cells (2nd–98th percentile)${fit ? '' : '; the map follows'}`">
    <UButton size="xs" variant="ghost" color="neutral" aria-label="Auto colour range" @click="(fit ?? autoFit)(values())">
      <IconsAutorange />
    </UButton>
  </UTooltip>
</template>

<script setup lang="ts">
import { useFieldColorRamp } from '~~/composables/useFieldColorRamp'

/**
 * The heatmap counterpart of the map's Auto Colour: `values` returns the cells now in view, in the display unit.
 * `fit` replaces the map's range fit, for a chart whose variable isn't the map's.
 */
defineProps<{ values: () => (number | null)[], fit?: (values: (number | null)[]) => void }>()
const { autoFit } = useFieldColorRamp()
</script>
