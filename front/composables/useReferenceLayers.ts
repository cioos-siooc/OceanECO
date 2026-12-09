/**
 * Reference layers: context drawn under the observations, from static GeoJSON
 * built by scripts/fetch_map_layers.py and loaded on first toggle.
 * - Protected areas: dashed off-white outlines (CPCAD marine + NOAA MPA Inventory).
 * - Aquaculture: site points, shellfish (ochre scallop) and finfish (salmon fish)
 *   as separate layers on one source (DFO licences).
 * Hovering any of them describes it in the cursor readout; clicks pass through
 * to the model point.
 */
import type mapboxgl from 'mapbox-gl';
import { ref, watch } from 'vue';
import { useMainStore } from '~/stores/main';
import { GLIDER_BASE_LAYER } from './useGliderLayer';
import { CAST_CLICK_LAYERS } from './useCastLayer';
import { addSvgImage, PROTECTED_INK, siteSvg } from '@/utils/mapMarkers';

const NONE = ['==', ['id'], -1];
const PA = { source: 'protected-areas', fill: 'protected-areas-fill', line: 'protected-areas-line', hover: 'protected-areas-hover' };
const AQ = { source: 'aquaculture', shellfish: 'aquaculture-shellfish', finfish: 'aquaculture-finfish' };
const GROUPS = {
    protected: [PA.fill, PA.line, PA.hover],
    shellfish: [AQ.shellfish],
    finfish: [AQ.finfish],
} as const;
type Group = keyof typeof GROUPS;
// Bottom to top. A group goes under the first layer above it that exists, so
// any load order stacks the same; observation layers added later land on top.
const STACK = [...GROUPS.protected, ...GROUPS.shellfish, ...GROUPS.finfish, GLIDER_BASE_LAYER, ...CAST_CLICK_LAYERS, 'stations-selected'];
const HOVERABLE = [AQ.finfish, AQ.shellfish, PA.fill];

export type HoveredRef = { name: string; lines: string[] };

function describe(layer: string, p: Record<string, any>): HoveredRef {
    if (layer === AQ.shellfish || layer === AQ.finfish) {
        return {
            name: p.name,
            lines: [[p.kind === 'finfish' ? 'Finfish farm' : 'Shellfish farm', p.method].filter(Boolean).join(' · '), p.species].filter(Boolean),
        };
    }
    return { name: p.name, lines: [[p.designation, p.fishing].filter(Boolean).join(' · ')].filter(Boolean) };
}

export function useReferenceLayers(getMap: () => mapboxgl.Map | null) {
    const mainStore = useMainStore();
    const hoveredRef = ref<HoveredRef | null>(null);
    let hoverBound = false;

    function before(map: mapboxgl.Map, group: Group): string | undefined {
        const above = STACK.slice(STACK.indexOf(GROUPS[group][GROUPS[group].length - 1]!) + 1);
        return above.find(id => map.getLayer(id));
    }

    function bindHover(map: mapboxgl.Map) {
        if (hoverBound) return;
        hoverBound = true;
        map.on('mousemove', (e) => {
            const layers = HOVERABLE.filter(id => map.getLayer(id) && map.getLayoutProperty(id, 'visibility') !== 'none');
            const f = layers.length ? map.queryRenderedFeatures(e.point, { layers })[0] : undefined;
            if (map.getLayer(PA.hover)) map.setFilter(PA.hover, f?.layer?.id === PA.fill ? ['==', ['id'], f.id as number] : NONE);
            hoveredRef.value = f ? describe(f.layer!.id, f.properties ?? {}) : null;
        });
        map.getCanvas().addEventListener('mouseleave', () => { hoveredRef.value = null; });
    }

    function addAreas(map: mapboxgl.Map, g: typeof PA, group: Group, data: any, attribution: string, paint: { color: string; fill: number; line: number; dash?: number[] }) {
        map.addSource(g.source, { type: 'geojson', data, generateId: true, attribution });
        const b = before(map, group);
        map.addLayer({ id: g.fill, type: 'fill', source: g.source, paint: { 'fill-color': paint.color, 'fill-opacity': paint.fill } }, b);
        map.addLayer({
            id: g.line, type: 'line', source: g.source,
            paint: { 'line-color': paint.color, 'line-width': 1.2, 'line-opacity': paint.line, ...(paint.dash ? { 'line-dasharray': paint.dash } : {}) },
        }, b);
        map.addLayer({ id: g.hover, type: 'line', source: g.source, filter: NONE, paint: { 'line-color': paint.color, 'line-width': 2.5 } }, b);
    }

    const ensure: Record<Group, (map: mapboxgl.Map) => Promise<void>> = {
        async protected(map) {
            if (!map.getSource(PA.source)) {
                // OGL-Canada asks for this acknowledgement; NOAA's is public domain but credited too.
                addAreas(map, PA, 'protected', '/layers/protected_areas.geojson',
                    'Protected areas: ECCC CPCAD (Open Government Licence – Canada), NOAA',
                    { color: PROTECTED_INK, fill: 0.08, line: 0.85, dash: [3, 2] });
            }
        },
        shellfish: map => ensureAquaculture(map),
        finfish: map => ensureAquaculture(map),
    };

    // Both kinds share one source; each layer is added hidden and shown by its own flag.
    async function ensureAquaculture(map: mapboxgl.Map) {
        if (map.getSource(AQ.source)) return;
        await Promise.all([
            addSvgImage(map, 'aqua-shellfish', siteSvg('shellfish'), 32),
            addSvgImage(map, 'aqua-finfish', siteSvg('finfish'), 32),
        ]);
        if (map.getSource(AQ.source)) return; // a second toggle raced us
        map.addSource(AQ.source, {
            type: 'geojson', data: '/layers/aquaculture.geojson',
            attribution: 'Aquaculture: DFO (Open Government Licence – Canada)',
        });
        for (const kind of ['shellfish', 'finfish'] as const) {
            map.addLayer({
                id: AQ[kind], type: 'symbol', source: AQ.source,
                filter: ['==', ['get', 'kind'], kind],
                layout: {
                    visibility: 'none',
                    'icon-image': `aqua-${kind}`,
                    'icon-size': ['interpolate', ['linear'], ['zoom'], 6, 0.7, 10, 1, 14, 1.3],
                    'icon-allow-overlap': true,
                },
            }, before(map, kind));
        }
    }

    const flags: Record<Group, () => boolean> = {
        protected: () => mainStore.showProtectedAreas,
        shellfish: () => mainStore.showShellfish,
        finfish: () => mainStore.showFinfish,
    };

    async function setVisible(group: Group) {
        const map = getMap();
        if (!map) return;
        const on = flags[group]();
        if (on) await ensure[group](map);
        bindHover(map);
        for (const id of GROUPS[group]) {
            if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none');
        }
        if (!on) hoveredRef.value = null;
    }

    for (const group of Object.keys(GROUPS) as Group[]) {
        watch(flags[group], () => setVisible(group).catch((e) => console.warn(`reference layer ${group} failed:`, e)));
    }

    /** Call once the style has loaded, so a shared link with a layer on draws it. */
    function addReferenceLayers() {
        for (const group of Object.keys(GROUPS) as Group[]) {
            if (flags[group]()) setVisible(group).catch((e) => console.warn(`reference layer ${group} failed:`, e));
        }
    }

    return { addReferenceLayers, hoveredRef };
}
