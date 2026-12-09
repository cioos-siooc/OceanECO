<template>
    <aside
v-show="isOpen" class="p-2 absolute right-0 top-0 h-full w-[300px] overflow-y-auto bg-muted border-l border-default"
        style="z-index:999;">
        <!-- A selected ship cast takes the drawer over: it is a vertical profile
             too, and the model's own one is overlaid on it there. -->
        <CastProfile v-if="castMode" class="h-full" />
        <!-- So does a glider or Argo float: its profiles are picked from its section. -->
        <GliderProfiles v-else-if="gliderMode" class="h-full" />

        <div v-show="!castMode && !gliderMode" class="h-full flex flex-col">
        <div class="flex flex-wrap m-0 p-0 items-center" style="height: 38px;">
            <div class="drawer-header grow" style="min-width:0;">
                <div class="title-text truncate">{{ title }}</div>
                <div class="subtitle-text truncate oe-tnum">{{ timestamp }}</div>
            </div>
            <DownloadButton :datasets="csvDatasets" size="xs" class="shrink-0" />
            <UButton variant="ghost" color="neutral" size="xs" icon="i-mdi-close" class="shrink-0" aria-label="Close profile" @click="isOpen = false" />
        </div>

        <div class="profile-chart-wrapper">
            <div ref="chartContainer" class="profile-chart"/>
            <div
v-if="statusMessage" class="profile-chart-overlay"
                :class="{ loading: loading, error: !!errorMessage }">
                <UIcon v-if="loading" name="i-mdi-loading" class="animate-spin size-[40px] text-primary" />
                <span v-else>{{ statusMessage }}</span>
            </div>
        </div>
        </div>
    </aside>
</template>

<script setup lang="ts">
import { computed, ref, watch, onMounted, onBeforeUnmount } from 'vue';
import { useRuntimeConfig } from '#app';
import axios from 'axios';
import * as echarts from '@/utils/echarts'
import { fmtDepth } from '@/utils/format';
import { registerEchartsDarkTheme } from '~~/composables/useEchartsTheme';
import type { PropType } from 'vue';
import moment, { type MomentInput } from 'moment-timezone';
import { useVariableRegistry } from '~~/composables/useVariableRegistry';
import { utc2pst } from '~~/composables/useUTC2PST';
import { useMainStore } from '../stores/main';
import { asOutsideDomainError, type OutsideDomainError } from '~~/composables/useDepthProfileFetch';
import CastProfile from './cast/CastProfile.vue';
import GliderProfiles from './glider/GliderProfiles.vue';
import DownloadButton from './ui/DownloadButton.vue';
import { coord, csvMeta, csvTimestamp, provideCsvExport, type CsvContext, type CsvDataset, type CsvMetaEntry } from '~~/composables/useCsvExport';
import { useModelSource } from '~~/composables/useModelSource';
import { sensorSourceUrl } from '~~/composables/useSensorDownloadLinks';
import { modelCitations } from '@/config/citations';

type SelectedPoint = {
    lat: number;
    lng: number;
} | null;

interface ProfileRequest {
    source: string;
    var: string;
    lat: number;
    lng: number;
    dt: string;
    binMode: 'hourly' | 'daily' | 'monthly';
}

interface ProfilePoint {
    depth: number;
    value: number;
}

const props = defineProps({
    modelValue: {
        type: Boolean,
        required: true
    },
    footerHeight: {
        type: String,
        required: true
    },
    selectedPoint: {
        type: Object as PropType<SelectedPoint>,
        default: null
    }
});

const emit = defineEmits(['update:modelValue']);

const isOpen = computed({
    get: () => props.modelValue,
    set: (value: boolean) => emit('update:modelValue', value)
});

