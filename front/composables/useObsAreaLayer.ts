import type mapboxgl from 'mapbox-gl'
import { chart } from '@/config/palette'
import { haversineM } from '@/utils/sensorMerge'
import { areaPreset, presetVertices } from '@/config/areaPresets'

/**
 * The Area tab's circles on the map: each drawn by pressing at the centre and
 * dragging out the radius (a plain click gives DEFAULT_RADIUS_KM), or picked
 * as a named area (`preset`, drawn as its outline), then shown as a dashed
 * ring lettered A, B, C while the tab is open. Drawing is armed
 * only on request (`arm(true, index)`, into that slot), so with circles in
 * place the map pans as usual, except that a circle's centre dot drags it
 * and its ring drags its radius.
 */
const SOURCE = 'obs-area'
const FILL = 'obs-area-fill'
const LINE = 'obs-area-line'
const CENTRE = 'obs-area-centre'
const LABEL = 'obs-area-label'
export const AREA_LETTERS = ['A', 'B', 'C']
const DEFAULT_RADIUS_KM = 5
const EARTH_KM = 6371

export interface AreaCircle { lat: number, lng: number, radiusKm: number, preset?: string }

/** A geodesic circle as a closed ring of `steps` vertices. */
export function circleRing(c: AreaCircle, steps = 96): [number, number][] {
    const φ1 = c.lat * Math.PI / 180, λ1 = c.lng * Math.PI / 180, δ = c.radiusKm / EARTH_KM
    const ring: [number, number][] = []
    for (let i = 0; i <= steps; i++) {
        const θ = (i / steps) * 2 * Math.PI
        const φ2 = Math.asin(Math.sin(φ1) * Math.cos(δ) + Math.cos(φ1) * Math.sin(δ) * Math.cos(θ))
        const λ2 = λ1 + Math.atan2(Math.sin(θ) * Math.sin(δ) * Math.cos(φ1), Math.cos(δ) - Math.sin(φ1) * Math.sin(φ2))
        ring.push([λ2 * 180 / Math.PI, φ2 * 180 / Math.PI])
    }
    return ring
}

/** An area's outline as a closed ring: its circle, or a named area's largest part's outline. */
export function areaRing(c: AreaCircle, steps = 96): [number, number][] {
    // shortcut: the 3D volume walls one ring, so a many-part protected area shows only its largest part there.
    const outlines = areaPreset(c.preset)?.shape.map(poly => poly[0]!)
    return outlines ? outlines.reduce((a, b) => (b.length > a.length ? b : a)) : circleRing(c, steps)
}

function data(circles: AreaCircle[]): GeoJSON.FeatureCollection {
    return {
        type: 'FeatureCollection',
        features: circles.flatMap((c, i): GeoJSON.Feature[] => {
            const preset = areaPreset(c.preset)
            const ring = preset ? null : circleRing(c)
            // The letter sits on the outline's northernmost point, clear of the centre.
            const north = (ring ?? presetVertices(preset!)).reduce((a, b) => (b[1] > a[1] ? b : a))
            return [
                // `ring`/`centre` hold the circle's index, for dragging it (named areas have neither).
                { type: 'Feature', properties: ring ? { ring: i } : {}, geometry: ring ? { type: 'Polygon', coordinates: [ring] } : { type: 'MultiPolygon', coordinates: preset!.shape } },
                // A named area's box centre can be on land, so only a circle marks it.
                ...(c.preset ? [] : [{ type: 'Feature', properties: { centre: i }, geometry: { type: 'Point', coordinates: [c.lng, c.lat] } } as GeoJSON.Feature]),
                { type: 'Feature', properties: { label: circles.length > 1 ? AREA_LETTERS[i] : '' }, geometry: { type: 'Point', coordinates: north } },
            ]
        }),
    }
}

