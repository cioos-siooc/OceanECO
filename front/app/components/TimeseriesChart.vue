<template>
    <div class="global-chart-wrapper" style="width: 100%; height: 100%;">
        <div ref="chartContainer" style="width: 100%; height: 100%;"/>
        <div v-if="loading" class="global-chart-overlay">
            <UIcon name="i-mdi-loading" class="animate-spin size-[40px] text-primary" />
        </div>

        <!-- <UButton variant="ghost" class="size-[18px] p-0 justify-center shrink-0 chart-info" @click="showChartInfo = true">
            <UIcon name="i-mdi-information-variant" class="size-[14px] text-yellow-400" />
        </UButton> -->

        <!-- CHART USAGE AND PLOTS HELP DIALOG -->
        <UModal v-model:open="showChartInfo" :ui="{ content: 'max-w-[75vw]' }">
            <template #content>
            <div class="p-5 bg-elevated rounded-lg">
                <img :src="timeseriesChartHelpImg" alt="Timeseries Chart Help" class="block w-full h-auto">
            </div>
            </template>
        </UModal>
    </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue';
import * as echarts from '@/utils/echarts';
import { registerEchartsDarkTheme } from '~~/composables/useEchartsTheme';
import { computeNightRanges } from '~~/composables/useSunCalc';
import moment from 'moment-timezone';
import { APP_TIMEZONE } from '@/config/app';
import { chart as chartPalette } from '@/config/palette';
import { fmtDepth } from '@/utils/format';
import { floorToBin } from '~~/composables/useTimeDepthWindow';
import timeseriesChartHelpImg from '../../public/timeseriesChartHelp.png';

import { useMainStore } from '../stores/main';
import { useVariableRegistry } from '~~/composables/useVariableRegistry';
import { csvBinMeta, csvMeta, csvModelColumn, csvTimestamp, useCsvExport, type CsvDataset } from '~~/composables/useCsvExport';
import { modelCitations } from '@/config/citations';
import { describeObsFilter, matchesTime, matchingIntervals } from '@/utils/obsFilter';
import { useModelSource } from '~~/composables/useModelSource';

// The two vertical markers on the time axis: "Now" is context (muted, dashed),
// "Map" is the instant the raster shows, so it takes the accent.
const NOW_MARK = {
    lineStyle: { color: chartPalette.muted, width: 1, type: [2, 3] },
    label: { show: true, position: 'insideEndTop', formatter: 'Now', color: chartPalette.muted, fontSize: 10.5, fontFamily: chartPalette.fontSans },
};
const MAP_MARK = {
    lineStyle: { color: chartPalette.accent, width: 1, type: 'solid', opacity: 0.7 },
    label: { show: true, position: 'insideEndTop', formatter: 'Map', color: chartPalette.accent, fontSize: 10.5, fontFamily: chartPalette.fontSans },
};
// The observation period's out-of-period shading; past this many bands (day/night
// over a long window) it would only be noise.
const OUTSIDE_PERIOD_FILL = chartPalette.outsidePeriod;
const MAX_PERIOD_BANDS = 400;
const mainStore = useMainStore();
const { isForecast, sourceLabel } = useModelSource();
const { displayUnit, variableDecimals, formatDisplayValue } = useVariableRegistry();

const chartContainer = ref<HTMLDivElement | null>(null);
let chart: echarts.ECharts | null = null;
let model_timestamps: number[] = [];
let _statsLegendHandler: ((params: any) => void) | null = null;
let zrClickHandler: ((evt: any) => void) | null = null;

const loading = ref(false);
// Last data handed to `plot()`, kept for CSV export (see the export block below).
type PlotSeries = { time?: (string | number)[]; value?: (number | null)[]; depth?: number | null } | null;
type ClimateRow = { requested_date: string; mean: number | null; min: number | null; max: number | null };
/** One instrument's own series when a multi-instrument sensor is compared (see ExplorePanel). */
type InstrumentSeries = { id: string; label: string; time: (string | number)[]; value: (number | null)[] };
const lastPlot = ref<{ model: PlotSeries; climate: ClimateRow[] | null; sensor: PlotSeries; instruments: InstrumentSeries[] | null } | null>(null);
// Which legend entries are currently switched on. Read by the CSV export so a
// download mirrors what's actually drawn. `setOption(…, true)` on every re-plot
// resets ECharts' own legend state, so this is re-seeded there rather than kept
// across plots.
const legendSelected = ref<Record<string, boolean>>({});
type LegendSelectChanged = { name: string; selected: Record<string, boolean> };
let _legendSelectionHandler: ((params: LegendSelectChanged) => void) | null = null;

/**
 * Time domain. By default the chart spans `midDate ± dfnDays` — the map clock's
 * neighbourhood, which is what this chart showed when it was the Timeseries
 * tab's whole reason to exist. Hosts that own their own window (the Depth tab
 * pages through 14-day / 1-year / 20-year spans) pass it explicitly instead, so
 * the line chart lines up with the section above it.
 *
 * `dayNight` is a tri-state string, not a boolean, on purpose: Vue coerces an
 * absent Boolean-typed prop to `false` rather than leaving it undefined, so a
 * `props.flag ?? autoRule` default silently never reaches the auto rule and the
 * bands vanish for every host that doesn't pass the prop. 'auto' follows window
 * length — dusk/dawn bands read well across a fortnight and turn into an
 * unreadable moiré across a year.
 */
