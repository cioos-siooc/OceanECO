import moment from 'moment';
import { defineStore } from 'pinia'
import { markRaw } from 'vue';
import { chart as chartPalette } from '@/config/palette';
import { trackEvent } from '~~/composables/useAnalytics';
import { DEFAULT_SENSOR_MERGE, mergeSensors, resolveMergedId, type MergeableSensor } from '@/utils/sensorMerge';
import { ARGO_GAP_S, NO_OBS_FILTER, TRACK_GAP_S, clipTrack, matchingIntervals, monthMatches, pathKm, resolveObsFilter, type ObsFilter, type ResolvedObsFilter } from '@/utils/obsFilter';
import { utc2pst } from '~~/composables/useUTC2PST';
import { areaPreset, presetBbox, presetCircle } from '@/config/areaPresets';

// Depths are plain numbers (the WebP filename stem too, e.g. 18.0 -> "18.0.webp")
// — -1 is the synthetic bottom-layer sentinel ("bottom.webp").
export type ExploreView = 'series' | 'model-depth' | 'sensor-depth' | 'glider'

/** A sensor as `GET /sensors` returns it, or a display-time merge of several (`members`). */
export type Sensor = MergeableSensor

/** Footer panes beside the map. */
export type BottomTab = 'explore' | 'analysis' | 'comparison' | 'crossSection' | 'area'

/**
 * The Area tab's 4D box: a circle drawn on the map and a depth range. The
 * fourth dimension is the observation period (`obsFilter`), shared with the
 * map's layers. A named area (`preset`, config/areaPresets.ts) keeps the
 * circle enclosing its outline, which narrows it.
 */
export interface ObsArea {
    lat: number
    lng: number
    radiusKm: number
    depthMin: number
    depthMax: number
    preset?: string
}

/** Areas the Area tab compares at once, stacked one chart each. */
export const MAX_OBS_AREAS = 3
/** A new area's depth range (m) when no other area sets it. */
export const AREA_DEFAULT_DEPTH: [number, number] = [0, 20]

function clampObsArea(a: ObsArea): ObsArea {
    const depthMin = Math.max(0, Math.min(a.depthMin, a.depthMax));
    return { ...a, radiusKm: Math.min(200, Math.max(0.1, a.radiusKm)), depthMin, depthMax: Math.max(depthMin, a.depthMax) };
}

/** Where the Area tab's observations sit, for the 3D view under its circle. */
export interface ObsAreaMarker {
    lon: number
    lat: number
    depth: number
    color: string
}

/** One ship cast (DFO IOS CTD or rosette bottle, ONC Community Fishers CTD), as `GET /casts` lists it. */
export interface ShipCast {
    id: string
    kind: 'ctd' | 'bottle'
    /** `IOS_CTD_Profiles`, `IOS_BOT_Profiles` or `ONC_Casts` (utils/castSource.ts). */
    dataset: string
    time: string
    lat: number
    lon: number
    mission: string
    area: string
    maxDepth: number
    /** Shallowest sample. */
    minDepth: number
    variables: string[]
}

/** One `GET /variables/registry` entry: any variable the app knows, from the
 *  registry's model or observation-only section (shared/variable_config.yml). */
export interface RegistryVariable {
    name: string
    short: string
    unit: string
    precision: number | null
    colormap: string | null
    colormapMin: number | null
    colormapMax: number | null
    /** In the model registry: some model has it, and it has a display unit preference. */
    modelled: boolean
}

/** One glider deployment (C-PROOF or IOOS Glider DAC, `GET /gliders`) or Argo float (`GET /argo`,
 *  id "argo-<WMO>", its cycles as profiles): both are moving profilers, so the
 *  map, Explore's section and the Area tab treat them alike. */
export interface GliderDeployment {
    id: string
    kind: 'glider' | 'argo'
    /** Glider name, or the float's WMO number. */
    glider: string
    platformType: string
    summary: string
    station: string
    start: string
    end: string
    bbox: [number, number, number, number]
    profiles: number
    distanceKm: number
    variables: string[]
    fileUrl: string
    /** C-PROOF, UW APL, OOI Endurance or Argo. */
    provider: string
    /** The provider's page for this deployment or float. */
    pageUrl: string
    /** C-PROOF: grid (real-time) or delayed/adjusted variants; DAC: realtime or delayed. */
    variant: string
    active: boolean
    /** [lon, lat, unix seconds], simplified to the track's shape. */
    track: [number, number, number][]
}

/** A profile pinned from the glider/Argo section into the profile drawer. Its
 *  colour stays with it (section tick, map dot, line) until it is unpinned. */
/** One time bin of a profiler's section: model and sensor down the same rows. */
export interface ProfilerColumn {
    sensorId: string
    var: string
    source: string
    dt: number
    binMode: 'hourly' | 'daily' | 'monthly'
    depths: number[]
    model: (number | null)[]
    sensor: (number | null)[]
}

export interface GliderPin {
    profile: number
    color: string
    /** Where and when it was taken, once its data has loaded. */
    fix?: { lon: number, lat: number, time: string }
}

/** The section column under the cursor, drawn as a dashed preview in the drawer. */
export interface GliderHoverProfile {
    label: string
    /** The column's (middle profile's) position, ringed on the map. */
    lon: number
    lat: number
    depths: number[]
    /** Display units, as the section shows them. */
    values: (number | null)[]
    /** The middle profile's time, the column's (first, last) profile and its rows' height (m). */
    time: string
    profiles: [number, number]
    rowStep: number
}

/** Pin colours, one per pinned profile; also the most that can be compared at once. */
/** A glider deployment still on real-time data (C-PROOF's plain `grid` file, the DAC's non-delayed dataset). */
export const isRealtime = (g: GliderDeployment) => g.variant === 'grid' || g.variant === 'realtime'

export const GLIDER_PIN_COLORS = chartPalette.instruments;

/** A ship cast drawn beside the selected one in the profile drawer, in its own colour. */
export interface CastPin { id: string, color: string }

/** A cross-section column whose model profile the drawer draws beside the clicked point's. */
export interface CrossSectionPin { binIdx: number, lat: number, lng: number, km: number, color: string }

