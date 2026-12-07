import { chart } from '@/config/palette';

// Live vs historic is filled vs hollow (utils/mapMarkers.ts), not colour.
export const REALTIME_THRESHOLD_MS = 14 * 24 * 60 * 60 * 1000; // 14 days


export function sensorIsRealtime(sensor: { latest_data_at: string | null }): boolean {
    return !!sensor.latest_data_at && (Date.now() - new Date(sensor.latest_data_at).getTime()) < REALTIME_THRESHOLD_MS;
}

/** Status dot for a sensor: filled blue when live, hollow blue when historic, grey when inactive. */
export function sensorStatusIcon(sensor: { active: boolean; latest_data_at: string | null }): { name: string; color: string } {
    if (!sensor.active) return { name: 'i-mdi-circle', color: '#888888' };
    return { name: sensorIsRealtime(sensor) ? 'i-mdi-circle' : 'i-mdi-circle-outline', color: chart.sensor };
}