const mainStore = useMainStore();
// A selected cast, glider or profiler column only owns the drawer where its own
// view is: elsewhere (Cross-section…) the drawer is the clicked point's model profile; Area hides it (index.vue).
const platformTab = computed(() => mainStore.activeBottomTab === 'explore' || mainStore.activeBottomTab === 'comparison');
const castMode = computed(() => platformTab.value && !!mainStore.selectedCastId);
const gliderMode = computed(() => platformTab.value && !!mainStore.selectedGliderId);
// A clicked profiler section column, while it still describes what's selected:
// its own model and sensor values, so the profile matches the section exactly.
const profilerCol = computed(() => {
    const c = mainStore.profilerColumn;
    const sv = mainStore.selected_variable;
    if (!c || !platformTab.value || c.sensorId !== mainStore.selectedProfilerSensorId || c.var !== sv.var || c.source !== sv.source) return null;
    return sv.dt && moment.utc(sv.dt).valueOf() === c.dt ? c : null;
});
const columnPoints = (vals: (number | null)[]) => profilerCol.value!.depths
    .flatMap((depth, i) => vals[i] == null ? [] : [{ depth, value: vals[i]! }]);

const { variableLabel, displayUnit, toDisplayValue, formatDisplayValue } = useVariableRegistry();

const title = computed(() => {
    const varId = mainStore.selected_variable?.var;
    if (!varId) return 'No variable selected';
    return `${variableLabel(varId)} Profile`;
});

// The instant this profile represents — the same universal selected instant
// every other view reads (`selected_variable.dt`), so this drawer stays in
// sync with the time controls, a depth-section cell click, or a timeseries
// chart click alike.
const profileDt = computed<MomentInput>(() => mainStore.selected_variable?.dt);

// The same chart looks identical whether it's an instantaneous reading or a
// daily/monthly mean — this is the only visible cue for which one it is, so
// it has to say the aggregation, not just the moment.
const timestamp = computed(() => {
    const dt = profileDt.value;
    if (!dt) return 'Data timestamp: –';
    const parsed = moment.utc(dt);
    if (!parsed.isValid()) return 'Data timestamp: –';
    const mode = profilerCol.value?.binMode ?? mainStore.exploreBinMode;
    if (mode === 'monthly') return `Monthly mean · ${parsed.format('MMMM YYYY')}`;
    if (mode === 'daily') return `Daily mean · ${parsed.format('MMM D, YYYY')}`;
    return `Data timestamp: ${utc2pst(parsed)}`;
});

const config = useRuntimeConfig();
const apiBaseUrl = config.public.apiBaseUrl;

const chartContainer = ref<HTMLDivElement | null>(null);
let profileChart: echarts.ECharts | null = null;
const loading = ref(false);
const errorMessage = ref<string | null>(null);

// Kept apart from `errorMessage` so it does not get the red `.error` styling.
// A point outside the model domain has no profile to draw, but that is the
// user having clicked open water past the grid — not a failure of the request.
const outOfDomain = ref<OutsideDomainError | null>(null);
const profilePoints = ref<ProfilePoint[]>([]);
const sensorPoints = ref<ProfilePoint[]>([]);
let currentController: AbortController | null = null;
let requestSequence = 0;

const selectedVariableLabel = computed(() => variableLabel(mainStore.selected_variable.var ?? 'Value'));
const selectedVariableUnit = computed(() => displayUnit(mainStore.selected_variable.var ?? ''));
const selectedVariableAxisName = computed(() =>
    selectedVariableUnit.value ? `${selectedVariableLabel.value} (${selectedVariableUnit.value})` : selectedVariableLabel.value
);

const requestParams = computed<ProfileRequest | null>(() => {
    const lat = props.selectedPoint?.lat;
    const lng = props.selectedPoint?.lng;
    const dt = profileDt.value;
    const variable = mainStore.selected_variable?.var;
    const source = mainStore.selected_variable?.source;
    if (typeof lat !== 'number' || typeof lng !== 'number' || !dt || !variable || !source) {
        return null;
    }
    const parsed = moment(dt);
    if (!parsed.isValid()) return null;
    return {
        source: source,
        var: variable,
        lat,
        lng,
        dt: parsed.utc().format('YYYY-MM-DDTHHmmss'),
        // The Depth tab's own bin-mode toggle, mirrored via the store — daily/
        // monthly resolve to that calendar day/month's mean at the backend
        // regardless of the exact hour in `dt`, so this only needs to be part
        // of the request, not folded into `dt` itself.
        binMode: mainStore.exploreBinMode,
    };
});