const props = defineProps<{
    windowStart?: Date | null
    windowEnd?: Date | null
    dayNight?: 'auto' | 'on' | 'off'
    /**
     * Plot-area gutters. The default 160px left gutter makes room for the
     * vertical legend. A host stacking this chart beneath a time-depth section
     * overrides both to the section's own fixed margins, since two panels
     * sharing an x-axis have to share a plot area or the eye can't read across
     * them — and pairs it with `legendLayout: 'top'` so nothing needs the space.
     */
    gridLeft?: number
    gridRight?: number
    legendLayout?: 'left' | 'top'
    /** Host's bin resolution; picks the hover timestamp format (hours are noise on daily/monthly bins). */
    binMode?: 'hourly' | 'daily' | 'monthly'
}>();

const hoverTimeFormat = computed(() => ({
    hourly: 'DD MMM, HH:mm',
    daily: 'DD MMM YYYY',
    monthly: 'MMM YYYY',
})[props.binMode ?? 'hourly']);

const gridConfig = computed(() => ({
    left: props.gridLeft ?? 160,
    right: props.gridRight ?? 30,
    top: props.legendLayout === 'top' ? 34 : 30,
    bottom: 30,
}));

const legendConfig = computed(() => props.legendLayout === 'top'
    ? { show: true, orient: 'horizontal' as const, left: 'center', top: 0, itemWidth: 12, itemHeight: 8, textStyle: { fontSize: 9 } }
    : { show: true, orient: 'vertical' as const, left: 'left', top: 'center', itemWidth: 15, itemHeight: 10, textStyle: { fontSize: 10 } });

const DFN = computed(() => mainStore.dfnDays);
const midDate = computed(() => mainStore.midDate ?? moment.utc());

const TZ = APP_TIMEZONE;
const windowStartLocal = computed(() => props.windowStart
    ? moment(props.windowStart).tz(TZ)
    : midDate.value.clone().tz(TZ).subtract(DFN.value, 'days'));
const windowEndLocal = computed(() => props.windowEnd
    ? moment(props.windowEnd).tz(TZ)
    : midDate.value.clone().tz(TZ).add(DFN.value, 'days'));
const dayNightVisible = computed(() => {
    const mode = props.dayNight ?? 'auto';
    if (mode !== 'auto') return mode === 'on';
    return windowEndLocal.value.diff(windowStartLocal.value, 'days') <= 40;
});

const showChartInfo = ref(false);

///////////////////////////////////  LIFECYCLE  ///////////////////////////////////

onMounted(() => {
    registerEchartsDarkTheme();
    initChart();
});

onBeforeUnmount(() => {
    if (chart && zrClickHandler) {
        try { chart.getZr().off('click', zrClickHandler); } catch { /* best-effort: the map, layer or chart may already be gone */ }
    }
    if (chart) {
        try { chart.dispose(); } catch { /* best-effort: the map, layer or chart may already be gone */ }
        chart = null;
    }
});

///////////////////////////////////  INIT  ///////////////////////////////////

function initChart() {
    if (!chartContainer.value) return;

    try { if (chart) { chart.dispose(); chart = null; } } catch { /* best-effort: the map, layer or chart may already be gone */ }
    chart = echarts.init(chartContainer.value, 'dark', { renderer: 'canvas' });

    chart.setOption({
        tooltip: { trigger: 'axis', valueFormatter: (v: any) => formatDisplayValue(mainStore.selected_variable.var, v) },
        toolbox: {
            feature: {
                dataZoom: { yAxisIndex: 'none' },
                dataView: { readOnly: true },
                saveAsImage: {}
            }
        },
        legend: legendConfig.value,
        xAxis: { type: 'time' },
        yAxis: { type: 'value', min: 'dataMin', max: 'dataMax' },
        grid: gridConfig.value,
        series: []
    });
    chart.resize();

    // ZRender click: snap to nearest model timestamp and update store dt
    try {
        let lastClickedX: number | null = null;
        zrClickHandler = (evt: any) => {
            if (!chart || !model_timestamps.length) return;

            const px = evt.event.zrX;
            const py = evt.event.zrY;
            if (!chart.containPixel('grid', [px, py])) return;
            const converted = chart.convertFromPixel('grid', [px, py]);
            if (!converted || converted[0] === undefined) return;

            const clickX = Number(converted[0]);

            // Binary search for nearest model timestamp
            let low = 0;
            let high = model_timestamps.length - 1;
            let bestIdx = 0;
            while (low <= high) {
                const mid = Math.floor((low + high) / 2);
                const midVal = model_timestamps[mid] as number;
                const bestVal = model_timestamps[bestIdx] as number;
                if (Math.abs(midVal - clickX) < Math.abs(bestVal - clickX)) bestIdx = mid;
                if (midVal < clickX) low = mid + 1;
                else if (midVal > clickX) high = mid - 1;
                else break;
            }

            let finalX = model_timestamps[bestIdx] as number;

            // `model_timestamps` isn't always a real model instant — ExplorePanel's
            // depth-section line chart feeds this component hour-floored bin starts
            // (its own aggregation grid, not SalishSeaCast's actual :30-past-the-hour
            // output times), which would otherwise send the map's clock to an hour
            // with no matching raster tile. Snap to the nearest timestamp the raster
            // layer actually has, when we know what those are.
            //
            // Hourly-only: `rasterDts` (mainStore.variables[].dts) is synthesized from
            // the pipeline's own sync log, which only covers the recent hourly-tile
            // window — SalishSeaCast_daily's archive reaches back ~two decades further
            // (see extract_profile.py). In daily/monthly bin mode the raster layer's tile
            // is keyed by calendar day/month, not one of these hourly instants, so
            // snapping to `rasterDts` here would drag every pre-2026 click up to the
            // first hourly-covered date instead of the day/month actually clicked.
            if (mainStore.exploreBinMode === 'hourly') {
                const rasterDts = mainStore.variables.find(
                    v => v.source === mainStore.selected_variable.source && v.var === mainStore.selected_variable.var
                )?.dts;
                if (rasterDts?.length) {
                    let best = 0;
                    for (let i = 1; i < rasterDts.length; i++) {
                        if (Math.abs(rasterDts[i] - finalX) < Math.abs(rasterDts[best] - finalX)) best = i;
                    }
                    finalX = rasterDts[best];
                }
            }

            if (finalX !== lastClickedX) {
                lastClickedX = finalX;
                mainStore.updateSelectedVariable({ dt: moment.utc(finalX) });
            }
        };
        chart.getZr().on('click', zrClickHandler);
    } catch (e) {
        console.warn('Failed to attach ZRender click handler:', e);
    }
}

