<template>
  <UPopover v-model:open="open" :content="{ side: 'bottom', align: 'end' }">
    <UTooltip text="Colour range and palette, shared with the map">
      <UButton size="xs" variant="ghost" color="neutral" icon="i-mdi-tune-variant" aria-label="Colour settings" />
    </UTooltip>
    <template #content>
      <ColorbarSettings @close="open = false" />
    </template>
  </UPopover>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import ColorbarSettings from '../colorbarSettings.vue'

/** The heatmap counterpart of the map's Colour settings: the same panel, editing the one shared range. */
const open = ref(false)
</script>
