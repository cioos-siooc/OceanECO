/**
 * App-wide domain constants.
 *
 * These describe fixed properties of *what this app is* — a Salish Sea /
 * BC-coast dashboard — as opposed to per-environment settings, which belong
 * in `runtimeConfig` (see `nuxt.config.ts`: API base URL, Mapbox token,
 * Umami website ID). Rule of thumb: if it changes between dev and prod it is
 * runtime config; if changing it would mean the app covers a different
 * place, it belongs here.
 */

/**
 * The single timezone the UI displays in.
 *
 * Everything in ClickHouse is stored UTC; everything the user reads is local
 * BC time. This constant marks that boundary — conversion happens at the
 * chart-render and API-query edges (see `TimeseriesChart.vue` and
 * `useSunCalc.ts`), never in between. Date *pickers* deliberately do not use
 * it: a calendar day is a Y/M/D triple with no instant attached.
 */
export const APP_TIMEZONE = 'America/Vancouver'

/** Initial map extent — the SalishSeaCast model domain, [[W, S], [E, N]]. */
export const MAP_BOUNDS: [[number, number], [number, number]] = [
  [-126.4, 46.85],
  [-121.3, 51.1],
]

/** Zoom floor/ceiling: below 5 the domain is a speck, above 14 the model grid is coarser than the view. */
export const MAP_MIN_ZOOM = 5
export const MAP_MAX_ZOOM = 14

/** Mapbox style for the basemap. */
export const MAP_STYLE = 'mapbox://styles/taimazb/csy7yoowhcwem0m1wqsfbo5lt?optimize=true&fresh=true'

/**
 * Runtime paint overrides for the basemap, keyed by style layer id, so it
 * matches the app's surfaces without editing the shared Mapbox Studio style.
 * Water outside the model domain reads as darker than land, with enough of a
 * step that the coastline holds; the model raster draws on top of both. Ids
 * that a style doesn't have are skipped.
 */
export const BASEMAP_PAINT: Record<string, Record<string, string>> = {
  'water copy': { 'fill-color': '#0f1a24' },
  'landcover copy': { 'fill-color': '#2a2f36' },
  'country-boundaries': { 'fill-color': '#2a2f36' },
  'land-world': { 'fill-color': '#2a2f36' },
}

/**
 * Basemap source-layers hidden at runtime: roads (lines, fills, shields and
 * labels). Borders and place names stay.
 */
export const BASEMAP_HIDDEN_SOURCE_LAYERS = ['road', 'motorway_junction']

/** Fills hidden while satellite imagery is on, so the imagery shows through. */
export const BASEMAP_FILLS = Object.keys(BASEMAP_PAINT)
