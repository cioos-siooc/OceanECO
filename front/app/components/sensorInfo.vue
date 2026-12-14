<template>
    <div class="sensors">
        <div v-if="sensors.length === 0 && mainStore.gliders.length === 0" class="p-4 text-muted">No sensors found.</div>
        <template v-else>
            <!-- Tabs, search, filters and sort stay pinned; only the list scrolls.
                 Each instrument kind gets a tab; its map layer is switched in the
                 map toolbar's LAYERS row, not here. The two dropdown filters live
                 in a popover so the list starts higher, and the badge says a
                 filter is on while it's shut. -->
            <div class="sensors__head">
                <!-- Above the tabs: the period applies to every instrument kind. -->
                <ObsPeriodFilter />
                <SegmentedControl
v-model="kind" :items="kindItems" size="xs" block class="sensors__kinds"
                    aria-label="Instrument type" />
                <div class="flex items-center gap-1">
                    <UInput v-model="query" icon="i-mdi-magnify" :placeholder="`Search ${kindNoun}`" size="sm" class="grow" />
                    <USelect
v-model="sortMode" :items="sortItems" size="xs" variant="ghost"
                        class="sensors__sort" aria-label="Sort" />
                    <UPopover v-model:open="showFilters" :content="{ side: 'bottom', align: 'end' }">
                        <UTooltip :text="`Filter ${kindNoun}`">
                          <UButton
                            variant="outline"
                            color="neutral"
                            size="sm"
                            class="shrink-0 relative"
                            :class="activeFilterCount ? 'oe-on' : ''"
                            :aria-label="`Filter ${kindNoun}`"
                        >
                            <UIcon name="i-mdi-filter-variant" class="size-[16px]" />
                            <UBadge
                                v-if="activeFilterCount"
                                :label="String(activeFilterCount)"
                                color="primary"
                                size="xs"
                                class="rounded-full absolute -top-1 -right-1 px-1"
                            />
                        </UButton>
                        </UTooltip>
                        <template #content>
                            <div class="p-3 w-[260px] flex flex-col gap-3">
                                <UFormField v-if="organizationOptions.length > 1" label="Organization">
                                    <USelectMenu v-model="orgFilter" :items="organizationOptions" clearable multiple class="w-full" />
                                </UFormField>
                                <UFormField label="Variable">
                                    <USelectMenu v-model="varFilter" :items="variableOptions" label-key="label" value-key="value" clearable multiple class="w-full" />
                                </UFormField>
                                <div class="flex justify-end">
                                    <UButton variant="outline" color="neutral" size="xs" :disabled="!activeFilterCount" @click="clearFilters">
                                        Clear filters
                                    </UButton>
                                </div>
                                <!-- Not a filter: it changes what counts as one sensor
                                     (utils/sensorMerge.ts), so it isn't in the badge count.
                                     Hidden while no listed sensors are redeployments to merge. -->
                                <USeparator v-if="kind === 'stations' && mergeApplies" />
                                <div v-if="kind === 'stations' && mergeApplies" class="flex flex-col gap-2">
                                    <span class="oe-label">Merge deployments</span>
                                    <p class="text-xs text-muted">
                                        Show one operator's redeployments of a site as one sensor when they lie
                                        within this distance and depth of each other. 0 m shows every deployment.
                                    </p>
                                    <div class="grid grid-cols-2 gap-2">
                                        <UFormField label="Within (m)">
                                            <UInputNumber invert-wheel-change v-model="mergeDistance" :min="0" :max="20000" :step="100" size="sm" />
                                        </UFormField>
                                        <UFormField label="Depth ± (m)">
                                            <UInputNumber invert-wheel-change v-model="mergeDepth" :min="0" :max="50" :step="1" size="sm" :disabled="!mergeDistance" />
                                        </UFormField>
                                    </div>
                                </div>
                            </div>
                        </template>
                    </UPopover>
                </div>
                <!-- Casts are all historic, so no key there. -->
                <div v-if="dotKey" class="sensors__key text-xs text-muted">
                    <span><span class="srow__dot srow__dot--live" />{{ dotKey[0] }}</span>
                    <span><span class="srow__dot srow__dot--historic" />{{ dotKey[1] }}</span>
                </div>
            </div>

            <div v-if="kind !== 'casts' && kindCount === 0" class="text-center text-muted p-4 grid gap-2 justify-items-center">
                <span>No {{ kindNoun }} match{{ kind === 'stations' || activeFilterCount ? ' your filters' : '' }}.</span>
                <UButton v-if="otherKindCount" size="xs" variant="outline" color="neutral" @click="searchOtherKind">
                    {{ otherKindCount }} {{ otherKindCount === 1 ? otherKind.slice(0, -1) : otherKind }} match{{ otherKindCount === 1 ? 'es' : '' }}
                </UButton>
            </div>

            <div v-else-if="kind === 'stations'" class="sensors__list">
                <div
