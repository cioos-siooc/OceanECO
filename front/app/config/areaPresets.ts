import { shallowRef } from 'vue'
import { haversineM } from '@/utils/sensorMerge'

type Ring = [number, number][]
/**
 * A named area the Area tab offers beside a drawn circle. `shape` is its
 * outline as GeoJSON MultiPolygon coordinates (closed [lng, lat] rings, each
 * polygon's first ring its outline and the rest its holes); the API tests
 * observations and model cells against it.
 */
export interface AreaPreset { id: string, name: string, shape: Ring[][] }

/**
 * The inlets and sounds people ask about most. Each is an open ring traced
 * on the NRCan 10 m DEM coastline (the seafloor tiles, scripts/seafloor_tiles.md);
 * it crosses water only at the area's mouth, so it holds that water body and
 * none of its neighbours'.
 */
const INLETS: { id: string, name: string, ring: Ring }[] = [
    { id: 'baynes-sound', name: 'Baynes Sound', ring: [[-124.92, 49.645], [-124.875, 49.642], [-124.85, 49.6], [-124.83, 49.555], [-124.78, 49.515], [-124.72, 49.49], [-124.685, 49.482], [-124.675, 49.45], [-124.73, 49.44], [-124.82, 49.48], [-124.875, 49.53], [-124.905, 49.58], [-124.94, 49.63]] },
    { id: 'burrard-inlet', name: 'Burrard Inlet & Indian Arm', ring: [[-123.26, 49.335], [-123.27, 49.265], [-123.2, 49.26], [-123.12, 49.265], [-123.05, 49.275], [-122.88, 49.28], [-122.84, 49.28], [-122.84, 49.3], [-122.86, 49.36], [-122.85, 49.4], [-122.86, 49.48], [-122.89, 49.48], [-122.92, 49.4], [-122.95, 49.33], [-123.05, 49.31], [-123.15, 49.33], [-123.22, 49.345]] },
    { id: 'desolation-sound', name: 'Desolation Sound', ring: [[-124.885, 50.07], [-124.81, 50.075], [-124.77, 50.085], [-124.72, 50.09], [-124.7, 50.09], [-124.655, 50.1], [-124.63, 50.15], [-124.7, 50.165], [-124.77, 50.16], [-124.83, 50.13], [-124.87, 50.125]] },
    { id: 'hood-canal', name: 'Hood Canal', ring: [[-123.2, 47.36], [-123.13, 47.32], [-123.03, 47.33], [-122.95, 47.36], [-122.87, 47.4], [-122.835, 47.43], [-122.835, 47.45], [-122.9, 47.48], [-122.93, 47.56], [-122.89, 47.62], [-122.8, 47.655], [-122.735, 47.665], [-122.715, 47.72], [-122.695, 47.78], [-122.63, 47.83], [-122.565, 47.85], [-122.57, 47.92], [-122.74, 47.92], [-122.8, 47.88], [-122.91, 47.86], [-122.92, 47.75], [-122.98, 47.68], [-123.1, 47.55], [-123.2, 47.42]] },
    { id: 'howe-sound', name: 'Howe Sound', ring: [[-123.54, 49.4], [-123.4, 49.335], [-123.26, 49.335], [-123.24, 49.38], [-123.2, 49.48], [-123.16, 49.6], [-123.13, 49.69], [-123.16, 49.72], [-123.25, 49.68], [-123.3, 49.56], [-123.4, 49.57], [-123.52, 49.53], [-123.55, 49.45]] },
    { id: 'jervis-inlet', name: 'Jervis Inlet', ring: [[-124.24, 49.79], [-124.12, 49.8], [-124.12, 49.85], [-124.07, 49.94], [-124.03, 50.01], [-124, 50.22], [-123.95, 50.23], [-123.85, 50.2], [-123.78, 50.215], [-123.75, 50.2], [-123.78, 50.165], [-123.74, 50.1], [-123.735, 50.08], [-123.79, 50.04], [-123.84, 50.03], [-123.82, 49.9], [-123.83, 49.8], [-123.87, 49.775], [-123.93, 49.775], [-123.975, 49.765], [-124.03, 49.765], [-124.1, 49.76], [-124.24, 49.745]] },
    { id: 'okeover-inlet', name: 'Okeover & Malaspina inlets', ring: [[-124.81, 50.075], [-124.77, 50.085], [-124.72, 50.09], [-124.7, 50.09], [-124.66, 50.085], [-124.66, 50.065], [-124.69, 50.05], [-124.69, 50], [-124.665, 49.965], [-124.7, 49.955], [-124.74, 49.99], [-124.785, 50.02], [-124.815, 50.055]] },
    { id: 'saanich-inlet', name: 'Saanich Inlet', ring: [[-123.55, 48.7], [-123.47, 48.685], [-123.45, 48.66], [-123.455, 48.575], [-123.47, 48.555], [-123.49, 48.55], [-123.53, 48.54], [-123.54, 48.5], [-123.555, 48.488], [-123.575, 48.55], [-123.565, 48.62], [-123.57, 48.66]] },
    { id: 'sechelt-inlet', name: 'Sechelt Inlet', ring: [[-123.975, 49.765], [-123.93, 49.775], [-123.86, 49.745], [-123.74, 49.8], [-123.7, 49.79], [-123.66, 49.72], [-123.53, 49.72], [-123.515, 49.7], [-123.58, 49.66], [-123.65, 49.635], [-123.72, 49.625], [-123.76, 49.6], [-123.745, 49.55], [-123.735, 49.5], [-123.745, 49.478], [-123.8, 49.49], [-123.82, 49.56], [-123.865, 49.63], [-123.905, 49.72], [-123.96, 49.755]] },
    { id: 'strait-of-georgia', name: 'Strait of Georgia', ring: [[-125.24, 50.03], [-124.95, 50], [-124.76, 49.98], [-124.55, 49.86], [-124.35, 49.79], [-124.24, 49.79], [-124.24, 49.745], [-124.12, 49.7], [-124.07, 49.64], [-123.95, 49.53], [-123.8, 49.465], [-123.54, 49.4], [-123.4, 49.335], [-123.26, 49.335], [-123.27, 49.265], [-123.2, 49.12], [-123.1, 49.02], [-123, 49.1], [-122.8, 49.06], [-122.73, 48.97], [-122.76, 48.86], [-122.97, 48.8], [-123.04, 48.78], [-123.15, 48.82], [-123.27, 48.87], [-123.4, 48.95], [-123.55, 49.07], [-123.66, 49.15], [-123.85, 49.2], [-124.05, 49.25], [-124.3, 49.33], [-124.5, 49.37], [-124.675, 49.45], [-124.685, 49.482], [-124.645, 49.505], [-124.7, 49.555], [-124.76, 49.565], [-124.85, 49.6], [-124.875, 49.642], [-124.93, 49.7], [-125.08, 49.78], [-125.19, 49.87]] },
]