///////////////////////////////////  EXPOSED  ///////////////////////////////////

async function fetchAndPlot(
    lat: number,
    lon: number,
    getModelData: () => Promise<any>,
    getClimData: () => Promise<any>,
    getSensorData: () => Promise<any>
) {
    loading.value = true;
    try {
        const [modelResp, climResp, sensorResp] = await Promise.allSettled([
            getModelData(),
            getClimData(),
            getSensorData(),
        ]);

        const model = modelResp.status === 'fulfilled' ? modelResp.value?.data ?? null : null;
        const clim = climResp.status === 'fulfilled' ? climResp.value?.data ?? null : null;
        const sensor = sensorResp.status === 'fulfilled' ? sensorResp.value?.data ?? null : null;

        if (modelResp.status === 'rejected' && modelResp.reason?.code !== 'ERR_CANCELED')
            console.error('Model timeseries error:', modelResp.reason);
        if (climResp.status === 'rejected' && climResp.reason?.code !== 'ERR_CANCELED')
            console.warn('Climate timeseries error:', climResp.reason);
        if (sensorResp.status === 'rejected' && sensorResp.reason?.code !== 'ERR_CANCELED')
            console.warn('Sensor timeseries error:', sensorResp.reason);

        plot(model, clim, sensor);
    } finally {
        loading.value = false;
    }
}

/**
 * `instruments` (optional, ExplorePanel's "Compare instruments") replaces the
 * single merged sensor line with one line per instrument, highest priority
 * first, and adds a panel beneath plotting each later instrument minus the
 * first. All instrument series share one time grid (the host bins them alike),
 * so the differences are taken index by index.
 */