v-for="sensor in sortedSensors" :key="sensor.id" :ref="setSensorRef(sensor.id)"
                    role="button" tabindex="0" class="srow" :class="{ 'srow--on': sensor.id === selectedSensor?.id }"
                    @click="selectSensor(sensor.id)" @keydown.enter="selectSensor(sensor.id)"
                    @mouseenter="mainStore.hoveredSensorId = sensor.id" @mouseleave="mainStore.hoveredSensorId = null">
                    <span class="srow__dot" :class="`srow__dot--${statusOf(sensor)}`" />
                    <span class="srow__name">{{ sensor.name }}</span>
                    <span class="srow__depth oe-num">{{ shortDepth(sensor) }}</span>

                    <span class="srow__sub oe-tnum">
                        <span>{{ sensor.organization }}</span>
                        <UTooltip :text="sensor.latest_data_at ? `Last reading ${new Date(sensor.latest_data_at).toLocaleString('en-CA')}` : undefined" :disabled="!sensor.latest_data_at">
                          <span class="srow__age">{{ ageOf(sensor) }}</span>
                        </UTooltip>
                    </span>
                    <span class="srow__sub oe-tnum">
                        <span class="srow__vars"><span v-for="v in shortVars(sensor)" :key="v" class="srow__chip">{{ v }}</span><template v-if="isProfiler(sensor)">profiler</template></span>
                        <UTooltip v-if="distanceOf(sensor)" text="Distance from the point you clicked on the map"><span class="srow__age">{{ distanceOf(sensor) }}</span></UTooltip>
                    </span>

                    <!-- The selected sensor expands with what a name and depth can't say. -->
                    <div v-if="sensor.id === selectedSensor?.id" class="srow__detail" @click.stop>
                        <div class="srow__kv">
                            <span>Coverage</span><span class="oe-tnum">{{ formatDataRange(sensor) }}</span>
                            <span>Position</span><span class="oe-num">{{ coordTxt(sensor.latitude, sensor.longitude) }}</span>
                            <span>Depth</span><span>{{ depth2txt(sensor) }}<template v-if="sensor.members"> mean</template></span>
                            <template v-if="sensor.members">
                                <span>Deployments</span>
                                <UTooltip :text="sensor.members.map(m => m.name).join('\n')">
                                  <span class="oe-num">{{ sensor.members.length }} · {{ memberDepthRange(sensor) }}</span>
                                </UTooltip>
                            </template>
                            <span>Measures</span>
                            <span>
                                <template v-for="(varKey, k) in modelVariablesOf(sensor.variables)" :key="varKey">
                                    <span v-if="k">, </span>{{ variableLabel(varKey) }}<UTooltip v-if="instrumentCount(sensor, varKey) > 1" :text="`${instrumentCount(sensor, varKey)} instruments measure this here`">
                                      <span
                                        class="text-muted"> ×{{ instrumentCount(sensor, varKey) }}</span>
                                    </UTooltip>
                                </template>
                            </span>
                        </div>
                        <p v-if="noteOf(sensor)" class="srow__note">{{ noteOf(sensor) }}</p>
                        <div class="srow__acts">
                            <UButton size="xs" variant="outline" color="neutral" icon="i-mdi-information-outline" @click="openInfoDialog(sensor)">Details</UButton>
                            <UButton size="xs" variant="outline" color="neutral" icon="i-mdi-chart-bar" @click="mainStore.setActiveBottomTab('comparison')">Compare with model</UButton>
                            <UTooltip v-if="selectedInstruments.length > 1" :text="`Plot each of the ${selectedInstruments.length} instruments that measure ${variableLabel(selectedVar)} here, with their differences`">
                              <UButton
size="xs" variant="outline" color="neutral"
                                icon="i-mdi-compare-horizontal" :class="compareInstruments ? 'oe-on' : ''"
                                :aria-pressed="compareInstruments"
                                @click="toggleCompareInstruments">Instruments</UButton>
                            </UTooltip>
                        </div>
                    </div>
                </div>
            </div>

            <!-- C-PROOF gliders and Argo floats: they move, so a row shows
                 the distance travelled instead of a depth. -->
            <div v-else-if="kind === 'gliders' || kind === 'argo'" class="sensors__list">
                <div
v-for="g in sortedGliders" :key="g.id" :ref="setSensorRef(`glider:${g.id}`)"
                    role="button" tabindex="0" class="srow" :class="{ 'srow--on': g.id === mainStore.selectedGliderId }"
                    @click="mainStore.selectGlider(g.id)" @keydown.enter="mainStore.selectGlider(g.id)"
                    @mouseenter="mainStore.hoveredGliderId = g.id" @mouseleave="mainStore.hoveredGliderId = null">
                    <span
