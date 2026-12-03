import axios from 'axios';
import { useRuntimeConfig } from '#app';
import { createRequestCache } from './useRequestCache';
import { useVariableRegistry } from './useVariableRegistry';
import { useMainStore } from '@/stores/main';

export type SeriesPoint = { time: string; value: number | null };

export type AnalysisLocation =
    | { lat: number; lon: number }
    | { polygon: [number, number][] }
    | { sensorId: string };

// No `stat`: SalishSeaCast_daily stores daily means only (the API rejects min/max).
export type AnalysisFetchParams = {
    variable: string;
    depth: number;
    location: AnalysisLocation;
    yearRange: [number, number];
    /** Model source; the map's selected one when omitted. */
    source?: string;
};

// Matches the backend's `_model_cache` TTL (api/modules/response_cache.py) —
// one TTL regardless of whether `location` is a point or a sensorId, same as
// the backend's `analysis/timeseries` handler.
const cache = createRequestCache<SeriesPoint[]>(1_200_000);

/** POSTs to /analysis/timeseries and returns the raw daily series (no aggregation beyond what the API already does). */
export async function fetchAnalysisSeries(params: AnalysisFetchParams): Promise<SeriesPoint[]> {
    const config = useRuntimeConfig();
    const apiBaseUrl = config.public.apiBaseUrl;

    const source = params.source ?? useMainStore().selected_variable.source;
    const body = {
        source,
        depth: params.depth,
        primaryMetric: { variable: params.variable, stat: 'mean' },
        temporal: { yearRange: params.yearRange },
        ...params.location,
    };

    const key = JSON.stringify({ ...params, source });
    const raw = await cache.fetch(key, async () => {
        const response = await axios.post(`${apiBaseUrl}/analysis/timeseries`, body);
        return response.data?.data || [];
    });

    // Cached series is canonical (keyed only by request params, not by unit) —
    // map to a fresh array converted to the current display unit rather than
    // mutating the cached series in place. This also covers every Analysis
    // tab's *secondary*-variable fetch, since each just calls this again with
    // that variable's id.
    const { toDisplayValue } = useVariableRegistry();
    return raw.map((pt: SeriesPoint) => ({ ...pt, value: toDisplayValue(params.variable, pt.value) }));
}
