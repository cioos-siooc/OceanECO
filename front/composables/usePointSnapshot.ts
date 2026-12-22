import axios from 'axios';
import { useRuntimeConfig } from '#app';
import { createRequestCache } from './useRequestCache';

export type PointSnapshot = {
    dt: string;
    binMode: 'hourly' | 'daily' | 'monthly';
    model: {
        depth: number | null;
        grid: { lat: number; lon: number; distanceKm: number };
        /** The bin's value per variable; null when the bin has none. */
        values: Record<string, number | null>;
    } | null;
    /** Set when the point is outside the model domain (same payload as the 400s elsewhere). */
    modelError: { code: string; message: string; distanceKm: number } | null;
    sensor: {
        id: string;
        depth: number | null;
        /** Mean of the sensor's readings in the bin; null when it has none. */
        variables: Record<string, number | null>;
    } | null;
};

export type PointSnapshotParams = {
    /** Model source, e.g. 'SalishSeaCast'. */
    source: string;
    lat: number;
    lon: number;
    /** The map's model depth. */
    depth: number;
    /** The map tile's dt (mapBinDt): hourly instant, YYYY-MM-DD or YYYY-MM. */
    dt: string;
    sensorId?: string | null;
    sensorDepth?: number | null;
    /** A glider deployment or Argo float in the sensor's place, `dt` being an instant. */
    gliderId?: string | null;
    /** Its (first, last) profile; without it, its latest by `dt`, whose own time comes back as `dt`. */
    profiles?: [number, number] | null;
    /** A ship cast in the sensor's place. */
    castId?: string | null;
    /** Section row height (m) to average the readings over; without it `depth` is kept within the profile. */
    depthSpan?: number | null;
};

// Same TTL as the backend's model cache; playback steps revisit instants.
const cache = createRequestCache<PointSnapshot>(1_200_000);

/**
 * POSTs to /pointSnapshot — every variable at one point: each of the
 * source's model variables at the map's depth, plus the selected sensor's (or
 * glider's, float's or cast's) own variables, each one value for the map's time bin `dt`. Values come back in canonical units.
 */
export async function fetchPointSnapshot(params: PointSnapshotParams, signal?: AbortSignal): Promise<PointSnapshot> {
    const apiBaseUrl = useRuntimeConfig().public.apiBaseUrl;
    const key = JSON.stringify(params);
    return cache.fetch(key, async () => {
        const r = await axios.post(`${apiBaseUrl}/pointSnapshot`, {
            source: params.source,
            lat: params.lat,
            lon: params.lon,
            depth: params.depth,
            dt: params.dt,
            sensorId: params.sensorId ?? null,
            sensorDepth: params.sensorDepth ?? null,
            gliderId: params.gliderId ?? null,
            profiles: params.profiles ?? null,
            castId: params.castId ?? null,
            depthSpan: params.depthSpan ?? null,
        }, { signal });
        return r.data as PointSnapshot;
    });
}