class="srow__dot" :class="g.active ? 'srow__dot--live' : 'srow__dot--historic'" />
                    <span class="srow__name">{{ g.kind === 'argo' ? `Float ${g.glider}` : g.id }}</span>
                    <UTooltip :text="mainStore.gliderClips ? 'Along-track distance inside the observation period, of the whole mission' : undefined" :disabled="!mainStore.gliderClips">
                      <span class="srow__depth oe-num">
                        <template v-if="mainStore.gliderClips?.[g.id]">{{ Math.round(mainStore.gliderClips[g.id]!.km) }} of </template>{{ Math.round(g.distanceKm) }} km
                    </span>
                    </UTooltip>
                    <span class="srow__sub oe-tnum">
                        <span>{{ g.provider }}</span>
                        <span class="srow__vars"><span v-for="v in g.variables.map(v => variableShort(v))" :key="v" class="srow__chip">{{ v }}</span>{{ g.kind === 'argo' ? 'float' : 'glider' }}</span>
                        <UTooltip :text="`Last reading ${new Date(g.end).toLocaleString('en-CA')}`">
                          <span class="srow__age">{{ gliderAge(g.end) }}</span>
                        </UTooltip>
                    </span>
                    <div v-if="g.id === mainStore.selectedGliderId" class="srow__detail" @click.stop>
                        <div class="srow__kv">
                            <span>{{ g.kind === 'argo' ? 'Profiles from' : 'Mission' }}</span><span class="oe-tnum">{{ gliderRange(g) }}</span>
                            <span>Profiles</span><span class="oe-num">{{ g.profiles }}</span>
                            <span>Platform</span><span>{{ g.platformType }}<template v-if="g.station"> · from {{ g.station }}</template></span>
                            <span>Data</span><span v-if="g.kind === 'argo'">Argo QC'd: good values, adjusted where available</span>
                            <span v-else>{{ isRealtime(g) ? 'Real-time' : 'Delayed mode' }}, unscreened</span>
                            <span v-if="g.summary">Notes</span><span v-if="g.summary">{{ g.summary }}</span>
                        </div>
                        <div class="srow__acts">
                            <UButton
v-if="g.kind === 'argo'" size="xs" variant="outline" color="neutral" icon="i-mdi-open-in-new"
                                :to="g.fileUrl" target="_blank">Euro-Argo float page</UButton>
                            <UButton
v-else size="xs" variant="outline" color="neutral" icon="i-mdi-open-in-new"
                                :to="g.pageUrl" target="_blank">{{ g.provider }} page</UButton>
                        </div>
                    </div>
                </div>
            </div>

            <!-- Ship casts (DFO IOS since 1930, ONC Community Fishers): 140k, so the list renders a page
                 at a time; the selected cast expands in place, like a station. -->
            <div v-else class="sensors__list">
                <div v-if="mainStore.castsTruncated" class="cast-period text-xs text-muted">
                    Showing the latest {{ mainStore.casts.length.toLocaleString('en-CA') }} of {{ mainStore.castsTotal.toLocaleString('en-CA') }}; narrow the observation period for the rest.
                </div>
                <div
v-for="c in shownCasts" :key="c.id" :ref="setSensorRef(`cast:${c.id}`)"
                    role="button" tabindex="0" class="srow" :class="{ 'srow--on': c.id === mainStore.selectedCastId }"
                    @click="selectCastRow(c)" @keydown.enter="selectCastRow(c)">
                    <span class="srow__dot srow__dot--historic" />
                    <span class="srow__name">{{ c.mission || c.id }}</span>
                    <UTooltip text="Depths sampled">
                      <span class="srow__depth oe-num">{{ castDepthRange(c) }}</span>
                    </UTooltip>
                    <span class="srow__sub oe-tnum">
                        <span>{{ c.area || castSource(c).label }}</span>
                        <span class="srow__age">{{ new Date(c.time).toLocaleDateString('en-CA') }}</span>
                    </span>
                    <span class="srow__sub oe-tnum">
                        <span class="srow__vars"><template v-if="c.id === mainStore.selectedCastId"><span v-for="v in c.variables.map(v => mainStore.castVariables[v]?.short ?? v)" :key="v" class="srow__chip">{{ v }}</span></template>{{ c.kind === 'bottle' ? 'bottle' : 'CTD' }}</span>
                        <UTooltip v-if="castKmTxt(c)" text="Distance from the point you clicked on the map"><span class="srow__age">{{ castKmTxt(c) }}</span></UTooltip>
                    </span>
                    <div v-if="c.id === mainStore.selectedCastId" class="srow__detail" @click.stop>
                        <div class="srow__kv">
                            <span>Time</span><span class="oe-tnum">{{ new Date(c.time).toLocaleString('en-CA') }}</span>
                            <span>Position</span><span class="oe-num">{{ coordTxt(c.lat, c.lon) }}</span>
                            <span>Profile</span><span class="oe-num">{{ c.id }}</span>
                        </div>
                        <div class="srow__acts">
                            <UButton