const statusMessage = computed(() => {
    if (profilerCol.value) return profilePoints.value.length || sensorPoints.value.length ? '' : 'No model or sensor data in this bin';
    if (!requestParams.value) return 'Click anywhere on the map to load a profile';
    if (loading.value) return 'Loading profile...';
    if (outOfDomain.value) return `Outside the model domain — no profile here (nearest model cell is ${outOfDomain.value.distanceKm.toFixed(0)} km away)`;
    if (errorMessage.value) return errorMessage.value;
    if (!profilePoints.value.length) return 'No profile data returned for this location';
    return '';
});

const chartResizeHandler = () => {
    profileChart?.resize();
};

onMounted(async () => {
    registerEchartsDarkTheme();
    ensureChart();
    renderChart(profilePoints.value);
    window.addEventListener('resize', chartResizeHandler);
});

onBeforeUnmount(() => {
    window.removeEventListener('resize', chartResizeHandler);
    profileChart?.dispose();
    profileChart = null;
    cancelRequest();
});

watch([requestParams, isOpen, castMode, gliderMode, profilerCol], ([params, open, cast, glider, col]) => {
    if (open && col && !cast && !glider) {
        cancelRequest();
        loading.value = false;
        errorMessage.value = null;
        outOfDomain.value = null;
        sensorPoints.value = columnPoints(col.sensor);
        updateChart(columnPoints(col.model));
    } else if (open && params && !cast && !glider) {
        fetchProfile(params);
    } else {
        clearChart();
    }
}, { immediate: true, flush: 'post' });

// Cross-section columns added with the + above the section, fetched like the
// clicked point and drawn beside it in their pin colours.
const pinProfiles = ref<{ name: string, km: number, lat: number, lng: number, color: string, points: ProfilePoint[] }[]>([]);
const sectionPins = computed(() => (mainStore.activeBottomTab === 'crossSection' ? mainStore.crossSectionPins : []));
let pinSequence = 0;
watch([sectionPins, requestParams, isOpen], async ([pins, params, open]) => {
    const seq = ++pinSequence;
    if (!open || !params || !pins.length) {
        if (pinProfiles.value.length) { pinProfiles.value = []; renderChart(profilePoints.value); }
        return;
    }
    const results = await Promise.all(pins.map(p => axios.post(`${apiBaseUrl}/getProfile`, profilePayload(params, p.lat, p.lng))
        .then(r => normalizeProfileResponse(r.data)).catch(() => [] as ProfilePoint[])));
    if (seq !== pinSequence) return;
    pinProfiles.value = pins.map((p, i) => ({ name: `${p.km.toFixed(1)} km`, km: p.km, lat: p.lat, lng: p.lng, color: p.color, points: results[i]! }));
    renderChart(profilePoints.value);
}, { deep: true, flush: 'post' });