/** A glider deployment's track cut to the observation period. */
export interface GliderClip {
    segments: [number, number][][]
    /** Along-track distance inside the period, scaled to the full-resolution `distanceKm`. */
    km: number
    /** When its last stretch ends, unix ms. */
    end: number
}

/** The sensor list's search, shared by the
 *  store's filteredSensors (which the map's markers follow) and sensorInfo.vue's
 *  "N stations match" hint for a query typed in the Gliders tab. */
export function sensorMatches(
    sensor: { name: string, organization?: string | null, variables?: Record<string, unknown> | null },
    query: string,
): boolean {
    const q = query.trim().toLowerCase();
    return !q || sensor.name.toLowerCase().includes(q) || (sensor.organization ?? '').toLowerCase().includes(q);
}

/** One `/variables` entry: a variable of one model source, carrying that
 *  source's metadata (label, step, forecast, capabilities) too. */
export interface VariableMeta {
    var: string
    name: string
    short?: string
    source: string
    sourceLabel?: string
    /** Epoch ms of every instant the source has, ascending. */
    dts: number[]
    colormap: string | null
    colormapMin: number
    colormapMax: number
    /** Model levels in metres; -1 is the bottom layer. */
    depths: number[]
    precision: number
    bounds: [number, number, number, number]
    alt_units?: Array<{ unit: string, scale: number, offset?: number }>
    /** Hours between model outputs (1 SalishSeaCast, 4 LiveOcean). */
    stepHours?: number
    /** A forecast model: instants after now are forecast. */
    forecast?: boolean
    /** Newest run behind the instants (forecast models). */
    runDate?: string | null
    /** Features its record supports; absent means yes. */
    capabilities?: { climatology?: boolean, trend?: boolean }
}

export function formatDepthLabel(depth: number): string {
    return depth === -1 ? 'bottom' : depth.toFixed(1);
}