export const AREA_PRESETS: AreaPreset[] = INLETS.map(({ ring, ...p }) => ({ ...p, shape: [[[...ring, ring[0]!]]] }))

/** Marine protected and conserved areas, from the map's own layer (scripts/fetch_map_layers.py) once loaded. */
export const PROTECTED_PRESETS = shallowRef<AreaPreset[]>([])
const protectedById = shallowRef(new Map<string, AreaPreset>())
let loading: Promise<void> | null = null
export function loadProtectedPresets(): Promise<void> {
    loading ??= fetch('/layers/protected_areas.geojson')
        .then((r) => { if (!r.ok) throw new Error(`protected areas: HTTP ${r.status}`); return r.json() })
        .then((fc: GeoJSON.FeatureCollection<GeoJSON.Polygon | GeoJSON.MultiPolygon>) => {
            const named = fc.features.map(f => ({ name: String(f.properties?.name), g: f.geometry }))
                .sort((a, b) => a.name.localeCompare(b.name))
            const count = new Map<string, number>(), seen = new Map<string, number>()
            named.forEach(({ name }) => count.set(name, (count.get(name) ?? 0) + 1))
            // The id (in share links) is the name, so it outlives the layer's refreshes.
            PROTECTED_PRESETS.value = named.map(({ name, g }) => {
                const k = (seen.get(name) ?? 0) + 1
                seen.set(name, k)
                const slug = name.normalize('NFKD').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')
                return {
                    id: `pa-${slug}${k > 1 ? `-${k}` : ''}`,
                    name: count.get(name)! > 1 ? `${name} (part ${k})` : name,
                    shape: (g.type === 'Polygon' ? [g.coordinates] : g.coordinates) as Ring[][],
                }
            })
            protectedById.value = new Map(PROTECTED_PRESETS.value.map(p => [p.id, p]))
        })
        .catch((e) => { loading = null; throw e })
    return loading
}

const byId = new Map(AREA_PRESETS.map(p => [p.id, p]))
export const areaPreset = (id: string | undefined) => (id ? byId.get(id) ?? protectedById.value.get(id) : undefined)

/** A preset's outer rings' vertices (holes lie inside them). */
export const presetVertices = (p: AreaPreset) => p.shape.flatMap(poly => poly[0]!)

/** A preset's [west, south, east, north]. */
export function presetBbox(p: AreaPreset): [number, number, number, number] {
    const v = presetVertices(p), lngs = v.map(x => x[0]), lats = v.map(x => x[1])
    return [Math.min(...lngs), Math.min(...lats), Math.max(...lngs), Math.max(...lats)]
}

/** The circle enclosing a preset: its box's centre, out to its farthest vertex. */
export function presetCircle(p: AreaPreset): { lat: number, lng: number, radiusKm: number } {
    const [w, s, e, n] = presetBbox(p)
    const lng = (w + e) / 2, lat = (s + n) / 2
    const far = Math.max(...presetVertices(p).map(([x, y]) => haversineM(lat, lng, y, x))) / 1000
    return { lat, lng, radiusKm: Math.ceil(far * 10 + 1) / 10 }
}