// ── CSV ─────────────────────────────────────────────────────────────────────
// One file per drawn profile (clicked point, profiler sensor, cross-section
// pins), plus a long "All profiles" file when more than one is drawn.
// Cast and glider modes provide their own registry in their components.
const { sourceLabel } = useModelSource();
const profilerSensor = computed(() => {
    const col = profilerCol.value;
    return col ? mainStore.sensors.find(s => s.id === col.sensorId) ?? null : null;
});
const csvContext = computed<CsvContext | null>(() => {
    const v = mainStore.selected_variable.var;
    const col = profilerCol.value;
    const lat = col ? profilerSensor.value?.latitude : props.selectedPoint?.lat;
    const lng = col ? profilerSensor.value?.longitude : props.selectedPoint?.lng;
    if (!v || lat == null || lng == null || castMode.value || gliderMode.value) return null;
    const t = csvTimestamp(col ? col.dt : profileDt.value as string);
    return {
        source: 'model',
        sourceLabel: `${sourceLabel()} model`,
        sourceUrl: null,
        citation: modelCitations(mainStore.selected_variable.source),
        variable: v,
        variableName: variableLabel(v),
        unit: displayUnit(v),
        depth: null,
        locationLabel: `${Math.abs(lat).toFixed(3)}${lat >= 0 ? 'N' : 'S'} ${Math.abs(lng).toFixed(3)}${lng >= 0 ? 'E' : 'W'}`,
        latitude: lat,
        longitude: lng,
        timeRange: [t, t],
    };
});
const csvExport = provideCsvExport(csvContext);
const csvDatasets = csvExport.datasets;
csvExport.register((): CsvDataset[] => {
    const ctx = csvContext.value;
    if (!ctx) return [];
    const v = ctx.variable;
    const u = ctx.unit || null;
    const mode = profilerCol.value?.binMode ?? mainStore.exploreBinMode;
    const bin: CsvMetaEntry = ['bin', mode === 'hourly' ? 'nearest output' : `${mode} mean`];
    const sensor = profilerSensor.value;
    const sensorName = sensor?.name ?? profilerCol.value?.sensorId ?? '';
    const profiles = [
        { name: profilerCol.value ? 'model' : 'clicked point', label: profilerCol.value ? `Model (${sourceLabel()})` : 'Clicked point',
          slug: 'profile-model', lat: ctx.latitude, lng: ctx.longitude, points: profilePoints.value, meta: csvMeta(ctx, [bin]) },
        ...(sensorPoints.value.length ? [{ name: 'sensor', label: `Sensor (${sensorName})`, slug: 'profile-sensor',
            lat: ctx.latitude, lng: ctx.longitude, points: sensorPoints.value,
            meta: csvMeta({ ...ctx, source: 'sensor', sourceLabel: `sensor — ${sensorName}`, sourceUrl: sensorSourceUrl(sensor), citation: undefined }, [bin]) }] : []),
        ...pinProfiles.value.map(p => ({ name: `section ${p.name}`, label: `Section ${p.name}`, slug: `profile-section-${p.km.toFixed(1)}km`,
            lat: p.lat, lng: p.lng, points: p.points,
            meta: csvMeta({ ...ctx, latitude: p.lat, longitude: p.lng }, [bin, ['section_distance_km', Number(p.km.toFixed(2))]]) })),
    ].filter(p => p.points.length);
    const sorted = (pts: ProfilePoint[]) => [...pts].sort((a, b) => a.depth - b.depth);
    const columns = [{ header: 'depth', accessorKey: 'depth', unit: 'm' }, { header: 'value', accessorKey: 'value', unit: u }];
    const files: CsvDataset[] = profiles.map(p => ({
        label: p.label, slug: p.slug, columns, meta: p.meta,
        rows: sorted(p.points).map(pt => ({ depth: pt.depth, value: toDisplayValue(v, pt.value) })),
    }));
    if (profiles.length > 1) {
        files.unshift({
            label: 'All profiles', slug: 'profiles',
            columns: [{ header: 'profile', accessorKey: 'profile' }, { header: 'latitude', accessorKey: 'lat' },
                { header: 'longitude', accessorKey: 'lng' }, ...columns],
            rows: profiles.flatMap(p => sorted(p.points).map(pt => ({
                profile: p.name, lat: coord(p.lat), lng: coord(p.lng), depth: pt.depth, value: toDisplayValue(v, pt.value),
            }))),
            meta: csvMeta({ ...ctx, latitude: null, longitude: null,
                sourceLabel: sensorPoints.value.length ? `${sourceLabel()} model and sensor — ${sensorName}` : ctx.sourceLabel }, [bin]),
        });
    }
    return files;
});

// Re-render off the already-fetched (canonical) points when the display unit
// changes — no refetch needed, only the conversion applied at render time.
watch(() => mainStore.unitPreference[mainStore.selected_variable.var], () => {
    renderChart(profilePoints.value);
});

function ensureChart() {
    if (profileChart || !chartContainer.value) return;
    profileChart = echarts.init(chartContainer.value, 'dark', { renderer: 'canvas' });
}