function plot(modelData: any, climateData: any, sensorData: any | null, instruments: InstrumentSeries[] | null = null) {
    if (!chart) return;
    // Kept for CSV export: both callers (this component's own fetchAndPlot and
    // ExplorePanel) funnel through here, so this is the one place that always
    // sees what actually got drawn.
    const comparing = (instruments ?? []).filter(i => i.time.length > 0 && i.value.some(v => v != null));
    lastPlot.value = { model: modelData, climate: climateData, sensor: sensorData, instruments: comparing.length > 1 ? comparing : null };
    const tz = APP_TIMEZONE;

    const lat = mainStore.lastClickedMapPoint?.lat;
    const lng = mainStore.lastClickedMapPoint?.lng;

    const varId = mainStore.selected_variable.var;

    // model/climate/sensor values arrive already converted to the current
    // display unit — every fetch composable behind these (useModelTimeseries,
    // useDepthProfileFetch, useClimateTimeseries, useSensorTimeseries)
    // converts at the source, so no per-chart conversion happens here.
    // A non-empty timestamp list is not enough. ExplorePanel builds the model
    // series locally from its depth-section grid, so it always hands over a
    // full clock — every value null when the point is outside the model domain
    // or the level is below the seabed. Counting that as data drew no line but
    // still put "Model" in the legend, which is the same false claim the depth
    // readouts used to make: something is here, it just isn't showing.
    const hasModelData = modelData && Array.isArray(modelData.time) && modelData.time.length > 0
        && Array.isArray(modelData.value) && modelData.value.some((v: any) => v != null);
    let __series_model: any[] = [];
    if (hasModelData) {
        model_timestamps = modelData.time.map((t: any) => moment.utc(t).valueOf());
        __series_model = model_timestamps.map((t: number, i: number) => [
            moment.utc(t).tz(tz).format(),
            modelData.value[i]
        ]);
    }

    const startLocal = windowStartLocal.value.clone();
    const endLocal = windowEndLocal.value.clone();
    // ~110 px per label keeps 'DD MMM YYYY' from colliding.
    const xTicks = timeTicks(startLocal, endLocal, props.binMode ?? 'hourly', Math.max(2, Math.floor(chart.getWidth() / 110)));

    // Night mark areas
    const markAreaData: any[] = [];
    if (!dayNightVisible.value) {
        // Left empty: across a multi-year window the bands collapse into noise.
    } else if (typeof lat === 'number' && typeof lng === 'number') {
        const nights = computeNightRanges({ lat, lng, tz, startLocalIso: startLocal.format(), endLocalIso: endLocal.format() });
        for (let i = 0; i < nights.length - 1; i++) {
            const nightEnd = nights[i]?.[1];
            const nextStart = nights[i + 1]?.[0];
            if (nightEnd && nextStart) markAreaData.push([{ xAxis: nightEnd }, { xAxis: nextStart }]);
        }
    } else {
        let day = startLocal.clone().startOf('day').subtract(1, 'day');
        const lastDay = endLocal.clone().endOf('day').add(1, 'day');
        while (day.isBefore(lastDay)) {
            const n1Start = day.clone().hour(0).minute(0).format();
            const n1End = day.clone().hour(6).minute(0).format();
            const n2Start = day.clone().hour(20).minute(0).format();
            const n2End = day.clone().add(1, 'day').startOf('day').format();
            if (moment(n1End).isAfter(startLocal) && moment(n1Start).isBefore(endLocal)) {
                markAreaData.push([
                    { xAxis: moment(n1Start).isBefore(startLocal) ? startLocal.format() : n1Start },
                    { xAxis: moment(n1End).isAfter(endLocal) ? endLocal.format() : n1End }
                ]);
            }
            if (moment(n2End).isAfter(startLocal) && moment(n2Start).isBefore(endLocal)) {
                markAreaData.push([
                    { xAxis: moment(n2Start).isBefore(startLocal) ? startLocal.format() : n2Start },
                    { xAxis: moment(n2End).isAfter(endLocal) ? endLocal.format() : n2End }
                ]);
            }
            day = day.add(1, 'day');
        }
    }

    const selectedXLocal = mapLineX(mainStore.selected_variable.dt);

    // Determine y-axis decimal precision from data range
    const axisDecimals = (() => {
        const values: number[] = [];
        // Skip gaps first: Number(null) is 0, which would stretch the range down to 0.
        const push = (arr: any[] | undefined) => { if (Array.isArray(arr)) arr.forEach(v => { if (v == null) return; const n = Number(v); if (Number.isFinite(n)) values.push(n); }); };
        push(modelData?.value);
        if (Array.isArray(climateData)) climateData.forEach(row => push([row?.mean, row?.min, row?.max]));
        if (sensorData?.value) push(sensorData.value);
        comparing.forEach(i => push(i.value));
        if (!values.length) return 0;
        // Reduce rather than Math.max(...values)/Math.min(...values): a variable-depth
        // ("profiler") sensor can return well over 100k points for a single depth band in
        // a normal date range, and spreading that many arguments into Math.max/min throws
        // "Maximum call stack size exceeded" (V8's argument-count limit, ~65k-125k).
        let vMin = Infinity, vMax = -Infinity;
        for (const v of values) { if (v < vMin) vMin = v; if (v > vMax) vMax = v; }
        const range = vMax - vMin;
        if (!Number.isFinite(range)) return 0;
        if (range < 1) return 3;
        if (range < 5) return 2;
        if (range < 10) return 1;
        return 0;
    })();

    const hasClimate = Array.isArray(climateData) && climateData.length > 0;
    const hasSensorData = sensorData && Array.isArray(sensorData.time) && sensorData.time.length > 0;
    // Comparing needs a second instrument with data, or there is nothing to compare.
    const hasInstruments = comparing.length > 1;

    // A variable-depth ("profiler") sensor queried fine but had no cast near the
    // currently selected depth in this window — distinct from "no sensor selected",
    // which just leaves sensorData null. See extractSensorTimeseries.py's profiler
    // branch, which returns this well-formed empty shape rather than a 404.
    const isProfilerNoCast = mainStore.selectedSensor?.depth === -1 && sensorData
        && Array.isArray(sensorData.time) && sensorData.time.length === 0;

    if (!hasModelData && !hasClimate && !hasSensorData && !hasInstruments) {
        chart.setOption({
            graphic: [{ type: 'text', left: 'center', top: 'middle', style: { text: 'No data available', fill: 'rgba(255,255,255,0.4)', fontSize: 16 } }],
            legend: { data: [] },
            series: []
        }, true);
        chart.resize();
        return;
    }

    const option: any = {
        // New data replaces the old in one frame, when the loading spinner clears; a tween reads as a late update.
        animation: false,
        graphic: [{
            type: 'text',
            right: 10,
            top: 6,
            style: isProfilerNoCast
                ? { text: `No sensor cast near ${sensorData.depth != null ? fmtDepth(sensorData.depth) : 'this depth'} in this window`, fill: 'rgba(255,255,255,0.4)', fontSize: 11 }
                : { text: '' }
        }],
        legend: { ...legendConfig.value, icon: 'rect' },
        tooltip: {
            trigger: 'none',
            axisPointer: {
                type: 'cross',
                animation: true,
                label: {
                    shadowBlur: 0,
                    shadowOffsetX: 0,
                    shadowOffsetY: 0,
                    // The x label is a timestamp and formats itself; only the value
                    // axis needs rounding, or it reads out raw floats (8.282905).
                    formatter: (p: any) => p.axisDimension === 'y'
                        ? formatDisplayValue(varId, p.value)
                        : moment.parseZone(p.value).format(hoverTimeFormat.value)
                }
            },
            // formatter: (params: any) => {
            //     if (!Array.isArray(params)) return '';
            //     const timeStr = moment.parseZone(params[0]?.value?.[0] ?? params[0]?.axisValue).format('DD MMM, HH:mm');
            //     let out = `<b>${timeStr}</b><br/>`;
            //     for (const p of params) {
            //         const val = Array.isArray(p.value) ? p.value[1] : p.value;
            //         out += `<span style="color:${p.color}">●</span> ${Number(val).toFixed(3)}<br/>`;
            //     }
            //     return out;
            // }
        },
        toolbox: { feature: { saveAsImage: {} } },
        grid: gridConfig.value,
        xAxis: {
            type: 'time',
            min: startLocal.format(),
            max: endLocal.format(),
            axisTick: { customValues: xTicks },
            axisLabel: {
                customValues: xTicks,
                formatter: (v: any) => {
                    const m = moment.tz(v, APP_TIMEZONE);
                    const mode = props.binMode ?? 'hourly';
                    if (mode === 'monthly') return m.format('MMM YYYY');
                    if (mode === 'daily') return m.format('DD MMM YYYY');
                    // Hourly: midnight ticks name the day; any other tick only needs the time.
                    return m.hours() === 0 && m.minutes() === 0 ? m.format('DD MMM') : m.format('HH:mm');
                }
            }
        },
        yAxis: {
            type: 'value',
            min: 'dataMin',
            max: 'dataMax',
            name: displayUnit(varId),
            nameLocation: 'center',
            axisLabel: { formatter: (v: any) => Number(v).toFixed(Math.min(axisDecimals, variableDecimals(varId))) }
        },
        series: []
    };

    const dayNightSeries: any = {
        name: 'Day/Night',
        type: 'line',
        data: [],
        markArea: {},
        itemStyle: { color: 'rgba(255,255,0,0.35)' }, // legend swatch; the 5% fill would be invisible
        markLine: {
            symbol: ['none', 'none'],
            silent: true,
            data: [
                {
                    xAxis: moment.tz(moment(), tz).format(),
                    ...NOW_MARK
                },
                {
                    xAxis: selectedXLocal,
                    ...MAP_MARK
                }
            ]
        },
        showSymbol: false
    };
    if (markAreaData.length > 0) {
        dayNightSeries.markArea = { silent: true, itemStyle: { color: chartPalette.day }, data: markAreaData };
    }

    const seriesArr: any[] = [dayNightSeries];

    if (hasClimate) {
        const climate_ts = climateData.map((row: any) => moment.utc(row.requested_date).valueOf());
        const mean = climateData.map((row: any) => row.mean);
        const min = climateData.map((row: any) => row.min);
        // useClimateTimeseries.ts converts mean/min/max independently (not
        // `max - min` as a lump sum), so subtracting the already-converted
        // fields here is safe even under an affine unit like temperature's °F.
        const maxDiff = climateData.map((row: any) => row.max - row.min);

        // endLabel sits at a series' last value. On the stacked range series that is the
        // range itself, not the band's top edge, so "Max" rides on its own invisible series of
        // the absolute max. The climatology is fetched a day past the window, and ECharts places
        // the end label of a series clipped at the axis edge off its line ("Max" landed beside
        // "Mean"), so each series ends exactly at the axis edge with an interpolated point.
        const statsEndLabel = (formatter: string) => ({
            show: true, formatter, color: chartPalette.muted, fontSize: 10.5, distance: -28,
        });

        const endMs = endLocal.valueOf();
        const fmt = (ts: number[], vals: any[]) => {
            const out: [string, any][] = [];
            for (let i = 0; i < ts.length; i++) {
                if (ts[i]! <= endMs) { out.push([moment.utc(ts[i]).tz(tz).format(), vals[i]]); continue; }
                const a = vals[i - 1], b = vals[i];
                if (i > 0 && a != null && b != null) {
                    const f = (endMs - ts[i - 1]!) / (ts[i]! - ts[i - 1]!);
                    out.push([endLocal.format(), a + (b - a) * f]);
                }
                break;
            }
            return out;
        };
        seriesArr.push({ name: '_stats_min_base', type: 'line', data: fmt(climate_ts, min), lineStyle: { opacity: 0 }, stack: 'minmax', smooth: true, symbol: 'none', endLabel: statsEndLabel('Min') });
        seriesArr.push({ name: '_stats_max_range', type: 'line', data: fmt(climate_ts, maxDiff), lineStyle: { opacity: 0 }, areaStyle: { color: mainStore.colors.stats, opacity: 0.15 }, stack: 'minmax', smooth: true, symbol: 'none' });
        seriesArr.push({ name: '_stats_max_label', type: 'line', data: fmt(climate_ts, climateData.map((row: any) => row.max)), lineStyle: { opacity: 0 }, smooth: true, symbol: 'none', silent: true, tooltip: { show: false }, endLabel: statsEndLabel('Max') });
        seriesArr.push({ name: '_stats_mean', type: 'line', data: fmt(climate_ts, mean), smooth: true, lineStyle: { color: mainStore.colors.stats, opacity: 0.7, width: 1, type: [4, 3] }, symbol: 'none', endLabel: statsEndLabel('Mean') });
        seriesArr.push({ name: 'Climatology', type: 'line', data: [], showSymbol: false, lineStyle: { color: mainStore.colors.stats, opacity: 0 }, itemStyle: { color: mainStore.colors.stats } });
    }

    if (hasModelData) {
        seriesArr.push({
            name: 'Model',
            type: 'line',
            data: __series_model,
            smooth: true,
            showSymbol: __series_model.length < 3,
            lineStyle: { width: 1.5, color: mainStore.colors.model.line },
            itemStyle: { color: mainStore.colors.model.line },
            z: 5
        });
    }

    if (hasInstruments) {
        const palette = mainStore.colors.instruments;
        const at = (i: InstrumentSeries) => i.time.map(t => moment.utc(t).tz(tz).format());
        const [primary, ...others] = comparing;
        comparing.forEach((inst, k) => {
            const color = palette[k % palette.length];
            seriesArr.push({
                name: inst.label,
                type: 'line',
                data: at(inst).map((t, j) => [t, inst.value[j]]),
                lineStyle: { width: 1, color, opacity: 0.85 },
                itemStyle: { color },
                showSymbol: false,
            });
        });
        // Same series name as its instrument, so one legend click hides both.
        others.forEach((inst, k) => {
            const color = palette[(k + 1) % palette.length];
            seriesArr.push({
                name: inst.label,
                type: 'line',
                xAxisIndex: 1,
                yAxisIndex: 1,
                data: at(inst).map((t, j) => {
                    const a = inst.value[j], b = primary!.value[j];
                    return [t, a != null && b != null ? a - b : null];
                }),
                lineStyle: { width: 1, color },
                itemStyle: { color },
                showSymbol: false,
            });
        });

        // Two stacked grids sharing the time axis: values above, differences below.
        const g = gridConfig.value;
        option.grid = [
            { left: g.left, right: g.right, top: g.top, bottom: '34%' },
            { left: g.left, right: g.right, height: '20%', bottom: g.bottom },
        ];
        option.xAxis = [
            { ...option.xAxis, axisLabel: { show: false } },
            { ...option.xAxis, gridIndex: 1 },
        ];
        option.yAxis = [
            option.yAxis,
            {
                type: 'value',
                gridIndex: 1,
                name: `Δ vs ${primary!.label}`,
                nameLocation: 'center',
                nameGap: 34,
                nameTextStyle: { fontSize: 9 },
                // ECharts' own labels: differences are small, and a fixed
                // decimal count prints the same label on neighbouring ticks.
                axisLabel: { fontSize: 9 },
            },
        ];
    } else if (hasSensorData) {
        const sensor_ts = sensorData.time.map((t: any) => moment.utc(t).valueOf());
        // Values are binned, so a profiler's casts (a few a day) sit alone between
        // empty hourly bins: a line draws nothing through a lone point.
        const vals = sensorData.value
        const present = vals.filter((v: number | null) => v != null).length
        const lone = vals.filter((v: number | null, i: number) => v != null && vals[i - 1] == null && vals[i + 1] == null).length
        seriesArr.push({
            name: 'Sensor',
            type: 'line',
            data: sensor_ts.map((t: number, i: number) => [moment.utc(t).tz(tz).format(), sensorData.value[i]]),
            // Sparse records (a few casts) need their points, or one value is invisible.
            showSymbol: present < 40 || lone * 2 > present,
            lineStyle: { width: 1.5, color: mainStore.colors.observation.line },
            itemStyle: { color: mainStore.colors.observation.line },
            z: 4
        });
    }

    // A forecast model's future is shaded and labelled, so it isn't read as a hindcast.
    const nowMs = Date.now();
    if (modelData && isForecast(nowMs + 1) && endLocal.valueOf() > nowMs) {
        seriesArr.push({
            name: '_forecast', type: 'line', data: [], silent: true, z: 1,
            markArea: {
                silent: true,
                itemStyle: { color: chartPalette.forecast },
                label: { show: true, position: 'insideTopLeft', color: chartPalette.text, fontSize: 10 },
                data: [[{ name: 'Forecast', xAxis: moment.tz(Math.max(nowMs, startLocal.valueOf()), tz).format() }, { xAxis: endLocal.format() }]],
            },
        });
    }

    option.series = seriesArr;
    // The observation period: the stretches it leaves out are greyed over,
    // as the sensor's points there fall outside it (the model never is).
    const period = mainStore.obsResolved;
    if (period.active && (hasInstruments || sensorData?.time?.length)) {
        const t0 = startLocal.valueOf(), t1 = endLocal.valueOf();
        const outside: [number, number][] = [];
        let cursor = t0;
        for (const [a, b] of matchingIntervals(period, t0, t1, lat, lng)) {
            if (a > cursor) outside.push([cursor, a]);
            cursor = b;
        }
        if (cursor < t1) outside.push([cursor, t1]);
        if (outside.length && outside.length <= MAX_PERIOD_BANDS) {
            seriesArr.push({
                name: '_obs_period', type: 'line', data: [], silent: true, z: 8,
                markArea: {
                    silent: true,
                    itemStyle: { color: OUTSIDE_PERIOD_FILL },
                    data: outside.map(([a, b]) => [{ xAxis: moment.utc(a).tz(tz).format() }, { xAxis: moment.utc(b).tz(tz).format() }]),
                },
            });
        }
    }

    option.legend.data = [...new Set(seriesArr.filter((s: any) => s.name && !s.name.startsWith('_')).map((s: any) => s.name as string))];

    chart.setOption(option, true);
    chart.resize();

    // Everything starts shown; the handler below keeps this in step with clicks.
    legendSelected.value = Object.fromEntries((option.legend.data as string[]).map((n: string) => [n, true]));
    if (_legendSelectionHandler) chart.off('legendselectchanged', _legendSelectionHandler);
    _legendSelectionHandler = (params: LegendSelectChanged) => { legendSelected.value = { ...params.selected }; };
    chart.on('legendselectchanged', _legendSelectionHandler);

    // Stats legend toggle — clicking 'Climatology' shows/hides internal series.
    // Use setOption rather than legendSelect/legendUnSelect: those dispatch actions
    // only work reliably for series registered in legend.data; the _stats_* series
    // are intentionally excluded, so legendSelect would be a no-op on re-show.
    if (_statsLegendHandler) chart.off('legendselectchanged', _statsLegendHandler);
    if (hasClimate) {
        _statsLegendHandler = (params: any) => {
            if (params.name !== 'Climatology') return;
            const visible = params.selected['Climatology'];
            // Emptying the data (not just fading it) lets the y-axis refit to what's left.
            chart!.setOption({
                series: seriesArr
                    .filter((s: any) => s.name?.startsWith('_stats_'))
                    .map((s: any) => ({ name: s.name, data: visible ? s.data : [] })),
            });
        };
        chart.on('legendselectchanged', _statsLegendHandler);
    } else {
        _statsLegendHandler = null;
    }
}

