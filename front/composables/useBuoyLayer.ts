import type { FeatureCollection, Geometry, GeoJsonProperties } from 'geojson';
import useStationsInteraction from './useStationsInteraction';
import { chart } from '@/config/palette';
import { addSvgImage, markerSvg } from '@/utils/mapMarkers';

// Marker sprites: shape says what kind of sensor sits at a location (square
// for fixed depth, diamond for a profiler), fill says live or historic; see
// utils/mapMarkers.ts.
const ACCENT = '#ffffff';

// Selection: accent crosshair ticks around whichever marker holds the selected sensor.
function makeSelectedSvg() {
    return `<svg xmlns="http://www.w3.org/2000/svg" width="56" height="56" viewBox="0 0 56 56">
        <g stroke="rgba(0,0,0,0.6)" stroke-width="5" stroke-linecap="square">
            <path d="M4 28h10M42 28h10M28 4v10M28 42v10"/>
        </g>
        <g stroke="${ACCENT}" stroke-width="2.6" stroke-linecap="square">
            <path d="M4 28h10M42 28h10M28 4v10M28 42v10"/>
        </g>
        <rect x="13" y="13" width="30" height="30" fill="none" stroke="rgba(0,0,0,0.6)" stroke-width="5"/>
        <rect x="13" y="13" width="30" height="30" fill="none" stroke="${ACCENT}" stroke-width="2.4"/>
    </svg>`;
}

export const STATIONS_LAYER_ID = 'stations-circles';
export const SOURCE_ID = 'stations';
const LAYER_BADGE_ID = 'stations-badge';
const LAYER_SELECTED_ID = 'stations-selected';
const LAYER_HOVER_GLOW_ID = 'stations-hover-glow';
const LAYER_HOVER_ID = 'stations-hover';

// Markers grow with zoom so they stay findable zoomed out and clear of
// neighbours once the passages open up.
const ICON_SIZE = ['interpolate', ['linear'], ['zoom'], 6, 0.85, 10, 1, 14, 1.25];

// Every layer the buoy overlay owns — the Overlay rail's "Sensor Layer" toggle
// hides them as one group.
export const BUOY_LAYER_IDS = [STATIONS_LAYER_ID, LAYER_BADGE_ID, LAYER_SELECTED_ID, LAYER_HOVER_GLOW_ID, LAYER_HOVER_ID];