// Pulled out (rather than inlined in `state:`) so its return type can be
// named via `ReturnType<>` below — Pinia's `this` typing inside `actions`
// collapses to just the actions' own shape once the inline state literal
// gets complex enough (this store is right at that edge), silently losing
// access to every state property. Naming the type keeps `this.<state>` working.
function createInitialState() {
    return {
        // Series colours for the Explore chart; values come from the v2 chart
        // palette so model/sensor match the snapshot and the sensor list.
        colors: {
            model: {
                line: chartPalette.model,
                shadow: 'transparent',
                shadowBlur: 0
            },
            observation: {
                line: chartPalette.sensor,
                shadow: 'transparent',
                shadowBlur: 0
            },
            stats: chartPalette.clim,
            instruments: [...chartPalette.instruments],
        },

        dfnDays: 14, // days from now for climate timeseries
        variables: [] as VariableMeta[],
        // Every variable the app knows, modelled or not, in registry order: the
        // one list the variable picker (PointSnapshot) and observation views use.
        variableRegistry: {} as Record<string, RegistryVariable>,
        selected_variable: { var: '', source: '', dt: null as moment.Moment | null, depth: null as string | null, depth_nc: null as number | null, precision: null as number | null, colormap: null as string | null, colormapMin: null as number | null, colormapMax: null as number | null, colormapStops: [null, null, null] as (number | null)[] },

        // var -> chosen display unit. Absent means "show the canonical unit"
        // (variable_config.yml's `unit`) — only variables with `alt_units`
        // ever get an entry. Display-only: canonical values in ClickHouse,
        // colormapMin/Max, and rendered tiles are never touched by this.
        unitPreference: {} as Record<string, string>,
        showBathymetryContours: false,

        // Map-layer visibility toggles (Overlay rail). These hide the layer on the
        // map only — the left panel's selectors and every chart keep working, so
        // the model raster can be hidden while the Explore chart still plots it.
        showModelLayer: true,
        showSensorLayer: true,
        // The style's built-in "water names" and "Place labels" text layers
        // are visible by default (part of the base Mapbox style), so this
        // defaults to true — matching what's on screen until toggled off.
        showMapLabels: false,
        // Satellite imagery in place of the flat land/water fills.
        showSatellite: false,
        colormaps: {} as Record<string, any>,
        autoRangeDisabled: false,

        /**
         * The midDate is used to determine the middle point of the time range the footer chart displays. It is set to now initially.
         */
        midDate: null as moment.Moment | null,

        // Sensors as stored (`GET /sensors`), and the list every view reads:
        // `rawSensors` with redeployments joined under `sensorMerge`
        // (utils/sensorMerge.ts). Rebuilt by `setSensors`/`setSensorMerge`.
        rawSensors: [] as Sensor[],
        sensors: [] as Sensor[],
        // Display-time merge tolerance: deployments of one operator and dataset
        // within `distanceM` and ±`depthM` of a group's reference are shown as
        // one sensor. distanceM 0 shows every deployment on its own.
        sensorMerge: { ...DEFAULT_SENSOR_MERGE },
        selectedSensor: {} as { id: string, depth: number } | null,
        // Sensor under the pointer in the sensor list; the map highlights its marker.
        hoveredSensorId: null as string | null,

        // C-PROOF glider deployments and Argo floats (`GET /gliders`, `/argo`).
        // Kept apart from `sensors`: they move, so each has a track rather than
        // one position. The Gliders and Argo tabs and map toggles split them by `kind`.
        gliders: [] as GliderDeployment[],
        selectedGliderId: null as string | null,
        hoveredGliderId: null as string | null,
        // Profiles of the selected glider/float pinned into the profile drawer
        // (click the section; Shift-click to compare), and the column under the cursor.
        gliderPins: [] as GliderPin[],
        // The profiler section column last clicked (Explore's Sensor depth or
        // Comparison's Sections), drawn by the profile drawer while its instant
        // is still the selected one. `dt` is ms, as set on selected_variable.
        profilerColumn: null as ProfilerColumn | null,
        gliderHover: null as GliderHoverProfile | null,
        // Depth of the section cell under the cursor; null over the strip above the cells.
        gliderHoverDepth: null as number | null,
        // Profile-number window [first, last] the glider section is zoomed to;
        // null = the whole deployment. The map highlights that stretch of the
        // track and the curtain shows only it.
        gliderRange: null as [number, number] | null,
        showGliderLayer: false,
        showArgoLayer: false,
        // Bumped by GliderSection's 3D button: index.vue (which holds the map)
        // tilts onto the selected track, or flattens the map if already tilted.
        gliderTiltToken: 0,
        // 3D seafloor under the curtain (useGliderCurtain.ts).
        showSeafloor: true,
        // Ship casts (`GET /casts`: DFO IOS, ONC Community Fishers): those matching the observation
        // period, latest first; the archive (124k casts since 1930) is capped
        // at the API's MAX_CASTS, and `castsTotal` says how many matched.
        casts: [] as ShipCast[],
        castsTruncated: false,
        castsTotal: 0,
        castYears: [] as Array<{ year: number, ctd: number, bottle: number }>,
        selectedCastId: null as string | null,
        // Casts compared in the profile drawer (Shift-click adds); the selected one is the last.
        castPins: [] as CastPin[],

        // Observation-period filter (utils/obsFilter.ts): one date selection
        // for every observation layer — sensors, gliders and casts. Model
        // layers follow the map date instead.
        obsFilter: { ...NO_OBS_FILTER } as ObsFilter,
        // Sensor id -> YYYYMM months with data (`GET /sensors/coverage`), so a
        // sensor shows only when it has data in the period.
        sensorCoverage: {} as Record<string, number[]>,
        showCastLayer: false,
        // Reference layers (static GeoJSON from scripts/fetch_map_layers.py).
        showProtectedAreas: false,
        showShellfish: false,
        showFinfish: false,

        // Admin dashboard settings (`GET /settings`, composables/useAppSettings.ts):
        // a notice banner and feature switches. Defaults keep everything on.
        appBanner: null as { message: string, level: 'info' | 'warning', until: string | null } | null,
        features: { gliders: true, argo: true, casts: true, area: true, maintenance: false },

        // Sensor panel search — shared with the map so markers stay in sync with the sensor list.
        sensorSearchQuery: '' as string,

        lastClickedMapPoint: null as { lat: number, lng: number } | null,

        /**
         * Whether the currently selected point has any model coverage, as last
         * reported by the API (ExplorePanel owns the write; see
         * `setModelDomainStatus`). Lives here rather than in the panel because
         * selectedInfo.vue — the map-corner box, a sibling of the panel, not a
         * child — has to say "no model data here" too: it describes the raster
         * layer, and the raster layer is just as empty at a deep-ocean point
         * as the chart is.
         *
         * `null` means "not established yet" (nothing fetched, or a failure
         * for some unrelated reason), which reads as in-domain everywhere —
         * absence of evidence must not paint the normal case as broken.
         */
        modelDomain: null as { inDomain: boolean, distanceKm: number | null } | null,

        // Raster layer is still fetching its image past index.vue's show delay
        // (drives selectedInfo.vue's spinner). Transient UI state, not shared.
        mapLayerLoading: false as boolean,
        // TimeControls playback is running; index.vue lengthens the spinner
        // delay so animation frames don't flash it.
        timePlaying: false as boolean,

        mapCenter: null as { lat: number, lng: number } | null,
        // [w, s, e, n] to fit the map to (a point when w = e); a new array each time, so a repeat refits.
        mapFocus: null as [number, number, number, number] | null,

        snackMessages: [] as Array<{ color: string, text: string }>,
        // One-off notice about the map layer, shown above selectedInfo.vue.
        mapLayerNotice: null as string | null,

        controlPanel_width: 300,
        isControlPanelOpen: true,

        showColorbarSettings: false,

        queryMode: 'point' as 'point' | 'area',

        showCursorCoords: false,
        showCursorValue: false,

        isVerticalProfileOpen: true,

        activeBottomTab: 'explore' as BottomTab,

        // The polyline drawn on the map for the Cross-Section tab, in vertex
        // order. Null until the user finishes drawing a line.
        crossSectionLine: null as { lat: number, lng: number }[] | null,
        // Columns added with the + above the section; cleared by a plain click or a new line.
        crossSectionPins: [] as CrossSectionPin[],

        // Bumped by CrossSectionPanel's "New line" button to ask index.vue (the
        // only place holding the MapboxDraw instance) to clear the map and
        // re-arm line-drawing mode — a plain counter rather than a boolean so a
        // click while already mid-redraw still fires the watcher.
        crossSectionRedrawToken: 0,

        // Area tab: up to MAX_OBS_AREAS circles (A, B, C) sharing one depth
        // range (the variable is the app's, `selected_variable.var`), and a counter its "Add"/"Redraw" buttons bump to
        // re-arm drawing into `obsAreaDrawIndex` (an area to replace, or the
        // end to add one; index.vue owns the map, as for the cross-section line).
        obsAreas: [] as ObsArea[],
        obsAreaDrawToken: 0,
        obsAreaDrawIndex: 0,
        // False when a named area was picked instead: the token then disarms drawing.
        obsAreaDrawOn: false,
        // The area the 3D box, tilt and seafloor follow.
        obsAreaFocus: 0,
        // The loaded observations' positions (AreaPanel), drawn inside the
        // circle's 3D cylinder; not shared in links.
        obsAreaMarkers: [] as ObsAreaMarker[],
        // The platform under the cursor in an Area chart, ringed on the map
        // (a glider's or float's fixes in the box); not shared in links.
        obsAreaHover: null as { coords: [number, number][], color: string } | null,
        // Bumped by AreaPanel's 3D button, as gliderTiltToken.
        obsAreaTiltToken: 0,

        // Which record the Analysis tab runs against. Was a whole separate tab
        // ("Sensor Analysis") until the two were merged behind one surface.
        analysisSource: 'model' as 'model' | 'sensor',

        // Which of Explore's sub-views is showing: the single-depth timeseries,
        // or a full-water-column section for the model or a profiler sensor.
        // Lives in the store (not a local ExplorePanel ref) because the footer's
        // nav rail in index.vue is what drives it now, one level up from the panel.
        exploreView: 'series' as ExploreView,

        // Explore's time-depth window anchor (`useTimeDepthWindow`'s `windowEnd`),
        // mirrored out of the panel purely so a share link can carry "which
        // window was I looking at" — the panel remains the owner and the only
        // writer. Epoch ms; null until the panel has published one.
        exploreWindowEnd: null as number | null,

        // Which sub-tab/season Analysis and Comparison are on. Promoted out of
        // their components' local refs for the same reason
        // `exploreView` was promoted out of ExplorePanel: something outside the
        // component (here, the share link) has to read and restore them.
        analysisTab: 'builder' as string,
        analysisSeason: 'full_year' as string,
        comparisonTab: 'overview' as string,
        comparisonSeason: 'all' as string,

        // Per-view control state that only the owning component cares about —
        // an Extreme Events threshold, a Correlation pair, a chart's zoom
        // extent. Promoting each of these into a named store field the way
        // `analysisTab` was would add dozens of fields nothing else reads, so
        // they live in one namespaced bag instead, written through
        // `composables/useViewState.ts`'s writable refs. Share capture takes
        // the bag wholesale, which is what lets a shared analysis tab arrive
        // with the sender's parameters rather than the defaults.
        viewState: {} as Record<string, Record<string, unknown>>,

        // The map camera, republished on every `moveend` by index.vue (which
        // owns the Mapbox instance). Share capture runs from the header, far
        // outside the map's component, so the camera has to be readable from
        // the store rather than off `map` itself.
        mapView: null as { center: [number, number], zoom: number, bearing: number, pitch: number } | null,

        // ── SHARED-LINK RESTORE ──────────────────────────────────────────────
        // A decoded `#s=` payload is applied in two passes: everything that
        // stands on its own is written straight onto this store by
        // `applyShareState`, while these one-shot slots hold the parts whose
        // consumer only exists later (the map is not built yet at decode time;
        // Explore's window is reset by its own composable on first data). Each
        // consumer takes its value and nulls the slot.
        pendingShare: null as any,
        pendingMapView: null as { center: [number, number], zoom: number, bearing: number, pitch: number } | null,
        pendingWindowEnd: null as number | null,
        // Set synchronously the moment a share hash is seen, before the async
        // decode finishes, so index.vue's bootstrap click waits for the shared
        // coordinate instead of racing it with the hardcoded default point.
        shareRestorePending: false,

        // ExplorePanel's own bin-mode toggle (1H/1D/1M), mirrored here so the
        // vertical profile drawer — a sibling of ExplorePanel under index.vue,
        // not a child of it — can request a profile aggregated the same way
        // the depth section currently on screen is.
        exploreBinMode: 'hourly' as 'hourly' | 'daily' | 'monthly',
    };
}