size="xs" variant="outline" color="neutral" icon="i-mdi-open-in-new"
                                :to="castSource(c).url" target="_blank">{{ castSource(c).link }}</UButton>
                        </div>
                    </div>
                </div>
                <div v-if="!sortedCasts.length" class="text-center text-muted text-sm p-4">No casts match.</div>
                <!-- Scrolling this into view renders the next page. -->
                <div v-if="sortedCasts.length > castLimit" :ref="castSentinel" class="text-center text-xs text-muted p-2">
                    {{ (sortedCasts.length - castLimit).toLocaleString('en-CA') }} more…
                </div>
            </div>
        </template>
    </div>


    <!-- DIALOGS -->
    <!-- SENSOR INFO -->
    <SensorInfoDialog v-model:open="showInfoDialog" :sensor="infoDialogSensor" />
</template>

<script setup lang="ts">
import { useMainStore, sensorMatches, isRealtime, listMatches, type GliderDeployment, type ShipCast } from '@/stores/main';
import { storeToRefs } from 'pinia';
import { ref, computed, watch, nextTick, type ComponentPublicInstance } from 'vue';
import { sensorIsRealtime } from '~~/composables/useSensorStatus';
import { coordTxt, depth2txt, formatDataRange } from '~~/composables/useSensorFormat';
import SensorInfoDialog from './SensorInfoDialog.vue';
import ObsPeriodFilter from './obs/ObsPeriodFilter.vue';
import { useVariableRegistry } from '~~/composables/useVariableRegistry';
import { trackEvent } from '~~/composables/useAnalytics';
import { sensorInstruments } from '~~/composables/useSensorTimeseries';
import { useViewState } from '~~/composables/useViewState';
import SegmentedControl from './ui/SegmentedControl.vue';
import { DEFAULT_SENSOR_MERGE, mergeSensors } from '@/utils/sensorMerge';
import { castSource } from '@/utils/castSource';

const mainStore = useMainStore();
// Labels and the "is this a variable we show?" test both come from
// variable_config.yml — see useVariableRegistry for why they share a source.
const { variableLabel, variableShort, modelVariablesOf } = useVariableRegistry();

type Sensor = typeof mainStore.sensors[number];

///////////////////////////////////  PROPS & STATE  ///////////////////////////////////

const sensors = computed(() => [...mainStore.sensors].sort((a, b) => a.active === b.active ? 0 : a.active ? -1 : 1)); // active sensors first
const selectedSensor = computed(() => mainStore.selectedSensor);
// Filter state lives in the store so the map layer can apply the same filters to its markers.
const {
    sensorSearchQuery: searchQuery,
    sensorOrganizationFilter: organizationFilter,
    sensorVariableFilter: variableFilter,
} = storeToRefs(mainStore);

const showFilters = ref(false);

// Several instruments can report one variable at a site (ONC child locations),
// and that differs per variable, so the compare toggle follows the selected
// variable. It's Explore's state; the timeseries chart reads it.
const selectedVar = computed(() => mainStore.selected_variable?.var ?? '');
const selectedInstruments = computed(() => sensorInstruments(
    mainStore.sensors.find(s => s.id === selectedSensor.value?.id), selectedVar.value));
const compareInstruments = useViewState('explore')('compareInstruments', false);

function instrumentCount(sensor: Sensor, variable: string) {
    return sensorInstruments(sensor, variable).length;
}

function toggleCompareInstruments() {
    compareInstruments.value = !compareInstruments.value;
    if (compareInstruments.value) {
        mainStore.setActiveBottomTab('explore');
        mainStore.setExploreView('series');
    }
}

// Each tab has its own organization/variable filters, in the store so the map's markers follow them.
const listFilters = mainStore.obsListFilters;
const orgFilter = computed({
    get: () => (kind.value === 'stations' ? organizationFilter.value : listFilters[kind.value].orgs),
    set: (v: string[]) => { if (kind.value === 'stations') organizationFilter.value = v; else listFilters[kind.value].orgs = v; },
});
const varFilter = computed({
    get: () => (kind.value === 'stations' ? variableFilter.value : listFilters[kind.value].vars),
    set: (v: string[]) => { if (kind.value === 'stations') variableFilter.value = v; else listFilters[kind.value].vars = v; },
});

// Only the two popover dropdowns count — the search box is always visible, so it
// needs no badge to announce itself.
const activeFilterCount = computed(() => (orgFilter.value?.length ?? 0) + (varFilter.value?.length ?? 0));

