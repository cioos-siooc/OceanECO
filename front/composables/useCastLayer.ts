import type { FeatureCollection, Point } from 'geojson';
import type mapboxgl from 'mapbox-gl';
import { chart } from '@/config/palette';
import type { CastPin, ShipCast } from '@/stores/main';

// DFO IOS ship casts: one dot per cast, sensor blue like every observation.
// A CTD cast is a filled dot, a bottle cast a ring (discrete samples). A year
// of casts runs to a couple of thousand points, often repeated at the same
// stations, so they cluster below CLUSTER_MAX_ZOOM; a cluster click zooms in.
const INK = '#d4d9de';
const ACCENT = '#ffffff';

const SOURCE = 'ship-casts';
const LAYER_CLUSTER = 'ship-casts-cluster';
const LAYER_CLUSTER_COUNT = 'ship-casts-cluster-count';
const LAYER_POINT = 'ship-casts-point';
const LAYER_SELECTED = 'ship-casts-selected';
export const CAST_CLICK_LAYERS = [LAYER_CLUSTER, LAYER_POINT];
const CAST_LAYER_IDS = [LAYER_CLUSTER, LAYER_CLUSTER_COUNT, LAYER_SELECTED, LAYER_POINT];
const CLUSTER_MAX_ZOOM = 9;
const NONE = ['==', ['get', 'id'], '__none__'];

// Casts without the selected variable fade, as stations do; a cluster fades only if none of its casts has it.
const FADED = 0.2;
const hasOpacity = (full: number) => ['case', ['get', 'has'], full, FADED];

function toGeoJSON(casts: ShipCast[], varId: string | null): FeatureCollection {
    return {
        type: 'FeatureCollection',
        features: casts.map(c => ({
            type: 'Feature',
            properties: { id: c.id, kind: c.kind, has: !varId || c.variables.includes(varId) },
            geometry: { type: 'Point', coordinates: [c.lon, c.lat] },
        })),
    };
}

/**
 * Add the cast layers, or replace their points. Clicking a cast selects it
 * through `onClick`; casts stacked on one spot (a station's CTD and bottle
 * casts share coordinates) go to `onMulti` instead, with the click's screen
 * point. Clicking a cluster zooms to where it splits. Returns a detach
 * function for the listeners (only attached on first add).
 */