type MainStoreState = ReturnType<typeof createInitialState>;

export const useMainStore = defineStore('main', {
    state: (): MainStoreState => createInitialState(),

    getters: {
        /** The casts in the profile drawer, the selected one last (a share link restores only that one). */
        shownCasts(state): CastPin[] {
            const id = state.selectedCastId;
            if (!id) return [];
            return state.castPins.some(p => p.id === id) ? state.castPins : [{ id, color: GLIDER_PIN_COLORS[0]! }];
        },
        /**
         * The glider, float or cast that Explore and Comparison show in place of
         * the clicked point, which is then neither marked nor read. The other
         * tabs (Cross-section, Analysis) still work from the point.
         */
        obsOnShow(state): 'glider' | 'cast' | null {
            if (state.activeBottomTab !== 'explore' && state.activeBottomTab !== 'comparison') return null;
            return state.selectedGliderId ? 'glider' : state.selectedCastId ? 'cast' : null;
        },
        /** The area the 3D box, tilt and seafloor follow. */
        focusedObsArea(state): ObsArea | null {
            return state.obsAreas[state.obsAreaFocus] ?? null;
        },
        /** What the Comparison pane is comparing, which decides its tabs. */
        observationKind(): 'glider' | 'profiler' | 'mooring' | null {
            if (this.selectedGliderId) return 'glider';
            if (!this.selectedSensor?.id) return null;
            return this.selectedProfilerSensorId ? 'profiler' : 'mooring';
        },
        // A *profiler* sensor (registry depth === -1) is the only kind that casts
        // through the whole water column, so it's the only kind with a "Sensor
        // depth" section to show. Centralised here rather than re-derived per
        // component (ExplorePanel's section fetch, index.vue's nav rail) so both
        // agree on the exact same definition of "profiler selected".
        selectedProfilerSensorId(state): string | null {
            const sel = state.selectedSensor;
            if (!sel?.id) return null;
            return state.sensors.find((s) => s.id === sel.id)?.depth === -1 ? sel.id : null;
        },

        /** The selected variable's model entry for the selected source; null when
         *  that model doesn't have it (an observation-only variable, or one only
         *  another model carries): the map then shows no field, and the model panes say so. */
        fieldMeta(state): VariableMeta | null {
            const sv = state.selected_variable;
            return state.variables.find(v => v.source === sv.source && v.var === sv.var) ?? null;
        },

        /** A variable is selected that the selected model lacks (false while nothing
         *  is selected yet, so the panes don't flash their note at startup). */
        unmodelled(): boolean {
            return !!this.selected_variable.var && this.selected_variable.var !== 'bathymetry' && !this.fieldMeta;
        },

        /** The source's time steps and depth levels, which every one of its fields
         *  shares: the selected field's, else the source's first field's, so the
         *  clock and depth picker still work while the field is unmodelled. */
        sourceAxes(state): VariableMeta | null {
            const sv = state.selected_variable;
            return state.variables.find(v => v.source === sv.source && v.var === sv.var)
                ?? state.variables.find(v => v.source === sv.source) ?? null;
        },

        /** The observation-period filter with the map date applied. */
        obsResolved(state): ResolvedObsFilter {
            // Reads the map date only when the period follows it, so stepping
            // the map leaves every filtered list alone otherwise.
            const f = state.obsFilter;
            return resolveObsFilter(f, f.around ? state.selected_variable.dt?.valueOf() ?? null : null);
        },

        filteredSensors(state): Sensor[] {
            const period: ResolvedObsFilter = this.obsResolved;
            const t = (iso: string | null) => (iso ? Date.parse(iso.endsWith('Z') || iso.includes('+') ? iso : `${iso}Z`) : NaN);
            const inPeriod = (s: Sensor) => {
                if (!period.active) return true;
                // A cheap, exact cut on the data's own span first.
                if (period.from != null && !(t(s.latest_data_at) >= period.from)) return false;
                if (period.to != null && !(t(s.first_data_at) < period.to)) return false;
                return (s.members ?? [s]).some(m => state.sensorCoverage[m.id]?.some(ym => monthMatches(period, ym)));
            };
            return state.sensors.filter(s => inPeriod(s)
                && sensorMatches(s, state.sensorSearchQuery));
        },

        /**
         * Each glider track cut to the observation period, by id; null while
         * the filter is off (every track shows whole). A deployment with no
         * matching stretch is absent.
         */
        gliderClips(state): Record<string, GliderClip> | null {
            const period: ResolvedObsFilter = this.obsResolved;
            if (!period.active) return null;
            const out: Record<string, GliderClip> = {};
            for (const g of state.gliders) {
                if (g.track.length < 2) continue;
                const t0 = g.track[0]![2] * 1000, t1 = g.track[g.track.length - 1]![2] * 1000;
                const mid = g.track[g.track.length >> 1]!;
                const intervals = matchingIntervals(period, t0, t1, mid[1], mid[0]);
                const segments = clipTrack(g.track, intervals, g.kind === 'argo' ? ARGO_GAP_S : TRACK_GAP_S);
                if (!segments.length) continue;
                const whole = pathKm(g.track);
                const km = whole > 0 ? g.distanceKm * segments.reduce((a, s) => a + pathKm(s), 0) / whole : 0;
                out[g.id] = { segments, km, end: Math.min(t1, intervals[intervals.length - 1]![1]) };
            }
            return out;
        },

        filteredGliders(state): GliderDeployment[] {
            const clips: Record<string, GliderClip> | null = this.gliderClips;
            return clips ? state.gliders.filter(g => clips[g.id]) : state.gliders;
        },

        /** The gliders and floats the map shows: filteredGliders whose kind's layer is on. */
        mapGliders(state): GliderDeployment[] {
            const gliders: GliderDeployment[] = this.filteredGliders;
            return gliders.filter(g => (g.kind === 'argo' ? state.showArgoLayer : state.showGliderLayer));
        },


        /** What the map shows, as the Area tab's query names it: stored
         *  sensor ids (a merge's members), glider deployments, and casts. */
        visibleObsSources(state): { sensorIds: string[], gliderIds: string[], casts: boolean } {
            const sensors: Sensor[] = this.filteredSensors;
            const gliders: GliderDeployment[] = this.mapGliders;
            return {
                sensorIds: state.showSensorLayer ? sensors.flatMap(s => (s.members ? s.members.map(m => m.id) : [s.id])) : [],
                gliderIds: gliders.map(g => g.id),
                casts: state.showCastLayer && state.castYears.length > 0,
            };
        },
    },

    actions: {
        setVariables(vars: VariableMeta[]) {
            this.variables = vars;
        },

        setVariableRegistry(registry: Record<string, RegistryVariable>) {
            this.variableRegistry = registry;
        },

        /** Switch the active field, carrying its colormap and precision over
         *  from `/variables` (Field dropdown and point snapshot share this). */
        selectVariable(varId: string) {
            // An unmodelled variable takes the registry's defaults, for the observation heatmaps.
            const meta = this.variables.find(v => v.source === this.selected_variable.source && v.var === varId) ?? this.variableRegistry[varId];
            this.updateSelectedVariable({
                var: varId,
                colormap: meta?.colormap ?? null,
                colormapMin: meta?.colormapMin ?? null,
                colormapMax: meta?.colormapMax ?? null,
                precision: meta?.precision ?? null,
            });
        },

        updateSelectedVariable(partial: Partial<MainStoreState['selected_variable']>) {
            // Use individual property assignment to ensure Pinia tracks mutations properly
            for (const [key, value] of Object.entries(partial)) {
                (this.selected_variable as any)[key] = value;
            }
        },

        setShowModelLayer(value: boolean) {
            this.showModelLayer = value;
        },

        setShowSensorLayer(value: boolean) {
            this.showSensorLayer = value;
        },

        setShowBathymetryContours(value: boolean) {
            this.showBathymetryContours = value;
        },

        setShowMapLabels(value: boolean) {
            this.showMapLabels = value;
        },

        setShowSatellite(value: boolean) {
            this.showSatellite = value;
        },

        setUnitPreference(varId: string, unit: string) {
            this.unitPreference[varId] = unit;
        },

        setShowCursorCoords(value: boolean) {
            this.showCursorCoords = value;
        },

        setShowCursorValue(value: boolean) {
            this.showCursorValue = value;
        },

        setColormaps(colormaps: Record<string, any>) {
            this.colormaps = colormaps;
        },

        /** Set the colour range (canonical units), widened outward to the variable's precision step. */
        setColorRange(min: number, max: number) {
            const p = this.selected_variable.precision || 0;
            const snap = (v: number, f: (x: number) => number) => (p > 0 ? +(f(v / p) * p).toPrecision(12) : v);
            this.updateSelectedVariable({ colormapMin: snap(min, Math.floor), colormapMax: snap(max, Math.ceil) });
        },

        setAutoRangeDisabled(value: boolean) {
            this.autoRangeDisabled = value;
        },

        setMidDate(date: moment.Moment) {
            this.midDate = date;
        },

        setSensors(sensors: Sensor[]) {
            this.rawSensors = sensors;
            this.rebuildSensors();
        },
        setSensorMerge(merge: { distanceM: number, depthM: number }) {
            this.sensorMerge = { distanceM: Math.max(0, merge.distanceM), depthM: Math.max(0, merge.depthM) };
            this.rebuildSensors();
        },
        /** Re-merge `rawSensors`, carrying the selection over to whichever entry now holds it. */
        rebuildSensors() {
            this.sensors = mergeSensors(this.rawSensors, this.sensorMerge);
            // Before the list first arrives a selection (e.g. from a share link)
            // can't be resolved yet; leave it for the next rebuild.
            if (!this.sensors.length) return;
            const sel = this.selectedSensor;
            if (sel?.id) {
                const id = resolveMergedId(this.sensors, sel.id);
                if (id !== sel.id) {
                    const s = id ? this.sensors.find(x => x.id === id) : null;
                    this.selectedSensor = s ? { id: s.id, depth: s.depth } : null;
                }
            }
            if (this.hoveredSensorId && !this.sensors.some(s => s.id === this.hoveredSensorId)) {
                this.hoveredSensorId = null;
            }
        },
        setProfilerColumn(col: ProfilerColumn | null) {
            this.profilerColumn = col;
        },
        setSelectedSensor(sensor: { id: string, depth: number } | null) {
            this.selectedSensor = sensor;
            // One observation selected at a time: a sensor replaces the glider or cast.
            if (sensor && this.selectedGliderId) this.selectGlider(null);
            if (sensor && this.selectedCastId) this.selectCast(null);
        },
        setCasts(payload: { casts: ShipCast[], truncated: boolean, total?: number }) {
            // Raw, as gliders: up to 20k casts, replaced whole, and a deep watcher walking them stalled each pick by ~300 ms.
            this.casts = markRaw(payload.casts);
            this.castsTruncated = payload.truncated;
            this.castsTotal = payload.total ?? payload.casts.length;
        },
        setAppSettings(s: { banner?: any, features?: Record<string, boolean> }) {
            this.appBanner = s.banner ?? null;
            this.features = { ...this.features, ...(s.features ?? {}) };
        },
        setCastYears(years: Array<{ year: number, ctd: number, bottle: number }>) {
            this.castYears = years;
        },
        setObsFilter(filter: ObsFilter) {
            const f = { ...filter, months: [...filter.months].sort((a, b) => a - b) };
            if (f.from && f.to && f.to <= f.from) [f.from, f.to] = [f.to, f.from];
            if (JSON.stringify(f) !== JSON.stringify(this.obsFilter)) trackEvent('obs_filter_changed', { filter: JSON.stringify(f) });
            this.obsFilter = f;
        },
        setSensorCoverage(coverage: Record<string, number[]>) {
            this.sensorCoverage = coverage;
        },
        setShowCastLayer(value: boolean) {
            this.showCastLayer = value;
        },
        setShowProtectedAreas(value: boolean) {
            this.showProtectedAreas = value;
        },
        setShowShellfish(value: boolean) {
            this.showShellfish = value;
        },
        setShowFinfish(value: boolean) {
            this.showFinfish = value;
        },
        /**
         * Select a ship cast (or clear with null). Its profiles take over the
         * right-hand vertical-profile drawer, where the model's profiles live.
         */
        selectCast(id: string | null, add = false) {
            // Shift-click: add beside the casts shown, or remove one already there; past GLIDER_PIN_COLORS.length the oldest goes.
            const pins = this.shownCasts;
            if (add && id && pins.length) {
                const existing = pins.find(p => p.id === id);
                if (existing) {
                    this.castPins = pins.filter(p => p !== existing);
                    id = this.castPins[this.castPins.length - 1]?.id ?? null;
                } else {
                    const kept = pins.slice(-(GLIDER_PIN_COLORS.length - 1));
                    this.castPins = [...kept, { id, color: GLIDER_PIN_COLORS.find(c => !kept.some(p => p.color === c))! }];
                }
            } else {
                this.castPins = id ? [{ id, color: GLIDER_PIN_COLORS[0]! }] : [];
            }
            if (id && id !== this.selectedCastId) trackEvent('cast_selected', { cast: id });
            this.selectedCastId = id;
            if (id) {
                if (this.selectedSensor?.id) this.selectedSensor = null;
                if (this.selectedGliderId) this.selectGlider(null);
                // Picked from the list while its layer is off: show it, as selectGlider does.
                this.showCastLayer = true;
                this.isVerticalProfileOpen = true;
                if (this.activeBottomTab !== 'explore') this.setActiveBottomTab('explore');
            }
        },
        setGliders(gliders: GliderDeployment[]) {
            // Raw: replaced whole, never edited, and clipping ~23k track points through proxies took 45 ms.
            this.gliders = markRaw(gliders);
        },
        /** Select a glider deployment (or clear with null) and show its section. */
        selectGlider(id: string | null) {
            if (id && id !== this.selectedGliderId) trackEvent('glider_selected', { deployment: id });
            if (id !== this.selectedGliderId) {
                this.gliderRange = null;
                this.gliderPins = [];
                this.gliderHover = null;
            }
            // Another kind of platform opens Comparison on its first tab.
            if (id && this.observationKind !== 'glider') this.comparisonTab = 'sections';
            this.selectedGliderId = id;
            if (id) {
                if (this.selectedCastId) this.selectCast(null);
                // Picked from the list while its layer is off: show it, or the map flies to nothing.
                if (this.gliders.find(g => g.id === id)?.kind === 'argo') this.showArgoLayer = true;
                else this.showGliderLayer = true;
                this.setExploreView('glider');
                // Comparing already: another pick is compared in place.
                if (this.activeBottomTab !== 'explore' && this.activeBottomTab !== 'comparison') this.setActiveBottomTab('explore');
            }
            else if (this.exploreView === 'glider') this.setExploreView('series');
        },
        /**
         * Pin `profile` into the profile drawer: replacing the pins, or with
         * `add` (Shift-click) beside them, where pinning one already pinned
         * unpins it. Past GLIDER_PIN_COLORS.length the oldest goes.
         */
        pinGliderProfile(profile: number, add = false) {
            const pins = this.gliderPins;
            const existing = pins.find(p => p.profile === profile);
            if (!add) {
                this.gliderPins = [existing ?? { profile, color: GLIDER_PIN_COLORS[0]! }];
            } else if (existing) {
                this.gliderPins = pins.filter(p => p !== existing);
            } else {
                const kept = pins.slice(-(GLIDER_PIN_COLORS.length - 1));
                const color = GLIDER_PIN_COLORS.find(c => !kept.some(p => p.color === c))!;
                this.gliderPins = [...kept, { profile, color }];
            }
            this.isVerticalProfileOpen = true;
        },
        unpinGliderProfile(profile: number) {
            this.gliderPins = this.gliderPins.filter(p => p.profile !== profile);
        },
        clearGliderPins() {
            this.gliderPins = [];
        },
        setGliderPinFix(profile: number, fix: GliderPin['fix']) {
            this.gliderPins = this.gliderPins.map(p => (p.profile === profile ? { ...p, fix } : p));
        },
        setGliderHover(hover: GliderHoverProfile | null) {
            this.gliderHover = hover ? markRaw(hover) : null;
        },
        setGliderHoverDepth(depth: number | null) {
            this.gliderHoverDepth = depth;
        },
        setGliderRange(range: [number, number] | null) {
            this.gliderRange = range;
        },
        setShowGliderLayer(value: boolean) {
            this.showGliderLayer = value;
        },
        setShowArgoLayer(value: boolean) {
            this.showArgoLayer = value;
        },
        toggleGliderTilt() {
            this.gliderTiltToken++;
        },
        setShowSeafloor(value: boolean) {
            this.showSeafloor = value;
        },
        setSensorSearchQuery(query: string) {
            this.sensorSearchQuery = query;
        },
        /**
         * Select a sensor: snap to closest available depth and set as active sensor.
         * Can be called from any component (sensorInfo, map click handler, etc.)
         */
        selectSensor(sensor_id: string, depth: number) {
            console.log("Selecting sensor", sensor_id, "at depth", depth);
            // depth === -1 here is the sensor registry's "profiles the water column"
            // sentinel (see sensorComparison.vue's isVariableDepth) — a different meaning
            // than the model's own -1 "bottom" pseudo-level in `depthsArray` below. There's
            // no single fixed depth to snap the model view to for a profiler, so skip it;
            // the model's currently-selected depth is left untouched here. ExplorePanel's
            // Timeseries moves it once the profiler's casts are known, if they miss this level.
            if (depth !== -1) {
                const depthsArray = this.sourceAxes?.depths;
                const closestDepth = depthsArray
                    ? [...depthsArray].sort((a, b) => Math.abs(a - depth) - Math.abs(b - depth))
                    : [];
                if (closestDepth.length > 0) {
                    const newDepthNc = closestDepth[0] ?? null;
                    const newDepth = newDepthNc !== null ? formatDepthLabel(newDepthNc) : null;
                    if (newDepth && newDepth !== this.selected_variable.depth) {
                        // Name both numbers and what moved. "Switched to closest
                        // available depth: 441.5m" left the user staring at a
                        // sensor card reading 1257 m and a map box reading
                        // 441.5 m with nothing connecting them — and never said
                        // it was the *map layer* that moved, not the sensor.
                        this.snackMessages.push({
                            color: 'warning',
                            // Rounded as `composables/useSensorFormat.ts`'s `depth2txt` rounds it:
                            // this line exists to be compared against the sensor
                            // card, and the raw float (1256.830810546875) reads
                            // as a third, unrelated number.
                            text: `Map layer moved to ${newDepth} m — the nearest model level to this sensor's ${depth.toFixed(0)} m`,
                        });
                        this.updateSelectedVariable({ depth: newDepth, depth_nc: newDepthNc });
                    }
                }
            }
            // A profiler opens on its own depth section, as a glider does.
            else this.setExploreView('sensor-depth');
            // Deliberately does not navigate. The sensor's series appears overlaid
            // on Explore's timeseries, which is the map-synced answer to "what did
            // I just click"; switching panes would yank the user out of the view
            // they're working in.
            this.showSensorLayer = true;
            // Another kind of platform opens Comparison on its first tab (a share link
            // sets the sensor directly, so its tab stays).
            const kind = depth === -1 ? 'profiler' : 'mooring';
            if (this.observationKind !== kind) this.comparisonTab = kind === 'profiler' ? 'sections' : 'overview';
            this.setSelectedSensor({ id: sensor_id, depth: depth });
        },

        setLastClickedMapPoint(point: { lat: number, lng: number } | null) {
            this.lastClickedMapPoint = point;
            // A new point knows nothing about its coverage until something
            // fetches for it; leaving the old verdict up would label the new
            // click with the previous one's domain status.
            this.modelDomain = null;
        },

        setModelDomainStatus(status: { inDomain: boolean, distanceKm: number | null } | null) {
            this.modelDomain = status;
        },

        setMapLayerLoading(loading: boolean) {
            this.mapLayerLoading = loading;
        },

        setTimePlaying(playing: boolean) {
            this.timePlaying = playing;
        },

        setCrossSectionLine(line: { lat: number, lng: number }[] | null) {
            this.crossSectionLine = line;
            this.crossSectionPins = [];
        },

        /** Add a column's profile to the drawer, or remove it when already there; past GLIDER_PIN_COLORS.length the oldest goes. */
        toggleCrossSectionPin(pin: Omit<CrossSectionPin, 'color'>) {
            const pins = this.crossSectionPins;
            if (pins.some(p => p.binIdx === pin.binIdx)) {
                this.crossSectionPins = pins.filter(p => p.binIdx !== pin.binIdx);
                return;
            }
            const kept = pins.slice(-(GLIDER_PIN_COLORS.length - 1));
            const color = GLIDER_PIN_COLORS.find(c => !kept.some(p => p.color === c))!;
            this.crossSectionPins = [...kept, { ...pin, color }];
            this.isVerticalProfileOpen = true;
        },

        clearCrossSectionPins() {
            this.crossSectionPins = [];
        },

        requestCrossSectionRedraw() {
            this.crossSectionPins = [];
            this.crossSectionLine = null;
            this.crossSectionRedrawToken++;
        },

        /** Set area `index` (the end adds one, up to MAX_OBS_AREAS), or remove it with null. */
        setObsArea(index: number, area: ObsArea | null) {
            const areas = [...this.obsAreas];
            index = Math.min(index, areas.length);
            if (!area) {
                areas.splice(index, 1);
                this.obsAreaFocus = Math.max(0, Math.min(this.obsAreaFocus, areas.length - 1));
            } else {
                if (index >= MAX_OBS_AREAS) return;
                if (index === areas.length) trackEvent('obs_area_drawn', { radius_km: Math.round(area.radiusKm), areas: index + 1, preset: area.preset ?? 'circle' });
                areas[index] = clampObsArea(area);
                this.obsAreaFocus = index;
            }
            this.obsAreas = areas;
        },

        /** The depth range is shared, so it applies to every area. */
        setObsAreaDepth(depthMin: number, depthMax: number) {
            this.obsAreas = this.obsAreas.map(a => clampObsArea({ ...a, depthMin, depthMax }));
        },

        focusObsArea(index: number) {
            this.obsAreaFocus = index;
        },

        /** Arm drawing into area `index`: an existing one to redraw it, by default a new one. */
        requestObsAreaRedraw(index = this.obsAreas.length) {
            this.obsAreaDrawIndex = index;
            this.obsAreaDrawOn = true;
            this.obsAreaDrawToken++;
        },

        /** Make area `index` (the end adds one) the named area `id`, and stop any drawing. */
        setObsAreaPreset(index: number, id: string) {
            const p = areaPreset(id);
            if (!p) return;
            const d = this.obsAreas[0];
            this.setObsArea(index, { ...presetCircle(p), preset: id,
                depthMin: d?.depthMin ?? AREA_DEFAULT_DEPTH[0], depthMax: d?.depthMax ?? AREA_DEFAULT_DEPTH[1] });
            this.obsAreaDrawOn = false;
            this.obsAreaDrawToken++;
            // Fit the map to it: people pick a name, not a place they're looking at.
            this.setMapFocus(presetBbox(p));
        },

        setObsAreaMarkers(markers: ObsAreaMarker[]) {
            this.obsAreaMarkers = markers;
        },

        toggleObsAreaTilt() {
            this.obsAreaTiltToken++;
        },

        setMapCenter(center: { lat: number, lng: number } | null) {
            this.mapCenter = center;
        },

        setMapFocus(bbox: [number, number, number, number]) {
            this.mapFocus = [...bbox];
        },

        pushSnack(message: { color: string, text: string }) {
            this.snackMessages.push(message);
        },

        toggleIsControlPanelOpen() {
            this.isControlPanelOpen = !this.isControlPanelOpen;
        },

        setShowColorbarSettings(value: boolean) {
            this.showColorbarSettings = value;
        },

        setIsVerticalProfileOpen(value: boolean) {
            this.isVerticalProfileOpen = value;
        },

        toggleIsVerticalProfileOpen() {
            this.isVerticalProfileOpen = !this.isVerticalProfileOpen;
        },

        setQueryMode(mode: 'point' | 'area') {
            if (mode !== this.queryMode) {
                trackEvent('query_mode_changed', { mode });
            }
            this.queryMode = mode;
        },

        setActiveBottomTab(tab: BottomTab) {
            if (tab !== this.activeBottomTab) {
                trackEvent('tab_switched', { from_tab: this.activeBottomTab, to_tab: tab });
            }
            this.activeBottomTab = tab;
        },

        setAnalysisSource(source: 'model' | 'sensor') {
            if (source !== this.analysisSource) {
                trackEvent('analysis_source_changed', { source });
            }
            this.analysisSource = source;
        },

        setExploreView(view: ExploreView) {
            if (view !== this.exploreView) {
                trackEvent('explore_view_changed', { view });
            }
            this.exploreView = view;
        },

        // No analytics event here, unlike the setters above — this fires on
        // every bin-mode toggle click, a display-density choice rather than a
        // discrete user action worth counting (same reasoning as the other
        // exclusions for high-frequency, non-navigational state changes).
        setExploreBinMode(mode: 'hourly' | 'daily' | 'monthly') {
            this.exploreBinMode = mode;
            // Hourly data only covers the retention window (`dts`); an instant picked
            // in daily/monthly history would leave the map tile and profile empty.
            const dt = this.selected_variable.dt;
            const dts = this.sourceAxes?.dts;
            if (mode !== 'hourly' || !dt || !dts?.length) return;
            const ms = dt.valueOf();
            if (ms >= dts[0]! && ms <= dts[dts.length - 1]!) return;
            const latest = moment.utc(dts[dts.length - 1]!);
            this.updateSelectedVariable({ dt: latest });
            this.mapLayerNotice = `Hourly data covers only recent months — moved to the latest, ${utc2pst(latest)}.`;
        },

        setExploreWindowEnd(ms: number | null) {
            this.exploreWindowEnd = ms;
        },

        setViewStateField(scope: string, key: string, value: unknown) {
            const bag = this.viewState[scope] ?? (this.viewState[scope] = {});
            bag[key] = value;
        },

        /** Wholesale replace — restore only; normal writes go field by field. */
        setViewState(bags: Record<string, Record<string, unknown>>) {
            this.viewState = bags;
        },

        setAnalysisTab(tab: string) {
            this.analysisTab = tab;
        },

        setAnalysisSeason(season: string) {
            this.analysisSeason = season;
        },

        setComparisonTab(tab: string) {
            this.comparisonTab = tab;
        },

        setComparisonSeason(season: string) {
            this.comparisonSeason = season;
        },

        setMapView(view: { center: [number, number], zoom: number, bearing: number, pitch: number } | null) {
            this.mapView = view;
        },

        setPendingShare(state: any) {
            this.pendingShare = state;
        },

        clearPendingShare() {
            this.pendingShare = null;
            this.shareRestorePending = false;
        },

        takePendingMapView() {
            const v = this.pendingMapView;
            this.pendingMapView = null;
            return v;
        },

        takePendingWindowEnd() {
            const v = this.pendingWindowEnd;
            this.pendingWindowEnd = null;
            return v;
        },
    }
})