function renderChart(points: ProfilePoint[]) {
    if (!chartContainer.value) return;
    ensureChart();
    if (!profileChart) return;

    const varId = mainStore.selected_variable.var;
    const toData = (pts: ProfilePoint[]) => [...pts].sort((a, b) => a.depth - b.depth)
        .map((point) => [toDisplayValue(varId, point.value), point.depth]);
    const data = toData(points);
    const sensorData = toData(sensorPoints.value);
    const withSensor = sensorData.length > 0;
    const pins = pinProfiles.value;
    const named = withSensor || pins.length > 0;

    const option = {
        tooltip: {
            trigger: 'axis',
            axisPointer: { type: 'cross' },
            formatter: (params: any) => {
                const entries = (params ?? []) as { seriesName: string, value: [number | null, number | null] }[];
                if (!entries.length) return '';
                const depth = entries[0]!.value?.[1];
                const lines = entries.map(e => `${named ? e.seriesName : 'Value'}: ${e.value?.[0] == null ? '–' : formatDisplayValue(varId, e.value[0], { unit: true })}`);
                return `${selectedVariableLabel.value}<br/>${lines.join('<br/>')}<br/>Depth: ${depth != null ? fmtDepth(depth) : '–'}`;
            }
        },
        legend: { show: named, top: 0, itemWidth: 14, textStyle: { fontSize: 10 } },
        grid: { left: 32, right: 20, top: named ? 26 : 12, bottom: 12 },
        toolbox: {
            feature: {
                saveAsImage: {}
            }
        },
        xAxis: {
            type: 'value',
            name: selectedVariableAxisName.value,
            nameLocation: 'middle',
            nameGap: 24,
            axisLine: { show: true },
            scale: true,
            // A 300px-wide drawer fits about four labels; drop any that still collide.
            splitNumber: 4,
            axisLabel: { hideOverlap: true }
        },
        yAxis: {
            type: 'value',
            name: 'Depth (m)',
            nameLocation: 'middle',
            inverse: true,
            axisLine: { show: true },
            scale: true
        },
        series: [
            {
                name: withSensor ? 'Model' : pins.length ? 'Clicked' : selectedVariableLabel.value,
                type: 'line',
                // type: "scatter",
                // showSymbol: false,
                smooth: true,
                // Model levels are discrete, so mark them — but small.
                showSymbol: true,
                symbolSize: 3,
                data,
                // lineStyle: {
                //     width: 1,
                //     color: mainStore.colors.model.line,
                //     shadowColor: mainStore.colors.model.shadow,
                //     shadowBlur: 3,
                // },
                // // areaStyle: { opacity: data.length ? 0.25 : 0 }
                // itemStyle: {
                //     color: mainStore.colors.model.line,
                //     borderColor: mainStore.colors.model.line,
                //     borderWidth: 1,
                //     shadowColor: mainStore.colors.model.shadow,
                //     shadowBlur: 3,
                // },
                lineStyle: { width: 1.5, color: mainStore.colors.model.line },
                itemStyle: { color: mainStore.colors.model.line },
            },
            ...(withSensor ? [{
                name: 'Sensor', type: 'line', showSymbol: true, symbolSize: 3, data: sensorData,
                lineStyle: { width: 1.5, color: mainStore.colors.observation.line },
                itemStyle: { color: mainStore.colors.observation.line },
            }] : []),
            ...pins.map(p => ({
                name: p.name, type: 'line', smooth: true, showSymbol: true, symbolSize: 3, data: toData(p.points),
                lineStyle: { width: 1.5, color: p.color }, itemStyle: { color: p.color },
            })),
        ],
        animation: false
    }
    profileChart.setOption(option, true);

    profileChart.resize();
}

function normalizeProfileResponse(data: any): ProfilePoint[] {
    if (!data) return [];

    if (Array.isArray(data)) {
        return data.map(normalizeEntry).filter(Boolean) as ProfilePoint[];
    }

    if (Array.isArray(data.profile)) {
        return data.profile.map(normalizeEntry).filter(Boolean) as ProfilePoint[];
    }

    if (Array.isArray(data.data)) {
        return data.data.map(normalizeEntry).filter(Boolean) as ProfilePoint[];
    }

    if (Array.isArray(data.depth) && Array.isArray(data.value) && data.depth.length === data.value.length) {
        return data.depth.map((depthValue: any, idx: number) => {
            const depth = toNumber(depthValue);
            const value = toNumber(data.value?.[idx]);
            if (depth === null || value === null) return null;
            return { depth, value };
        }).filter(Boolean) as ProfilePoint[];
    }

    return [];
}