function clearFilters() {
    orgFilter.value = [];
    varFilter.value = [];
}


const mergeApplies = computed(() =>
    mergeSensors(mainStore.rawSensors, DEFAULT_SENSOR_MERGE).length < mainStore.rawSensors.length);
const mergeDistance = computed({
    get: () => mainStore.sensorMerge.distanceM,
    set: (v: number | null) => mainStore.setSensorMerge({ ...mainStore.sensorMerge, distanceM: v ?? 0 }),
});
const mergeDepth = computed({
    get: () => mainStore.sensorMerge.depthM,
    set: (v: number | null) => mainStore.setSensorMerge({ ...mainStore.sensorMerge, depthM: v ?? 0 }),
});

/** A merge's member depths, e.g. "50–52 m", as each deployment recorded it. */
function memberDepthRange(sensor: Sensor): string {
    const depths = (sensor.members ?? []).map(m => m.depth);
    const lo = Math.min(...depths), hi = Math.max(...depths);
    return lo === hi ? `${lo.toFixed(0)} m` : `${lo.toFixed(0)}–${hi.toFixed(0)} m`;
}

const tabGliders = computed(() => mainStore.gliders.filter(g => g.kind === (kind.value === 'argo' ? 'argo' : 'glider')));

const organizationOptions = computed(() => {
    const orgs = kind.value === 'stations' ? mainStore.sensors.map((s: Sensor) => s.organization)
        : kind.value === 'casts' ? mainStore.casts.map(c => castSource(c).label)
        : tabGliders.value.map(g => g.provider);
    return Array.from(new Set(orgs.filter(Boolean))).sort();
});

const variableOptions = computed(() => {
    const vars = new Set<string>();
    if (kind.value === 'stations') mainStore.sensors.forEach((s: Sensor) => modelVariablesOf(s.variables).forEach(v => vars.add(v)));
    else if (kind.value === 'casts') mainStore.casts.forEach(c => c.variables.forEach(v => vars.add(v)));
    else tabGliders.value.forEach(g => g.variables.forEach(v => vars.add(v)));
    const label = (v: string) => (kind.value === 'casts' ? mainStore.castVariables[v]?.name ?? v : variableLabel(v));
    return Array.from(vars).map(v => ({ label: label(v), value: v }));
});

// Filtering itself lives in mainStore.filteredSensors so the map layer applies the same criteria.
const filteredSensors = computed(() =>
    [...mainStore.filteredSensors].sort((a, b) => a.active === b.active ? 0 : a.active ? -1 : 1)
);
// Default order puts live sensors first; "Nearest" measures from the last
// clicked point (or the selected sensor, which becomes that point).
type SortMode = 'status' | 'distance' | 'name';
const sortMode = ref<SortMode>('status');
const sortItems = computed(() => [
    { label: kind.value === 'casts' ? 'Latest' : 'Live first', value: 'status' },
    { label: 'Nearest', value: 'distance', disabled: !mainStore.lastClickedMapPoint },
    { label: 'A–Z', value: 'name' },
]);

function kmFromClick(lat: number, lng: number): number | null {
    const p = mainStore.lastClickedMapPoint;
    if (!p) return null;
    const rad = Math.PI / 180;
    const dLat = (lat - p.lat) * rad;
    const dLng = (lng - p.lng) * rad;
    const h = Math.sin(dLat / 2) ** 2 + Math.cos(p.lat * rad) * Math.cos(lat * rad) * Math.sin(dLng / 2) ** 2;
    return 2 * 6371 * Math.asin(Math.sqrt(h));
}

function distanceKm(sensor: Sensor): number | null {
    return kmFromClick(sensor.latitude, sensor.longitude);
}

const statusRank = (s: Sensor) => (statusOf(s) === 'live' ? 0 : statusOf(s) === 'historic' ? 1 : 2);
const sortedSensors = computed(() => {
    const list = [...filteredSensors.value];
    if (sortMode.value === 'name') return list.sort((a, b) => a.name.localeCompare(b.name));
    if (sortMode.value === 'distance' && mainStore.lastClickedMapPoint) {
        return list.sort((a, b) => (distanceKm(a) ?? Infinity) - (distanceKm(b) ?? Infinity));
    }
    const t = (s: Sensor) => (s.latest_data_at ? Date.parse(s.latest_data_at) : 0);
    return list.sort((a, b) => statusRank(a) - statusRank(b) || t(b) - t(a));
});

