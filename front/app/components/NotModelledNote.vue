<template>
  <!-- Stands in for a model pane while the app's variable has no model field. -->
  <div class="flex flex-col items-center justify-center h-full text-center px-6">
    <UIcon name="i-mdi-layers-off-outline" class="size-[56px] text-gray-500" />
    <div class="text-gray-500 mt-2">
      {{ name }} isn't in {{ sourceLabel(mainStore.selected_variable.source) }}, so there's no model data to show here.
      Pick a modelled variable on the right, <template v-if="sensorHint">select a sensor that measures it, </template>or see its observations in the Area tab.
    </div>
    <UButton class="mt-3" size="xs" color="neutral" variant="outline" icon="i-mdi-circle-outline" @click="mainStore.setActiveBottomTab('area')">
      Open Area
    </UButton>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useMainStore } from '../stores/main'
import { useModelSource } from '~~/composables/useModelSource'
import { useObsVariable } from '~~/composables/useObsVariable'

defineProps<{ sensorHint?: boolean }>()
const mainStore = useMainStore()
const { sourceLabel } = useModelSource()
const { nameOf } = useObsVariable()
const name = computed(() => nameOf(mainStore.selected_variable.var))
</script>