function normalizeEntry(entry: any): ProfilePoint | null {
    if (!entry) return null;
    if (Array.isArray(entry) && entry.length >= 2) {
        const first = toNumber(entry[0]);
        const second = toNumber(entry[1]);
        if (first !== null && second !== null) {
            return { depth: first, value: second };
        }
    }
    if (typeof entry === 'object') {
        const depth = toNumber(entry.depth ?? entry.z ?? entry.depth_m);
        const value = toNumber(entry.value ?? entry.var ?? entry.t ?? entry.temperature ?? entry.salinity);
        if (depth !== null && value !== null) {
            return { depth, value };
        }
    }
    return null;
}

function toNumber(value: any): number | null {
    const num = Number(value);
    return Number.isFinite(num) ? num : null;
}

async function fetchProfile(params: ProfileRequest) {
    loading.value = true;
    sensorPoints.value = [];
    errorMessage.value = null;
    outOfDomain.value = null;
    cancelRequest();
    currentController = new AbortController();
    const currentRequest = ++requestSequence;

    try {
        const response = await axios.post(`${apiBaseUrl}/getProfile`, profilePayload(params, params.lat, params.lng), { signal: currentController.signal });

        if (currentRequest !== requestSequence) return;
        const normalized = normalizeProfileResponse(response.data);
        if (!normalized.length) {
            errorMessage.value = 'No profile data returned for this location';
        }
        updateChart(normalized);
    } catch (error: any) {
        const isCanceled = axios.isCancel(error) || error?.name === 'CanceledError';
        if (isCanceled) return;
        const domain = asOutsideDomainError(error);
        if (domain) {
            outOfDomain.value = domain;
        } else {
            errorMessage.value = error?.message ? `Unable to load profile: ${error.message}` : 'Unable to load profile';
        }
        updateChart([]);
    } finally {
        loading.value = false;
    }
}

function profilePayload(params: ProfileRequest, lat: number, lng: number) {
    return { source: params.source, var: params.var, lat, lng, dt: params.dt, bin_mode: params.binMode };
}

function updateChart(points: ProfilePoint[]) {
    profilePoints.value = points;
    renderChart(points);
}

function clearChart() {
    cancelRequest();
    loading.value = false;
    errorMessage.value = null;
    outOfDomain.value = null;
    profilePoints.value = [];
    sensorPoints.value = [];
    renderChart([]);
}

function cancelRequest() {
    if (currentController) {
        currentController.abort();
        currentController = null;
    }
}
</script>

<style scoped>
.drawer-header {
    line-height: 1.25;
}

.title-text {
    font-weight: 500;
    font-size: 12.5px;
    color: var(--ui-text);
}

.subtitle-text {
    font-size: 11px;
    color: var(--ui-text-muted);
}

.profile-chart-wrapper {
    flex: 1;
    position: relative;
    /* min-height: 200px; */
    height: calc(100% - 38px);
    /* margin-top: 6px; */
    /* background:red; */
}

.profile-chart {
    width: 100%;
    height: 100%;
    /* background-color: blue; */
}

.profile-chart-overlay {
    position: absolute;
    inset: 0;
    display: flex;
    justify-content: center;
    align-items: center;
    text-align: center;
    padding: 12px;
    font-size: 0.85rem;
    line-height: 1.4;
    z-index: 9999;
}

.profile-chart-overlay:not(.loading) {
    color: var(--ui-text-muted);
    background: var(--ui-bg-muted);
}

.profile-chart-overlay.loading {
    background: rgba(13, 15, 17, 0.4);
}

.profile-chart-overlay.error {
    color: var(--ui-error);
}

</style>
