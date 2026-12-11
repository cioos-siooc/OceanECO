<template>
  <UDropdownMenu :items="items" :content="{ align: 'start' }" :ui="{ content: 'max-h-80' }">
    <UButton variant="outline" color="neutral" :size="size" leading-icon="i-mdi-vector-polygon" trailing-icon="i-mdi-chevron-down" :disabled="disabled">
      {{ label }}
    </UButton>
  </UDropdownMenu>
</template>

<script setup lang="ts">
/** Picks a named area (config/areaPresets.ts) into Area slot `index`: the end adds one. */
import { computed } from 'vue'
import { useMainStore } from '~/stores/main'
import { AREA_PRESETS } from '@/config/areaPresets'

const props = withDefaults(defineProps<{ index: number, label?: string, size?: 'xs' | 'sm', disabled?: boolean }>(),
  { label: 'Named area', size: 'xs', disabled: false })
const emit = defineEmits<{ picked: [] }>()
const mainStore = useMainStore()

const items = computed(() => AREA_PRESETS.map(p => ({
  label: p.name,
  onSelect: () => { mainStore.setObsAreaPreset(props.index, p.id); emit('picked') },
})))
</script>