export function useObsAreaLayer(map: mapboxgl.Map, onDrawn: (c: AreaCircle, index: number) => void) {
    let armed = false
    let target = 0
    let shown: AreaCircle[] = []
    let start: { lat: number, lng: number } | null = null
    /** A circle being moved (by its centre) or resized (by its ring). */
    let edit: { index: number, mode: 'move' | 'resize' } | null = null
    let hoverCursor = false
    /** The circles with the one being drawn in its slot. */
    const withPreview = (c: AreaCircle) => { const out = [...shown]; out[target] = c; return out }
    function render(circles: AreaCircle[]) {
        shown = circles
        draw(circles)
    }
    function draw(circles: AreaCircle[]) {
        const src = map.getSource(SOURCE) as mapboxgl.GeoJSONSource | undefined
        if (src) { src.setData(data(circles)); return }
        if (!map.isStyleLoaded()) return
        map.addSource(SOURCE, { type: 'geojson', data: data(circles) })
        map.addLayer({ id: FILL, type: 'fill', source: SOURCE, filter: ['!=', ['geometry-type'], 'Point'],
            paint: { 'fill-color': chart.accent, 'fill-opacity': 0.06 } })
        map.addLayer({ id: LINE, type: 'line', source: SOURCE, filter: ['!=', ['geometry-type'], 'Point'],
            paint: { 'line-color': chart.accent, 'line-width': 1.6, 'line-dasharray': [3, 2] } })
        map.addLayer({ id: CENTRE, type: 'circle', source: SOURCE, filter: ['==', ['geometry-type'], 'Point'],
            paint: { 'circle-radius': ['case', ['has', 'centre'], 4, 3], 'circle-color': chart.accent, 'circle-stroke-width': 1, 'circle-stroke-color': '#13161a' } })
        map.addLayer({ id: LABEL, type: 'symbol', source: SOURCE, filter: ['has', 'label'],
            layout: { 'text-field': ['get', 'label'], 'text-size': 13, 'text-anchor': 'bottom', 'text-offset': [0, -0.2], 'text-allow-overlap': true },
            paint: { 'text-color': chart.accent, 'text-halo-color': '#13161a', 'text-halo-width': 1.5 } })
    }

    function arm(on: boolean, index = shown.length) {
        armed = on
        target = index
        map.getCanvas().style.cursor = on ? 'crosshair' : ''
    }

    const radiusTo = (e: mapboxgl.MapMouseEvent | mapboxgl.MapTouchEvent) =>
        haversineM(start!.lat, start!.lng, e.lngLat.lat, e.lngLat.lng) / 1000

    /** The circle handle under the pointer: a centre dot before a ring, within a few pixels. */
    function handleAt(e: mapboxgl.MapMouseEvent | mapboxgl.MapTouchEvent): typeof edit {
        if (!shown.length || !map.getLayer(CENTRE)) return null
        const { x, y } = e.point, pad = 7
        const hits = map.queryRenderedFeatures([[x - pad, y - pad], [x + pad, y + pad]], { layers: [CENTRE, LINE] })
        const centre = hits.find(f => f.properties?.centre != null)
        if (centre) return { index: centre.properties!.centre, mode: 'move' }
        const ring = hits.find(f => f.properties?.ring != null)
        return ring ? { index: ring.properties!.ring, mode: 'resize' } : null
    }
    /** Circle `edit.index` as dragged to the pointer. */
    function edited(e: mapboxgl.MapMouseEvent | mapboxgl.MapTouchEvent): AreaCircle {
        const c = shown[edit!.index]!
        return edit!.mode === 'move'
            ? { ...c, lat: e.lngLat.lat, lng: e.lngLat.lng }
            : { ...c, radiusKm: Math.max(0.1, haversineM(c.lat, c.lng, e.lngLat.lat, e.lngLat.lng) / 1000) }
    }

    function onDown(e: mapboxgl.MapMouseEvent | mapboxgl.MapTouchEvent) {
        if ('originalEvent' in e && e.originalEvent instanceof MouseEvent && e.originalEvent.button !== 0) return
        if (!armed) {
            edit = handleAt(e)
            if (!edit) return
            target = edit.index
        }
        e.preventDefault()
        map.dragPan.disable()
        if (armed) {
            start = { lat: e.lngLat.lat, lng: e.lngLat.lng }
            draw(withPreview({ ...start, radiusKm: 0.01 }))
        }
    }
    function onMove(e: mapboxgl.MapMouseEvent | mapboxgl.MapTouchEvent) {
        if (start) { draw(withPreview({ ...start, radiusKm: radiusTo(e) })); return }
        if (edit) { draw(withPreview(edited(e))); return }
        if (armed) return
        // Show what a press would do here, and give the cursor back when it leaves.
        const h = handleAt(e)
        if (h || hoverCursor) map.getCanvas().style.cursor = h ? (h.mode === 'move' ? 'move' : 'ew-resize') : ''
        hoverCursor = !!h
    }
    function onUp(e: mapboxgl.MapMouseEvent | mapboxgl.MapTouchEvent) {
        if (edit) {
            const c = edited(e), index = edit.index
            edit = null
            map.dragPan.enable()
            draw(withPreview(c))
            onDrawn(c, index)
            return
        }
        if (!start) return
        const r = radiusTo(e)
        // A click without a drag (under ~100 m on the ground) places the default circle.
        const c = { ...start, radiusKm: r < 0.1 ? DEFAULT_RADIUS_KM : r }
        start = null
        map.dragPan.enable()
        // Before arm(false), which resets `target` to the end and would preview a redraw as a new circle.
        draw(withPreview(c))
        const index = target
        arm(false)
        onDrawn(c, index)
    }

    map.on('mousedown', onDown)
    map.on('mousemove', onMove)
    map.on('mouseup', onUp)
    map.on('touchstart', onDown)
    map.on('touchmove', onMove)
    map.on('touchend', onUp)

    return {
        arm,
        render,
    }
}