// A new observation period re-shades the chart from what's already plotted.
watch(() => JSON.stringify(mainStore.obsResolved), () => {
    const p = lastPlot.value;
    if (p) plot(p.model, p.climate, p.sensor, p.instruments);
});
// ECharts aligns time ticks to the browser's zone (e.g. Edmonton midnight =
// 23:00 Vancouver), so build them in APP_TIMEZONE: the coarsest-fitting round
// step no finer than the bin.
const TICK_STEPS: [number, 'hour' | 'day' | 'month' | 'year'][] = [
    [1, 'hour'], [3, 'hour'], [6, 'hour'], [12, 'hour'],
    [1, 'day'], [2, 'day'], [7, 'day'],
    [1, 'month'], [3, 'month'], [6, 'month'],
    [1, 'year'], [2, 'year'], [5, 'year'], [10, 'year'],
];
function timeTicks(start: moment.Moment, end: moment.Moment, mode: 'hourly' | 'daily' | 'monthly', maxTicks: number): number[] {
    const steps = TICK_STEPS.slice({ hourly: 0, daily: 4, monthly: 7 }[mode]);
    let out: number[] = [];
    for (const [n, unit] of steps) {
        const t = start.clone().tz(APP_TIMEZONE).startOf(unit);
        if (unit === 'hour') t.hour(t.hour() - (t.hour() % n));
        else if (unit === 'month') t.month(t.month() - (t.month() % n));
        else if (unit === 'year') t.year(t.year() - (t.year() % n));
        out = [];
        for (; !t.isAfter(end) && out.length <= maxTicks; t.add(n, unit)) {
            if (!t.isBefore(start)) out.push(t.valueOf());
        }
        if (out.length <= maxTicks) break;
    }
    return out;
}

