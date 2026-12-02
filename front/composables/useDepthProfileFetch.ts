import axios from 'axios';
import { useRuntimeConfig } from '#app';
import type { BinMode } from './useTimeDepthWindow';
import { createRequestCache } from './useRequestCache';
import { useVariableRegistry } from './useVariableRegistry';

export type DepthProfileResponse = {
    time: string[];               // ISO bin-start strings at the requested resolution, ascending
    depths: number[];             // model depth levels (metres), ascending
    model: (number | null)[][];   // [depth][time]
    // [depth][time] — null where no cast landed in that bin; the whole grid is
    // null when no sensorId was requested (model-only callers).
    sensor: (number | null)[][] | null;
    bottom?: (number | null)[];   // [time] — the layer just above the seabed at this cell
    // How far this grid cell's record reaches in the table the requested
    // resolution reads — hourly and daily are different tables, ~two decades
    // apart, so paging bounds can't be derived client-side. Either end is null
    // when the cell has no rows at all.
    coverage?: { from: string | null; to: string | null };
    // The model cell that actually answered, and how far it sits from the
    // requested point. A click near the edge of the domain snaps several km
    // without failing, and nothing else in the response says so.
    grid?: { lat: number; lon: number; distanceKm: number };
};

/**
 * The structured half of the API's 400 for a coordinate with no model cell
 * within range (SERVER.py's `_outside_domain_response`). Clicking a deep-ocean
 * mooring outside the SalishSeaCast domain is a normal thing to do, so callers
 * check for this shape and show it as an informational state — "sensor data
 * only" — rather than the red error alert every other failure gets.
 */
export type OutsideDomainError = {
    code: 'outside_model_domain';
    message: string;
    distanceKm: number;
    maxDistanceKm: number;
    requested: { lat: number; lon: number };
    nearest: { lat: number; lon: number } | null;
};

/** Returns the out-of-domain payload if `err` is that 400, else null. */
export function asOutsideDomainError(err: any): OutsideDomainError | null {
    const e = err?.response?.data?.error;
    return e?.code === 'outside_model_domain' ? (e as OutsideDomainError) : null;
}

/**
 * Parse a `coverage` bound. The backend emits `datetime.isoformat()`, which
 * yields a bare date ("2007-01-01") for the daily table's Date column and a
 * full timestamp for the hourly table's DateTime — neither carrying a zone.
 * Both are UTC, so normalise before letting Date parse them: appending "Z" to
 * a bare date produces an invalid Date rather than midnight UTC.
 */
export function parseCoverageBound(value: string | null | undefined): Date | null {
    if (!value) return null;
    const iso = value.includes('T') ? value : `${value}T00:00:00`;
    const d = new Date(iso.endsWith('Z') ? iso : `${iso}Z`);
    return Number.isNaN(d.getTime()) ? null : d;
}

export type DepthProfileFetchParams = {
    source: string;
    var: string;
    lat: number;
    lon: number;
    fromDate: string;  // ISO-8601
    toDate: string;    // ISO-8601
    binMode: BinMode;
    /** Omit for a model-only grid. */
    sensorId?: string;
};

// Split by staleness profile, mirroring the backend's `depthProfile` handler
// (api/modules/response_cache.py): a sensorId pulls in profiler casts that
// can be revised outside the SSC sync path, so it gets the short sensor TTL;
// model-only grids get the longer one.
const modelCache = createRequestCache<DepthProfileResponse>(1_200_000);
const sensorCache = createRequestCache<DepthProfileResponse>(60_000);

/**
 * POSTs to /depthProfile — the model's time-depth grid at the cell nearest
 * (lat, lon) for one bounded window, plus (when `sensorId` is given) that
 * profiler's raw casts binned onto the same grid.
 */
export async function fetchDepthProfile(params: DepthProfileFetchParams): Promise<DepthProfileResponse> {
    const config = useRuntimeConfig();
    const apiBaseUrl = config.public.apiBaseUrl;

    const body: Record<string, unknown> = {
        source: params.source,
        var: params.var,
        lat: params.lat,
        lon: params.lon,
        fromDate: params.fromDate,
        toDate: params.toDate,
        binMode: params.binMode,
    };
    if (params.sensorId) body.sensorId = params.sensorId;

    const cache = params.sensorId ? sensorCache : modelCache;
    const key = JSON.stringify(body);
    const raw = await cache.fetch(key, async () => {
        const response = await axios.post(`${apiBaseUrl}/depthProfile`, body);
        return response.data;
    });

    // Cached grid is canonical (keyed only by request params, not by unit) —
    // build fresh [depth][time] arrays converted to the current display unit
    // rather than mutating the cached grid in place.
    const { toDisplayValue } = useVariableRegistry();
    const convertGrid = (grid: (number | null)[][] | null) =>
        grid ? grid.map((row) => row.map((v) => toDisplayValue(params.var, v))) : grid;
    return { ...raw, model: convertGrid(raw.model), sensor: convertGrid(raw.sensor) };
}

/**
 * How many depth levels, from the top, a time-depth panel needs to show: down to
 * the deepest row holding a value in any of `grids` (rows are depth levels).
 * Panels scale their depth axis to the last level they're given, so passing the
 * variable's full level list squeezes a 30 m water column into the top strip of
 * a 0–442 m axis. Falls back to `fallback` while nothing has loaded.
 */
export function dataDepthCount(fallback: number, ...grids: ((number | null)[][] | null | undefined)[]): number {
    let deepest = -1;
    for (const g of grids) {
        g?.forEach((row, i) => { if (i > deepest && row?.some(v => v != null)) deepest = i; });
    }
    return deepest < 0 ? fallback : deepest + 1;
}