// Gliders and Argo floats share a search, which narrows the list only (the
// map keeps every marker); the stations' search lives in the store because the
// markers follow it. "Nearest" measures to the latest fix, where the map draws the marker.
const gliderQuery = ref('');
function glidersMatching(query: string, k: GliderDeployment['kind']) {
    const q = query.trim().toLowerCase();
    const f = listFilters[k === 'argo' ? 'argo' : 'gliders'];
    const list = mainStore.filteredGliders.filter(g => g.kind === k && listMatches(f, g.provider, g.variables));
    if (!q) return list;
    return list.filter(g =>
        [g.id, g.glider, g.station, g.platformType, g.summary].some(f => f?.toLowerCase().includes(q)));
}
const filteredGliders = computed(() => glidersMatching(gliderQuery.value, kind.value === 'argo' ? 'argo' : 'glider'));

function gliderKm(g: GliderDeployment): number | null {
    const fix = g.track[g.track.length - 1];
    return fix ? kmFromClick(fix[1], fix[0]) : null;
}

const sortedGliders = computed(() => {
    const list = [...filteredGliders.value];
    if (sortMode.value === 'name') return list.sort((a, b) => a.id.localeCompare(b.id));
    if (sortMode.value === 'distance' && mainStore.lastClickedMapPoint) {
        return list.sort((a, b) => (gliderKm(a) ?? Infinity) - (gliderKm(b) ?? Infinity));
    }
    return list.sort((a, b) => Number(b.active) - Number(a.active) || b.end.localeCompare(a.end));
});

// Casts arrive latest first; up to 20k of them, so rows render a page at a time as the list scrolls.
const CAST_PAGE = 100;
const castLimit = ref(CAST_PAGE);
const castKm = (c: ShipCast) => kmFromClick(c.lat, c.lon);
const sortedCasts = computed(() => {
    const q = gliderQuery.value.trim().toLowerCase();
    const list = mainStore.casts.filter(c => c.id === mainStore.selectedCastId
        || ((!q || [c.id, c.mission, c.area].some(f => f?.toLowerCase().includes(q)))
            && listMatches(listFilters.casts, castSource(c).label, c.variables)));
    if (sortMode.value === 'name') return list.sort((a, b) => (a.mission || a.id).localeCompare(b.mission || b.id));
    if (sortMode.value === 'distance' && mainStore.lastClickedMapPoint) {
        return list.sort((a, b) => (castKm(a) ?? Infinity) - (castKm(b) ?? Infinity));
    }
    return list;
});
const shownCasts = computed(() => sortedCasts.value.slice(0, castLimit.value));
watch([gliderQuery, sortMode, () => mainStore.mapCasts], () => { castLimit.value = CAST_PAGE; });
let castObserver: IntersectionObserver | null = null;
function castSentinel(el: Element | ComponentPublicInstance | null) {
    castObserver?.disconnect();
    if (!(el instanceof Element)) return;
    castObserver = new IntersectionObserver(([e]) => { if (e?.isIntersecting) castLimit.value += CAST_PAGE; });
    castObserver.observe(el);
}

function castDepthRange(c: ShipCast): string {
    return `${Math.round(c.minDepth)}–${Math.round(c.maxDepth)} m`;
}

function castKmTxt(c: ShipCast): string {
    if (sortMode.value !== 'distance') return '';
    const d = castKm(c);
    if (d == null) return '';
    return d < 0.5 ? 'at point' : d < 10 ? `${d.toFixed(1)} km away` : `${Math.round(d)} km away`;
}

function selectCastRow(c: ShipCast) {
    if (c.id === mainStore.selectedCastId) return mainStore.setIsVerticalProfileOpen(true);
    mainStore.selectCast(c.id);
    mainStore.setMapCenter({ lat: c.lat, lng: c.lon });
}

///////////////////////////////////  INSTRUMENT TABS  ///////////////////////////////////

// One tab per instrument kind; the map always shows every kind whose layer is
// on, whichever tab is open. Selecting on the map switches to the matching tab.
type Kind = 'stations' | 'gliders' | 'argo' | 'casts';
const kindOfGlider = (id: string): Kind => (mainStore.gliders.find(g => g.id === id)?.kind === 'argo' || id.startsWith('argo-') ? 'argo' : 'gliders');
const kind = ref<Kind>(mainStore.selectedGliderId ? kindOfGlider(mainStore.selectedGliderId) : mainStore.selectedCastId ? 'casts' : 'stations');
// Search hops only between stations and gliders; casts share the gliders' query.
const otherKind = computed<Kind>(() => (kind.value === 'stations' ? 'gliders' : 'stations'));
const countOf = (k: Kind) => (k === 'stations' ? filteredSensors.value.length
    : k === 'casts' ? mainStore.castsTotal
    : glidersMatching(gliderQuery.value, k === 'argo' ? 'argo' : 'glider').length);
const kindCount = computed(() => countOf(kind.value));