// The MAP marker's x. Daily/monthly points sit at their bin start, so the
// marker snaps there too; otherwise an hourly instant (e.g. 23:30 of the last
// day) draws it most of a bin past the point the map is actually showing.
function mapLineX(dt: any): string | null {
    if (!dt) return null;
    const mode = props.binMode ?? 'hourly';
    const t = mode === 'hourly' ? moment.utc(dt).toDate() : floorToBin(moment.utc(dt).toDate(), mode);
    return moment.utc(t).tz(APP_TIMEZONE).format();
}

// Update only the vertical "Map" marker when selected dt changes (no full re-plot)
watch(() => mainStore.selected_variable.dt, (newDt) => {
    if (!chart) return;
    // The marker rides on the 'Day/Night' series, so there has to be one to
    // merge into. A shared link sets `dt` before the first plot has run, and
    // merging a typeless series into an empty chart only makes ECharts log
    // "Unknown series undefined" — the plot itself draws the marker anyway.
    const plotted = (chart.getOption()?.series as any[]) || [];
    if (!plotted.some((s: any) => s?.name === 'Day/Night')) return;
    const tz = APP_TIMEZONE;
    const sel = mapLineX(newDt);
    try {
        chart.setOption({
            series: [{
                name: 'Day/Night',
                markLine: {
                    symbol: ['none', 'none'],
                    data: [
                        {
                            xAxis: moment.tz(moment(), tz).format(),
                            ...NOW_MARK
                        },
                        {
                            xAxis: sel,
                            ...MAP_MARK
                        }
                    ]
                }
            }]
        });
    } catch { /* ignore if chart has no series yet */ }
});

