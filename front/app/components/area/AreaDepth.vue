<template>
  <UTooltip text="The cylinder's depth range, shared by every area">
    <span class="inline-flex items-center gap-1.5">
      <span v-if="labelled" class="area-ctl-label">Depth</span>
      <UInputNumber
invert-wheel-change
        :model-value="a.depthMin" :min="0" :max="12000" :step="5" size="xs" class="w-22"
        aria-label="Depth from (m)" @update:model-value="(v) => mainStore.setObsAreaDepth(v ?? 0, a.depthMax)" />
      <span class="text-muted">–</span>
      <UInputNumber
invert-wheel-change
        :model-value="a.depthMax" :min="0" :max="12000" :step="5" size="xs" class="w-22"
        aria-label="Depth to (m)" @update:model-value="(v) => mainStore.setObsAreaDepth(a.depthMin, v ?? a.depthMax)" />
      <span class="text-muted">m</span>
    </span>
  </UTooltip>
</template>

<script setup lang="ts">
/** The Area tab's depth range: one for every area, so it reads and writes the first. */
import { computed } from 'vue'
import { useMainStore } from '~/stores/main'

// Off where the context bar already labels it.
withDefaults(defineProps<{ labelled?: boolean }>(), { labelled: true })

const mainStore = useMainStore()
const a = computed(() => mainStore.obsAreas[0]!)
</script>