const query = computed({
    get: () => (kind.value === 'stations' ? searchQuery.value : gliderQuery.value),
    set: (v: string) => { if (kind.value === 'stations') searchQuery.value = v; else gliderQuery.value = v; },
});
// When a search empties this tab, say how many of the other kind it would find.
const otherKindCount = computed(() => {
    if (kind.value === 'casts' || !query.value.trim()) return 0;
    return otherKind.value === 'gliders'
        ? glidersMatching(query.value, 'glider').length
        : mainStore.sensors.filter(s => sensorMatches(s, query.value, organizationFilter.value, variableFilter.value)).length;
});
function searchOtherKind() {
    const q = query.value;
    query.value = '';
    kind.value = otherKind.value;
    query.value = q;
}

const noteOf = (s: Sensor) => s.note || (s.members ?? []).map(m => m.note).filter(Boolean).join(' · ');

const kindLabel: Record<Kind, string> = { stations: 'Stations', gliders: 'Gliders', argo: 'Argo', casts: 'Casts' };
const kindNoun = computed(() => (kind.value === 'argo' ? 'Argo floats' : kind.value));
// What the live/hollow dots mean on each tab (sensorIsRealtime: 14 days; Argo `active`: 30 days).
const DOT_KEY: Partial<Record<Kind, [string, string]>> = {
    stations: ['Data in the last 14 days', 'Older data only'],
    gliders: ['On mission now', 'Recovered'],
    argo: ['Profile in the last 30 days', 'No recent profile'],
};
const dotKey = computed(() => DOT_KEY[kind.value]);
const kindItems = computed(() => (['stations', 'gliders', 'argo', 'casts'] as Kind[])
    .filter(k => (k !== 'casts' || mainStore.castYears.length) && (k !== 'gliders' || mainStore.features.gliders) && (k !== 'argo' || mainStore.gliders.some(g => g.kind === 'argo')))
    .map(k => ({
        value: k,
        // Name over count: four tabs don't fit one line each.
        label: `${kindLabel[k]}\n${countOf(k).toLocaleString('en-CA')}`,
    })));

/** live: reading within REALTIME_THRESHOLD_MS; historic: active, older data only; inactive. */
function statusOf(sensor: Sensor): 'live' | 'historic' | 'inactive' {
    if (!sensor.active) return 'inactive';
    return sensorIsRealtime(sensor) ? 'live' : 'historic';
}

function isProfiler(sensor: Sensor): boolean {
    return sensor.depth == null || sensor.depth < 0;
}

/** Depth for the narrow right-hand column; depth2txt has the long form. */
function shortDepth(sensor: Sensor): string {
    if (isProfiler(sensor)) {
        return sensor.depth_min != null && sensor.depth_max != null
            ? `${sensor.depth_min.toFixed(0)}–${sensor.depth_max.toFixed(0)} m` : 'profiler';
    }
    return depth2txt(sensor);
}

function shortVars(sensor: Sensor): string[] {
    return modelVariablesOf(sensor.variables).map(v => variableShort(v));
}

function distanceOf(sensor: Sensor): string {
    const d = distanceKm(sensor);
    if (d == null) return '';
    if (d < 0.5) return 'at point';
    return d < 10 ? `${d.toFixed(1)} km away` : `${Math.round(d)} km away`;
}

/** Time since the last reading, compact: "3 h", "12 days", or the month for older records. */
function ageOf(sensor: Sensor): string {
    if (!sensor.latest_data_at) return '';
    const ms = Date.now() - new Date(sensor.latest_data_at).getTime();
    const h = ms / 3_600_000;
    if (h < 1) return 'now';
    if (h < 48) return `${Math.round(h)} h`;
    if (h < 24 * 60) return `${Math.round(h / 24)} days`;
    return new Date(sensor.latest_data_at).toLocaleDateString('en-CA', { year: 'numeric', month: 'short' });
}

function gliderAge(iso: string): string {
    return ageOf({ latest_data_at: iso } as Sensor);
}

function gliderRange(g: GliderDeployment): string {
    const fmt = (iso: string) => new Date(iso).toLocaleDateString('en-CA', { year: 'numeric', month: 'short', day: 'numeric', timeZone: 'UTC' });
    return `${fmt(g.start)} – ${fmt(g.end)}`;
}

const showInfoDialog = ref(false);
const infoDialogSensor = ref<typeof mainStore.sensors[number] | null>(null);

const sensorRefs = new Map<string, Element | ComponentPublicInstance>();
function setSensorRef(id: string) {
    return (el: Element | ComponentPublicInstance | null) => {
        if (el) sensorRefs.set(id, el);
        else sensorRefs.delete(id);
    };
}

