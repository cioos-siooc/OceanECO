<template>
  <div class="flex flex-wrap -m-3 time-controls">
    <div class="grow" />
    <UTooltip :text="`Back one ${unitLabel}`"><UButton variant="outline" color="neutral" class="size-[24px] p-0 justify-center shrink-0" :aria-label="`Back one ${unitLabel}`" @click="stepBackward"><UIcon name="i-mdi-skip-previous" class="size-[14px]" /></UButton></UTooltip>
    <UTooltip :text="playing ? 'Pause' : 'Play'">
      <UButton variant="outline" color="neutral" class="size-[24px] p-0 justify-center shrink-0" :aria-label="playing ? 'Pause' : 'Play'" @click="togglePlay">
        <UIcon v-if="!playing" name="i-mdi-play" class="size-[14px]" />
        <UIcon v-else name="i-mdi-pause" class="size-[14px]" />
      </UButton>
    </UTooltip>
    <UTooltip :text="`Forward one ${unitLabel}`"><UButton variant="outline" color="neutral" class="size-[24px] p-0 justify-center shrink-0" :aria-label="`Forward one ${unitLabel}`" @click="stepForward"><UIcon name="i-mdi-skip-next" class="size-[14px]" /></UButton></UTooltip>

    <USeparator orientation="vertical" class="mx-2" style="height: 24px" />

    <UPopover>
  <UTooltip :text="`Speed: x${speed}`"><UButton variant="outline" color="neutral" class="size-[24px] p-0 justify-center shrink-0" :aria-label="`Speed: x${speed}`"><UIcon name="i-mdi-speedometer" class="size-[14px]" /></UButton></UTooltip>
  <template #content>
    <div class="py-1">
            <div
v-for="s in speeds" :key="s" role="button" tabindex="0" class="px-3 py-1 text-sm cursor-pointer hover:bg-elevated"
              @click="setSpeed(s)">
              {{ s }}x
            </div>
          </div>
  </template>
</UPopover>
    <div class="grow" />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onBeforeUnmount } from 'vue';
import moment from 'moment';

import { useMainStore } from '../stores/main'
import { addBins, floorToBin } from '~~/composables/useTimeDepthWindow'
import { useModelSource } from '~~/composables/useModelSource'
const mainStore = useMainStore();
const { stepHours } = useModelSource();

////////////////////////////////////  PROPS & STATE  ///////////////////////////////////

const playing = ref(false);

const speeds = [0.5, 1, 2];
const speed = ref(1);
let timer: number | null = null;
const baseInterval = 1000; // ms between steps at 1x speed

////////////////////////////////  COMPUTED  ///////////////////////////////////

const selectedVariable = computed(() => mainStore.selected_variable);

const selectedDatetime = computed(() => {
  const dt = selectedVariable.value?.dt;
  return dt ? moment.utc(dt) : null;
});

const dts = computed(() => {
  return mainStore.variables.find(v =>  v.source === selectedVariable.value.source && v.var === selectedVariable.value.var)?.dts
    .map(ts => moment.utc(ts))
});

// Bin mode (1H/1D/1M) drives what one "step" means. Lives on the store —
// ExplorePanel's own toggle — since these controls have no window/coverage
// of their own to derive it from.
const binMode = computed(() => mainStore.exploreBinMode);
// Hourly mode steps between real outputs: 4 h apart for LiveOcean.
const unitLabel = computed(() => binMode.value === 'hourly' && stepHours() > 1
  ? `${stepHours()}-hour step`
  : { hourly: 'hour', daily: 'day', monthly: 'month' }[binMode.value]);

///////////////////////////////////  METHODS  ///////////////////////////////////

function currentIndex() {
  const cur = selectedDatetime.value ? selectedDatetime.value.valueOf() : null;
  if (cur === null) return -1;
  // find nearest index
  let best = 0;
  for (let i = 0; i < dts.value.length; i++) {
    if (Math.abs(dts.value[i] - cur) < Math.abs(dts.value[best] - cur)) best = i;
  }
  return best;
}

// Hourly steps to the next/previous *real* model output instant (tiles are
// keyed to actual ERDDAP timestamps, not a clean top-of-hour grid) — daily/
// monthly have no such fixed list, so they just add/subtract one calendar
// bin via the same `addBins`/`floorToBin` the depth-section window uses.
// Deliberately unbounded by any chart window: stepping never recentres a
// chart (only an explicit date-picker jump does), so there is nothing here
// for a step to stay inside of.
function stepHourly(dir: 1 | -1) {
  const idx = currentIndex();
  if (idx < 0) return false
  const newIdx = idx + dir
  if (newIdx < 0 || newIdx >= dts.value.length) return false
  mainStore.updateSelectedVariable({ dt: moment.utc(dts.value[newIdx]) });
  return true
}

function stepCoarse(dir: 1 | -1) {
  const cur = selectedDatetime.value;
  if (!cur) return false
  const next = addBins(floorToBin(cur.toDate(), binMode.value), dir, binMode.value);
  // Forward-only cap at the newest synced day (the last hourly timestamp's
  // bin; daily rows are synced with the same dates), not "now" — today has no
  // data, so its tile 404s. Backward is intentionally open-ended: daily/monthly
  // reach back up to two decades and there's no cheap coverage bound here.
  const last = dts.value?.length ? new Date(Math.max(...dts.value)) : new Date();
  if (dir > 0 && next.getTime() > floorToBin(last, binMode.value).getTime()) return false
  mainStore.updateSelectedVariable({ dt: moment.utc(next) });
  return true
}

function stepForward() {
  return binMode.value === 'hourly' ? stepHourly(1) : stepCoarse(1);
}

function stepBackward() {
  return binMode.value === 'hourly' ? stepHourly(-1) : stepCoarse(-1);
}

function setSpeed(s: number) {
  speed.value = s;
  if (playing.value) restartTimer();
}

function startTimer() {
  stopTimer();
  const interval = Math.max(50, baseInterval / (speed.value || 1));
  timer = window.setInterval(() => {
    if (!stepForward()) togglePlay();
  }, interval) as unknown as number;
}
function stopTimer() {
  if (timer != null) { clearInterval(timer); timer = null; }
}

function restartTimer() { startTimer(); }

function togglePlay() {
  playing.value = !playing.value;
  if (playing.value) startTimer(); else stopTimer();
}

// Published so index.vue can hold back the map-layer spinner during playback.
watch(playing, (p) => mainStore.setTimePlaying(p));

onBeforeUnmount(() => {
  stopTimer();
  if (playing.value) mainStore.setTimePlaying(false);
});
</script>

<style scoped>
.time-controls {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0;
  padding: 0;
}
</style>
