<template>
  <UPopover v-model:open="open" arrow :content="{ side: 'bottom' }">
    <!-- The trigger: a ChartContextBar value (Cross-Section's Datetime). -->
    <slot />
    <template #content>
      <div class="bg-elevated rounded-lg">
        <UCalendar
          v-model="pickedCalendarDate" :min-value="minCalendarDate" :max-value="maxCalendarDate"
          :is-date-disabled="isCalendarDateDisabled" />
        <div class="flex items-center gap-2 px-2 py-2">
          <div class="grow" />
          <UButton variant="outline" color="neutral" @click="cancel">Cancel</UButton>
          <UButton color="primary" @click="confirm">OK</UButton>
        </div>
      </div>
    </template>
  </UPopover>
</template>

<script setup lang="ts">
/**
 * Jump the map's clock (`selected_variable.dt`) to a picked day. Unlike
 * ExplorePanel's range picker, it recentres no chart window — there is none.
 */
import { ref, computed } from 'vue'
import moment from 'moment'
import { useMainStore } from '../../stores/main'
import { floorToBin } from '~~/composables/useTimeDepthWindow'
import { toCalendarDate, fromCalendarDate } from '~~/composables/useCalendarDate'

const mainStore = useMainStore()
const open = ref(false)
const pickedDate = ref<Date | null>(null)

// UCalendar speaks CalendarDate; the rest of this component keeps working in
// Date. See composables/useCalendarDate.ts for why the boundary sits here.
const pickedCalendarDate = computed({
  get: () => toCalendarDate(pickedDate.value),
  set: (v) => { pickedDate.value = fromCalendarDate(v) },
})

const selectedVariable = computed(() => mainStore.selected_variable)
const dts = computed(() => mainStore.variables
  .find(v => v.source === selectedVariable.value.source && v.var === selectedVariable.value.var)?.dts
  .map(ts => moment.utc(ts)))
const binMode = computed(() => mainStore.exploreBinMode)

// Only hourly is bounded by a known timestamp list — daily/monthly reach back
// far further (up to two decades) than that list covers, so the picker stays
// unrestricted in those modes rather than falsely limiting it to the hourly
// window.
const bound = (pick: (...xs: number[]) => number) => computed(() => {
  if (binMode.value !== 'hourly' || !dts.value?.length) return undefined
  return toCalendarDate(moment.utc(pick(...dts.value.map(d => d.valueOf()))).format('YYYY-MM-DD')) ?? undefined
})
const minCalendarDate = bound(Math.min)
const maxCalendarDate = bound(Math.max)

function isCalendarDateDisabled(d: { year: number, month: number, day: number }) {
  if (binMode.value !== 'hourly') return false
  if (!dts.value) return true
  const time = moment.utc(new Date(d.year, d.month - 1, d.day)).valueOf()
  return !dts.value.some(dt => Math.abs(dt.valueOf() - time) < 12 * 3600 * 1000) // within 12 hours of any timestamp
}

function confirm() {
  const picked = pickedDate.value
  if (!picked) return
  if (binMode.value === 'hourly') {
    // The closest real model output instant to the picked day.
    const list = dts.value ?? []
    const target = moment.utc(picked).valueOf()
    let best = -1
    for (let i = 0; i < list.length; i++) {
      if (best < 0 || Math.abs(list[i]!.valueOf() - target) < Math.abs(list[best]!.valueOf() - target)) best = i
    }
    if (best >= 0) mainStore.updateSelectedVariable({ dt: moment.utc(list[best]) })
  } else {
    // The calendar hands back a Date via its LOCAL Y/M/D getters — carry the
    // calendar day across via UTC construction (not moment.utc(picked)
    // directly, which would reinterpret the same instant at the browser's UTC
    // offset and drift the day), matching useTimeDepthWindow's own picker.
    const centreUTC = new Date(Date.UTC(picked.getFullYear(), picked.getMonth(), picked.getDate()))
    mainStore.updateSelectedVariable({ dt: moment.utc(floorToBin(centreUTC, binMode.value)) })
  }
  open.value = false
}

function cancel() {
  pickedDate.value = null
  open.value = false
}
</script>