async function scrollToRow(key: string) {
    await nextTick();
    const el = sensorRefs.get(key);
    const target = (el as any)?.$el ?? el;
    if (target instanceof HTMLElement) {
        target.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
}

watch(() => selectedSensor.value?.id, (id: string | undefined) => {
    if (!id) return;
    kind.value = 'stations';
    scrollToRow(id);
});
watch(() => mainStore.selectedGliderId, (id) => {
    if (!id) return;
    kind.value = kindOfGlider(id);
    scrollToRow(`glider:${id}`);
});
watch(() => mainStore.selectedCastId, (id) => {
    if (!id) return;
    kind.value = 'casts';
    // A cast picked on the map may sit past the rendered pages: render up to it.
    const i = sortedCasts.value.findIndex(c => c.id === id);
    if (i >= castLimit.value) castLimit.value = Math.ceil((i + 1) / CAST_PAGE) * CAST_PAGE;
    scrollToRow(`cast:${id}`);
});

///////////////////////////////// METHODS  ///////////////////////////////////

function selectSensor(sensorID: string) {
    const sensor = sensors.value.find(s => s.id === sensorID);
    if (sensor) {
        trackEvent('sensor_selected', { sensor_id: sensorID, source: 'list' });
        mainStore.selectSensor(sensorID, sensor.depth);
        mainStore.setLastClickedMapPoint({ lat: sensor.latitude, lng: sensor.longitude });
        mainStore.setMapCenter({ lat: sensor.latitude, lng: sensor.longitude });
    }
}

function openInfoDialog(sensor: typeof mainStore.sensors[number]) {
    infoDialogSensor.value = sensor;
    showInfoDialog.value = true;
}

</script>

<style scoped>
.sensors__kinds :deep(.seg) {
    white-space: pre-line;
    line-height: 1.25;
}
.sensors {
    height: 100%;
    display: flex;
    flex-direction: column;
    min-height: 0;
}

.sensors__head {
    display: grid;
    gap: 8px;
    padding: 12px 14px 10px;
    border-bottom: 1px solid var(--ui-border);
    flex-shrink: 0;
}

.sensors__sort {
    width: auto;
    min-width: 0;
    flex-shrink: 0;
    font-size: 11px;
}

.sensors__list {
    flex: 1 1 auto;
    min-height: 0;
    overflow-x: hidden;
    overflow-y: auto;
}

.cast-period {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 8px 14px;
    border-bottom: 1px solid var(--ui-border-muted);
}

.srow {
    display: grid;
    grid-template-columns: 8px minmax(0, 1fr) auto;
    gap: 2px 8px;
    align-items: center;
    padding: 7px 14px;
    border-bottom: 1px solid var(--ui-border-muted);
    cursor: pointer;
}

.srow:hover {
    background: var(--ui-bg-elevated);
}

.srow:focus-visible {
    outline: 2px solid var(--ui-primary);
    outline-offset: -2px;
}

.srow--on,
.srow--on:hover {
    background: var(--ui-bg-elevated);
    box-shadow: inset 2px 0 0 var(--ui-primary);
    padding-bottom: 10px;
}

.srow__dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
}

.sensors__key { display: flex; flex-wrap: wrap; gap: 2px 12px; }
.sensors__key > span { display: inline-flex; align-items: center; gap: 5px; }

.srow__dot--live { background: var(--oe-sensor); }
.srow__dot--historic { box-shadow: inset 0 0 0 1.3px var(--oe-sensor); }
.srow__dot--inactive { background: var(--ui-text-dimmed); opacity: 0.6; }

.srow__name {
    font-size: 12.5px;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}

.srow__depth {
    font-size: 11px;
    color: var(--ui-text-muted);
}

.srow__sub {
    grid-column: 2 / 4;
    display: flex;
    gap: 8px;
    font-size: 10.5px;
    color: var(--ui-text-muted);
    min-width: 0;
}

.srow__sub > span {
    white-space: nowrap;
    flex-shrink: 0;
}

.srow__sub > .srow__vars {
    display: flex;
    align-items: center;
    gap: 4px;
    flex-shrink: 1;
    color: var(--ui-text-toned);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    min-width: 0;
}

.srow__chip {
    padding: 0 4px;
    border: 1px solid var(--ui-border-accented);
    border-radius: 3px;
    line-height: 14px;
}

.srow__age {
    margin-left: auto;
    white-space: nowrap;
}

.srow__detail {
    grid-column: 2 / 4;
    display: grid;
    gap: 8px;
    margin-top: 6px;
    cursor: default;
}

.srow__kv {
    display: grid;
    grid-template-columns: 64px minmax(0, 1fr);
    gap: 3px 8px;
    font-size: 11px;
}

.srow__kv > span:nth-child(odd) {
    color: var(--ui-text-muted);
}

.srow__note {
    margin: 6px 0 0;
    font-size: 12px;
    color: var(--ui-text-toned);
}

.srow__acts {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
}
</style>
