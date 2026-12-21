<template>
  <div class="colorbar readout">
    <UAlert
      v-if="mapLayerNotice"
      class="layer-notice"
      color="warning"
      variant="solid"
      icon="i-mdi-alert-outline"
      :title="mapLayerNotice"
      :close="true"
      @update:open="mainStore.mapLayerNotice = null"
    />

    <!-- Says whose depth this is. Without it the box reads as a description
         of whatever the user just clicked, and a sensor at 1257 m sitting
         beside a model level at 441.5 m looks like a contradiction rather
         than two different things. This box only ever describes the raster
         layer the map is painting. -->
    <div class="readout__head">Model layer · {{ sourceLabel() }}</div>
    <div class="readout__grid oe-tnum">
      <span class="k">Field</span><span v-if="mainStore.unmodelled" class="layer-empty">none ({{ nameOf(selectedVariable.var) }} isn't modelled)</span><span v-else>{{ variableLabel(selectedVariable.var) }}</span>
      <span class="k">Time</span><span>{{ formattedDt }}<UTooltip v-if="forecast" text="Forecast: a model prediction for a time still to come">
        <span class="readout__fc">forecast</span>
      </UTooltip></span>
      <span class="k">Depth</span><span>{{ selectedVariable.depth }}{{ selectedVariable.depth && !isNaN(Number(selectedVariable.depth)) ? ' m' : '' }}</span>
      <!-- The layer is as empty as the chart at a point the model does not
           reach; saying so here stops the depth above from looking like a
           reading taken at the selected location. -->
      <template v-if="outsideDomain"><span class="k">Point</span><span class="layer-empty">no model data here</span></template>
    </div>

    <!-- Only set once a tile request outlasts index.vue's show delay, so fast
         tiles and smooth playback never flash it. -->
    <div v-if="mapLayerLoading" class="loading-glow" role="status" aria-label="Updating map layer">
      <div class="loading-ring" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, watch } from 'vue';
import moment from 'moment';

import { useMainStore } from '../stores/main'

import { useVariableRegistry } from '~~/composables/useVariableRegistry'
import { useObsVariable } from '~~/composables/useObsVariable'
import { utc2pst } from '~~/composables/useUTC2PST'
import { useModelSource } from '~~/composables/useModelSource'
const mainStore = useMainStore();
const { variableLabel } = useVariableRegistry()
const { nameOf } = useObsVariable()
const { sourceLabel, isForecast } = useModelSource()

////////////////////////////////////// COMPUTED //////////////////////////////////////

const selectedVariable = computed(() => mainStore.selected_variable);

// Reported by whichever pane last fetched for the selected point (see
// stores/main.ts's `modelDomain`). Null means "not established" — treated as
// in-domain, so the normal case is never labelled as missing data.
const outsideDomain = computed(() => mainStore.modelDomain?.inDomain === false);

const mapLayerLoading = computed(() => mainStore.mapLayerLoading);

const forecast = computed(() => isForecast(selectedVariable.value.dt?.valueOf()));
// Each new notice restarts the auto-dismiss timer.
const mapLayerNotice = computed(() => mainStore.mapLayerNotice);
let noticeTimer: ReturnType<typeof setTimeout> | undefined;
watch(mapLayerNotice, (text) => {
  clearTimeout(noticeTimer);
  if (text) noticeTimer = setTimeout(() => { mainStore.mapLayerNotice = null; }, 10000);
});

// selected_variable.dt is a real model instant in hourly mode (PST display
// makes sense there), but a UTC calendar-day/month bin start in daily/monthly
// mode (see ExplorePanel.vue's onCellClick) — shifting those to PST can roll
// them onto the wrong day, so daily/monthly stay in UTC and drop the
// time-of-day component that bin doesn't actually have.
const formattedDt = computed(() => {
  const dt = selectedVariable.value.dt;
  if (!dt) return '';
  if (mainStore.exploreBinMode === 'monthly') return moment.utc(dt).format('MMM YYYY');
  if (mainStore.exploreBinMode === 'daily') return moment.utc(dt).format('ddd MMM DD, YYYY');
  return utc2pst(moment(dt));
});

////////////////////////////////////// METHODS //////////////////////////////////////

</script>

<style scoped>
.colorbar {
  position: absolute;
  width: fit-content;
  max-width: 280px;
  transition: left 0.3s ease;
  padding: 7px 10px;
  background: rgba(19, 22, 26, 0.94);
  border: 1px solid var(--ui-border);
  font-size: 11.5px;
  color: var(--ui-text);
}

.readout__fc {
  margin-left: 6px;
  padding: 0 4px;
  border: 1px solid var(--oe-warn);
  color: var(--oe-warn);
  font-size: 10px;
}

.readout__head {
  font-size: 11px;
  font-weight: 500;
  color: var(--ui-text-muted);
  margin-bottom: 4px;
}

.readout__grid {
  display: grid;
  grid-template-columns: auto auto;
  gap: 2px 12px;
}

.readout__grid .k {
  color: var(--ui-text-muted);
  font-size: 11px;
}

/* A bright arc chasing around the box's border: a rotating conic gradient,
   masked down to a ring so the contents stay untouched. The glow lives on the
   unmasked wrapper — a filter on the ring itself would be masked away too. */
@property --loading-angle {
  syntax: '<angle>';
  inherits: false;
  initial-value: 0deg;
}

.loading-glow {
  position: absolute;
  inset: 0;
  pointer-events: none;
  filter: drop-shadow(0 0 3px #22d3ee) drop-shadow(0 0 6px rgba(34, 211, 238, 0.6));
}

.loading-ring {
  position: absolute;
  inset: 0;
  padding: 2px;
  background: conic-gradient(from var(--loading-angle), transparent 0 55%, #22d3ee 85%, #e0fbff 97%, transparent 100%);
  -webkit-mask: linear-gradient(#000 0 0) content-box, linear-gradient(#000 0 0);
  -webkit-mask-composite: xor;
  mask: linear-gradient(#000 0 0) content-box exclude, linear-gradient(#000 0 0);
  animation: map-layer-loading 1.4s linear infinite;
}

@keyframes map-layer-loading {
  to { --loading-angle: 360deg; }
}

.layer-notice {
  position: absolute;
  left: 0;
  bottom: calc(100% + 8px);
  width: 280px;
  font-family: initial;
}

.layer-empty {
  color: var(--ui-primary);
}
</style>