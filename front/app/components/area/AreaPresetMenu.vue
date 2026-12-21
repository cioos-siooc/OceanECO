<template>
  <!-- model-value null: a pick acts through each item's onSelect, so the trigger always shows `label` -->
  <USelectMenu :model-value="null" :items="items" :size="size" :disabled="disabled" variant="outline" color="neutral"
    leading-icon="i-mdi-vector-polygon" :search-input="{ placeholder: 'Search areas…' }"
    :content="{ align: 'start' }" :ui="{ content: 'max-h-80 w-80' }">
    {{ label }}
  </USelectMenu>
</template>

<script setup lang="ts">
/** Picks a named area (config/areaPresets.ts) into Area slot `index`: the end adds one. */
import { computed, onMounted } from 'vue'
import { useMainStore } from '~/stores/main'
import { AREA_PRESETS, PROTECTED_PRESETS, loadProtectedPresets, type AreaPreset } from '@/config/areaPresets'

const props = withDefaults(defineProps<{ index: number, label?: string, size?: 'xs' | 'sm', disabled?: boolean }>(),
  { label: 'Named area', size: 'xs', disabled: false })
const emit = defineEmits<{ picked: [] }>()
const mainStore = useMainStore()

// The protected areas group appears once their layer file has loaded; without it the inlets still work.
onMounted(() => { loadProtectedPresets().catch(() => {}) })

const pick = (p: AreaPreset) => ({ label: p.name, onSelect: () => { mainStore.setObsAreaPreset(props.index, p.id); emit('picked') } })
const items = computed(() => [
  [{ type: 'label' as const, label: 'Inlets & sounds' }, ...AREA_PRESETS.map(pick)],
  ...(PROTECTED_PRESETS.value.length ? [[{ type: 'label' as const, label: 'Protected areas' }, ...PROTECTED_PRESETS.value.map(pick)]] : []),
])
</script>
