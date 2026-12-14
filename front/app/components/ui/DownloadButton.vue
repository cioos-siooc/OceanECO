<template>
  <!-- One control per view, not per chart or table: a tab like Extreme Events shows
       a chart and two tables that are all one query's output, and three separate
       download icons would suggest three unrelated things to download. -->
  <!-- The span carries the tooltip: a disabled button gets no hover, and
       "Nothing to download yet" is exactly the disabled case. -->
  <UTooltip :text="paused ? pausedTitle : !hasRows ? 'Nothing to download yet' : datasets.length > 1 ? 'Download data (CSV)' : `Download ${datasets[0]?.label ?? 'data'} (CSV)`">
    <span class="inline-flex" v-bind="$attrs">
      <UDropdownMenu v-if="datasets.length > 1" :items="items" :content="{ align: 'end' }">
        <UButton
          :icon="icon"
          :size="size"
          :variant="variant"
          color="neutral"
          :disabled="!hasRows || paused"
          :aria-label="label ?? 'Download data as CSV'"
        >
          {{ label }}
        </UButton>
      </UDropdownMenu>

      <UButton
        v-else
        :icon="icon"
        :size="size"
        :variant="variant"
        color="neutral"
        :disabled="!hasRows || paused"
        :aria-label="label ?? 'Download data as CSV'"
        @click="run(datasets[0])"
      >
        {{ label }}
      </UButton>
    </span>
  </UTooltip>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { downloadCsv, useCsvExport, type CsvDataset } from '~~/composables/useCsvExport'
import { useMainStore } from '~/stores/main'

// The root is UTooltip, which renders no element: callers' class goes on the span.
defineOptions({ inheritAttrs: false })

const props = withDefaults(defineProps<{
  datasets: CsvDataset[]
  /** Text beside the icon; icon-only when omitted. */
  label?: string
  size?: 'xs' | 'sm' | 'md' | 'lg' | 'xl'
  variant?: 'ghost' | 'soft' | 'subtle' | 'outline' | 'solid'
}>(), {
  label: undefined,
  size: 'sm',
  variant: 'ghost',
})

const icon = 'i-mdi-download'

// The context (point, depth, variable, query window) comes from whichever host
// provided the registry, so callers never thread it through by hand.
const csv = useCsvExport()

const hasRows = computed(() => props.datasets.some(d => d.rows.length > 0))

// Maintenance mode (admin dashboard) pauses downloads while data may be mid-change.
const mainStore = useMainStore()
const paused = computed(() => mainStore.features.maintenance)
const pausedTitle = 'Downloads are paused during maintenance'

function run(dataset?: CsvDataset) {
  if (!dataset?.rows.length || paused.value) return
  downloadCsv(dataset, csv?.context.value ?? null)
}

// Empty datasets stay listed but disabled, so the menu keeps a stable shape as
// data loads instead of items appearing and shifting under the pointer.
const items = computed(() => props.datasets.map(d => ({
  label: d.label,
  icon: 'i-mdi-file-delimited-outline',
  description: d.rows.length ? `${d.rows.length} row${d.rows.length === 1 ? '' : 's'}` : 'No data',
  disabled: !d.rows.length,
  onSelect: () => run(d),
})))
</script>