// Resize chart when container changes size
function resize() {
    chart?.resize();
}

// ── CSV EXPORT ──────────────────────────────────────────────────────────────
// One file for the whole chart, and its contents follow the legend: hide
// Climatology and the climatology columns leave the file too. That keeps the
// download honest about what was being looked at, rather than always dumping
// everything that happened to be fetched.
//
// Day/Night is the one series never exported regardless of its legend state —
// it carries no data of its own, only the dusk/dawn shading and the NOW and MAP
// marker lines, which are chart furniture rather than measurements.
//
// The three sources keep their own x-grids (model/sensor at their reporting
// cadence, climatology once per calendar day at noon UTC), so the table is a
// union of timestamps with blanks rather than anything interpolated onto a
// shared clock — inventing values to square the grid would be worse than a
// sparse file.
const csv = useCsvExport();

/** Legend entries never offered for download, whatever their toggle state. */
const CSV_EXCLUDED_SERIES = ['Day/Night'];

if (csv) csv.register((): CsvDataset[] => {
    const p = lastPlot.value;
    if (!p) return [];

    const varId = mainStore.selected_variable.var;
    const u = displayUnit(varId) || null;
    const sensorName = mainStore.sensors.find(s => s.id === mainStore.selectedSensor?.id)?.name;

    // Absent from the map means "never toggled", which ECharts treats as shown.
    const shown = (name: string) => !CSV_EXCLUDED_SERIES.includes(name) && legendSelected.value[name] !== false;

    // Same all-null guard as the chart's own `hasModelData` — an export whose
    // model column is blank on every row is worse than no column at all.
    const withModel = !!p.model?.time?.length && p.model.value?.some((v: any) => v != null) && shown('Model');
    const instruments = p.instruments?.filter(i => shown(i.label)) ?? [];
    const withSensor = !p.instruments && !!p.sensor?.time?.length && shown('Sensor');
    const withClimate = Array.isArray(p.climate) && p.climate.length > 0 && shown('Climatology');
    if (!withModel && !withSensor && !instruments.length && !withClimate) return [];

    const byTime = new Map<string, Record<string, unknown>>();
    const row = (iso: string) => {
        let r = byTime.get(iso);
        if (!r) { r = { time: iso }; byTime.set(iso, r); }
        return r;
    };
    // Observations outside the observation period stay out of the file, as
    // they are greyed out on the chart; the model is never filtered.
    const period = mainStore.obsResolved;
    const pt = mainStore.lastClickedMapPoint;
    const put = (times: (string | number)[], values: (number | null)[] | undefined, key: string, observed = false) => {
        times.forEach((t, i) => {
            const iso = csvTimestamp(t);
            if (!iso) return;
            if (observed && period.active && !matchesTime(period, moment.utc(t).valueOf(), pt?.lat, pt?.lng)) return;
            row(iso)[key] = values?.[i] ?? null;
        });
    };

    const columns = [{ header: 'time', accessorKey: 'time' }];
    if (withModel) {
        put(p.model!.time!, p.model!.value, 'model');
        columns.push({ header: csvModelColumn(sourceLabel()), unit: u, accessorKey: 'model' });
    }
    if (withSensor) {
        put(p.sensor!.time!, p.sensor!.value, 'sensor', true);
        columns.push({ header: 'sensor', unit: u, accessorKey: 'sensor' });
    }
    // One column per compared instrument, named by its ONC location and device
    // category; the plotted differences are derivable, so they aren't exported.
    instruments.forEach((inst, k) => {
        const key = `instrument${k}`;
        put(inst.time, inst.value, key, true);
        columns.push({ header: `sensor_${inst.id.replace('/', '_')}`, unit: u, accessorKey: key });
    });
    if (withClimate) {
        for (const c of p.climate!) {
            const iso = csvTimestamp(c.requested_date);
            if (!iso) continue;
            const r = row(iso);
            r.climMean = c.mean;
            r.climMin = c.min;
            r.climMax = c.max;
        }
        columns.push(
            { header: 'climatology_mean', unit: u, accessorKey: 'climMean' },
            { header: 'climatology_min', unit: u, accessorKey: 'climMin' },
            { header: 'climatology_max', unit: u, accessorKey: 'climMax' },
        );
    }

    // Clipped to the axis window: the climatology fetch covers whole calendar
    // days, so its first point can sit before the window start, where the chart
    // never draws it. "What's visible" has to mean the x-range too, not just
    // which series are switched on.
    const from = windowStartLocal.value.valueOf();
    const to = windowEndLocal.value.valueOf();

    const ctx = csv.context.value;
    return [{
        label: 'Timeseries',
        slug: 'timeseries',
        columns,
        rows: Array.from(byTime.values())
            .filter(r => {
                const t = moment.parseZone(String(r.time)).valueOf();
                return t >= from && t <= to;
            })
            .sort((a, b) => String(a.time).localeCompare(String(b.time))),
        omitDatasetLine: true,
        meta: csvMeta(ctx && { ...ctx, citation: withModel || withClimate ? modelCitations(mainStore.selected_variable.source) : undefined }, [
            ...csvBinMeta(props.binMode ?? 'hourly'),
            ...((withSensor || instruments.length) && sensorName ? [['sensor', sensorName] as [string, unknown]] : []),
            ...((withSensor || instruments.length) && period.active
                ? [['observation_period', `${describeObsFilter(mainStore.obsFilter)}; sensor values outside it are left out`] as [string, unknown]]
                : []),
            ...(withClimate ? [
                ['note', 'climatology is one row per calendar day at noon UTC, so its rows sit on their own timestamps rather than the model/sensor ones'] as [string, unknown],
            ] : []),
        ]),
    }];
});

defineExpose({ plot, fetchAndPlot, resize, loading });
</script>

<style scoped>
.global-chart-wrapper {
    position: relative;
}

.global-chart-overlay {
    position: absolute;
    inset: 0;
    display: flex;
    justify-content: center;
    align-items: center;
    z-index: 9999;
}

.chart-info {
    position: absolute;
    bottom: 8px;
    left: 8px;
    z-index: 10;
    color: var(--ui-text);
    border-radius: 4px;
    padding: 4px;
    animation: glow 2s ease-in-out infinite;
}

@keyframes glow {
    0%, 100% {
        text-shadow: 0 0 5px #ffff00, 0 0 15px rgba(255, 255, 0, 0.5);
        filter: brightness(1.2);
    }
    50% {
        text-shadow: 0 0 15px #ffff00, 0 0 25px rgba(255, 255, 0, 0.7);
        filter: brightness(1.4);
    }
}
</style>