export function setBuoyLayerVisibility(map: any, visible: boolean) {
    if (!map) return;
    const visibility = visible ? 'visible' : 'none';
    for (const id of BUOY_LAYER_IDS) {
        try { if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', visibility); } catch { /* best-effort: the map, layer or chart may already be gone */ }
    }
}
const IMG = {
    fixedLive: 'buoy-fixed-live',
    fixedHistoric: 'buoy-fixed-historic',
    profilerLive: 'buoy-profiler-live',
    profilerHistoric: 'buoy-profiler-historic',
    selected: 'buoy-selected',
} as const;

// A location with any profiler draws as a diamond; live wins over historic
// when a location mixes the two. (Deactivated sensors never reach the map:
// /sensors returns active ones only.)
const MARKER_IMAGE = [
    'case',
    ['get', 'isRealtime'],
    ['case', ['get', 'isVariableDepth'], IMG.profilerLive, IMG.fixedLive],
    ['case', ['get', 'isVariableDepth'], IMG.profilerHistoric, IMG.fixedHistoric],
];

/** Ring the marker holding `sensorId` (or clear the ring with null). */
export function setSelectedBuoy(map: any, sensorId: string | null) {
    if (!map?.getLayer(LAYER_SELECTED_ID)) return;
    map.setFilter(LAYER_SELECTED_ID, sensorId
        ? ['in', `|${sensorId}|`, ['get', 'sensorIds']]
        : ['==', ['get', 'sensorIds'], '__none__']);
}

/** Glow and enlarge the marker holding `sensorId` (or clear it with null). */
export function setHoveredBuoy(map: any, sensorId: string | null) {
    const filter = sensorId
        ? ['in', `|${sensorId}|`, ['get', 'sensorIds']]
        : ['==', ['get', 'sensorIds'], '__none__'];
    for (const id of [LAYER_HOVER_GLOW_ID, LAYER_HOVER_ID]) {
        if (map?.getLayer(id)) map.setFilter(id, filter);
    }
}

export type MultiSensorCandidate = {
    id: string;
    name: string;
    depth: number;
    depth_min?: number | null;
    depth_max?: number | null;
    isRealtime: boolean;
    lat: number;
    lon: number;
};

/**
 * Add (or replace) the buoy symbol layer for mooring stations.
 * Returns a detach function that removes event listeners when called.
 */
export async function addBuoyLayer(
    map: any,
    geojson: FeatureCollection<Geometry, GeoJsonProperties>,
    onSensorClick: (sensor_id: string, depth: number) => void,
    onMultiSensorClick: (sensors: MultiSensorCandidate[], screenX: number, screenY: number) => void,
    onSpiderfyClick: (sensors: MultiSensorCandidate[], screenX: number, screenY: number) => void,
): Promise<() => void> {
    await Promise.all([
        addSvgImage(map, IMG.fixedLive, markerSvg('square', true), 32),
        addSvgImage(map, IMG.fixedHistoric, markerSvg('square', false), 32),
        addSvgImage(map, IMG.profilerLive, markerSvg('diamond', true), 32),
        addSvgImage(map, IMG.profilerHistoric, markerSvg('diamond', false), 32),
        addSvgImage(map, IMG.selected, makeSelectedSvg(), 56),
    ]);

    // Remove existing layers/source before re-adding
    try { if (map.getLayer(LAYER_HOVER_ID)) map.removeLayer(LAYER_HOVER_ID); } catch { /* best-effort: the map, layer or chart may already be gone */ }
    try { if (map.getLayer(LAYER_HOVER_GLOW_ID)) map.removeLayer(LAYER_HOVER_GLOW_ID); } catch { /* best-effort: the map, layer or chart may already be gone */ }
    try { if (map.getLayer(LAYER_SELECTED_ID)) map.removeLayer(LAYER_SELECTED_ID); } catch { /* best-effort: the map, layer or chart may already be gone */ }
    try { if (map.getLayer(LAYER_BADGE_ID)) map.removeLayer(LAYER_BADGE_ID); } catch { /* best-effort: the map, layer or chart may already be gone */ }
    try { if (map.getLayer(STATIONS_LAYER_ID)) map.removeLayer(STATIONS_LAYER_ID); } catch { /* best-effort: the map, layer or chart may already be gone */ }
    try { if (map.getSource(SOURCE_ID)) map.removeSource(SOURCE_ID); } catch { /* best-effort: the map, layer or chart may already be gone */ }

    map.addSource(SOURCE_ID, { type: 'geojson', data: geojson });
    map.addLayer({
        id: STATIONS_LAYER_ID,
        type: 'symbol',
        source: SOURCE_ID,
        layout: {
            'icon-image': MARKER_IMAGE,
            'icon-size': ICON_SIZE,
            'icon-allow-overlap': true,
            'icon-anchor': 'center',
        },
    });

    // Badge layer: count on top-right for multi-sensor locations
    map.addLayer({
        id: LAYER_BADGE_ID,
        type: 'symbol',
        source: SOURCE_ID,
        filter: ['>', ['get', 'sensorCount'], 1],
        layout: {
            'text-field': ['to-string', ['get', 'sensorCount']],
            'text-size': 10,
            'text-font': ['DIN Offc Pro Medium', 'Arial Unicode MS Regular'],
            'text-offset': [1.3, -1.2],
            'text-allow-overlap': true,
            'text-ignore-placement': true,
        },
        paint: {
            'text-color': '#d4d9de',
            'text-halo-color': '#0d0f11',
            'text-halo-width': 2,
        },
    });

    // Selection ring, drawn under the marker it surrounds. Starts empty;
    // setSelectedBuoy() points its filter at the selected sensor.
    map.addLayer({
        id: LAYER_SELECTED_ID,
        type: 'symbol',
        source: SOURCE_ID,
        filter: ['==', ['get', 'sensorIds'], '__none__'],
        layout: {
            'icon-image': IMG.selected,
            'icon-size': ICON_SIZE,
            'icon-allow-overlap': true,
            'icon-ignore-placement': true,
        },
    }, STATIONS_LAYER_ID);

    // Hover highlight from the sensor list: a soft blue glow and an enlarged
    // copy of the marker, drawn above everything else. Starts empty;
    // setHoveredBuoy() points both filters at the hovered sensor.
    map.addLayer({
        id: LAYER_HOVER_GLOW_ID,
        type: 'circle',
        source: SOURCE_ID,
        filter: ['==', ['get', 'sensorIds'], '__none__'],
        paint: {
            'circle-radius': 22,
            'circle-color': chart.sensor,
            'circle-opacity': 0.55,
            'circle-blur': 0.9,
        },
    });
    map.addLayer({
        id: LAYER_HOVER_ID,
        type: 'symbol',
        source: SOURCE_ID,
        filter: ['==', ['get', 'sensorIds'], '__none__'],
        layout: {
            'icon-image': MARKER_IMAGE,
            'icon-size': ['interpolate', ['linear'], ['zoom'], 6, 1.4, 10, 1.6, 14, 1.9],
            'icon-allow-overlap': true,
            'icon-ignore-placement': true,
        },
    });

    const layerAdapter = {
        on: (event: string, handler: (evt: any) => void) => {
            map.on(event, STATIONS_LAYER_ID, handler);
            return () => { try { map.off(event, STATIONS_LAYER_ID, handler); } catch { /* best-effort: the map, layer or chart may already be gone */ } };
        },
    };

    const stations = useStationsInteraction(() => map, STATIONS_LAYER_ID, onSensorClick, onMultiSensorClick, onSpiderfyClick);
    return stations.attach(layerAdapter) ?? (() => {});
}