export function addCastLayer(
    map: mapboxgl.Map, casts: ShipCast[], varId: string | null, onClick: (id: string, add: boolean) => void,
    onMulti: (ids: string[], x: number, y: number) => void,
): (() => void) | null {
    const data = toGeoJSON(casts, varId);
    const existing = map.getSource(SOURCE) as mapboxgl.GeoJSONSource | undefined;
    if (existing) {
        existing.setData(data);
        return null;
    }
    map.addSource(SOURCE, {
        type: 'geojson', data,
        cluster: true, clusterMaxZoom: CLUSTER_MAX_ZOOM, clusterRadius: 28,
        clusterProperties: { has: ['any', ['get', 'has']] },
    });
    // Under the sensor markers when they exist, so a mooring beside a station stays clickable.
    const before = map.getLayer('stations-selected') ? 'stations-selected' : undefined;
    map.addLayer({
        id: LAYER_CLUSTER, type: 'circle', source: SOURCE, filter: ['has', 'point_count'],
        paint: {
            'circle-color': chart.sensor,
            'circle-opacity': hasOpacity(0.25),
            'circle-stroke-color': chart.sensor,
            'circle-stroke-opacity': hasOpacity(1),
            'circle-stroke-width': 1.5,
            'circle-radius': ['step', ['get', 'point_count'], 9, 20, 12, 100, 16, 500, 20],
        },
    }, before);
    map.addLayer({
        id: LAYER_CLUSTER_COUNT, type: 'symbol', source: SOURCE, filter: ['has', 'point_count'],
        layout: {
            'text-field': ['get', 'point_count_abbreviated'],
            'text-size': 10,
            'text-font': ['DIN Offc Pro Medium', 'Arial Unicode MS Regular'],
            'text-allow-overlap': true,
        },
        paint: { 'text-color': INK, 'text-opacity': hasOpacity(1) },
    }, before);
    map.addLayer({
        id: LAYER_SELECTED, type: 'circle', source: SOURCE, filter: NONE,
        paint: { 'circle-radius': 8, 'circle-color': 'rgba(0,0,0,0)', 'circle-stroke-color': ACCENT, 'circle-stroke-width': 2.5 },
    }, before);
    map.addLayer({
        id: LAYER_POINT, type: 'circle', source: SOURCE, filter: ['!', ['has', 'point_count']],
        paint: {
            'circle-radius': ['interpolate', ['linear'], ['zoom'], 6, 3, 12, 5],
            'circle-color': ['case', ['==', ['get', 'kind'], 'bottle'], 'rgba(0,0,0,0)', chart.sensor],
            'circle-stroke-color': ['case', ['==', ['get', 'kind'], 'bottle'], chart.sensor, 'rgba(0,0,0,0.7)'],
            'circle-stroke-width': ['case', ['==', ['get', 'kind'], 'bottle'], 1.8, 1],
            'circle-opacity': hasOpacity(1),
            'circle-stroke-opacity': hasOpacity(1),
        },
    }, before);

    const onPoint = (evt: mapboxgl.MapLayerMouseEvent) => {
        const feats = evt.features ?? [];
        const at = (f: any) => (f.geometry as Point).coordinates.join();
        const here = feats[0] && at(feats[0]);
        const ids = [...new Set(feats.filter(f => at(f) === here).map(f => f.properties?.id as string))].filter(Boolean);
        if (ids.length > 1) onMulti(ids, evt.point.x, evt.point.y);
        else if (ids[0]) onClick(ids[0], evt.originalEvent.shiftKey);
    };
    const onCluster = (evt: mapboxgl.MapLayerMouseEvent) => {
        const f = evt.features?.[0];
        if (!f) return;
        const center = (f.geometry as Point).coordinates as [number, number];
        (map.getSource(SOURCE) as mapboxgl.GeoJSONSource).getClusterExpansionZoom(f.properties?.cluster_id, (err, zoom) => {
            if (!err && zoom != null) map.easeTo({ center, zoom });
        });
    };
    const enter = () => { map.getCanvas().style.cursor = 'pointer'; };
    const leave = () => { map.getCanvas().style.cursor = ''; };
    map.on('click', LAYER_POINT, onPoint);
    map.on('click', LAYER_CLUSTER, onCluster);
    for (const layer of CAST_CLICK_LAYERS) {
        map.on('mouseenter', layer, enter);
        map.on('mouseleave', layer, leave);
    }
    return () => {
        try {
            map.off('click', LAYER_POINT, onPoint);
            map.off('click', LAYER_CLUSTER, onCluster);
            for (const layer of CAST_CLICK_LAYERS) {
                map.off('mouseenter', layer, enter);
                map.off('mouseleave', layer, leave);
            }
        } catch { /* map already removed */ }
    };
}

export function setCastLayerVisibility(map: mapboxgl.Map | null, visible: boolean) {
    for (const id of CAST_LAYER_IDS) {
        try { if (map?.getLayer(id)) map.setLayoutProperty(id, 'visibility', visible ? 'visible' : 'none'); } catch { /* style reloading */ }
    }
}

/** Ring the casts in the profile drawer, each in its line's colour when there are several. Clustered casts show no ring until zoomed in. */
export function setSelectedCast(map: mapboxgl.Map | null, pins: CastPin[]) {
    if (!map?.getLayer(LAYER_SELECTED)) return;
    map.setFilter(LAYER_SELECTED, pins.length ? ['all', ['!', ['has', 'point_count']], ['in', ['get', 'id'], ['literal', pins.map(p => p.id)]]] : NONE);
    map.setPaintProperty(LAYER_SELECTED, 'circle-stroke-color',
        pins.length > 1 ? ['match', ['get', 'id'], ...pins.flatMap(p => [p.id, p.color]), ACCENT] : ACCENT);
}
