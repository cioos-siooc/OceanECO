// The model sources `/variables` offers (SalishSeaCast, LiveOcean) and what
// each can do, read off their per-variable entries. Components ask here
// (`hasCapability`, `isForecast`, `sourceLabel`) instead of comparing names.

import { computed } from 'vue';
import { useMainStore, type VariableMeta } from '@/stores/main';

export type Capability = 'climatology' | 'trend';

export function useModelSource() {
    const mainStore = useMainStore();

    /** One entry per source, in `/variables` order. */
    const sources = computed<VariableMeta[]>(() => {
        const seen = new Map<string, VariableMeta>();
        for (const v of mainStore.variables) if (!seen.has(v.source)) seen.set(v.source, v);
        return [...seen.values()];
    });

    const meta = (source?: string | null) =>
        sources.value.find(s => s.source === (source ?? mainStore.selected_variable.source)) ?? null;

    /** Display name, e.g. "LiveOcean"; the selected source by default. */
    function sourceLabel(source?: string | null): string {
        const m = meta(source);
        return m?.sourceLabel ?? m?.source ?? source ?? mainStore.selected_variable.source;
    }

    /** Unknown sources (and SalishSeaCast) default to capable. */
    function hasCapability(capability: Capability, source?: string | null): boolean {
        return meta(source)?.capabilities?.[capability] ?? true;
    }

    /** True when `t` (epoch ms) lies in a forecast model's future. */
    function isForecast(t: number | null | undefined, source?: string | null): boolean {
        return !!(meta(source)?.forecast && t != null && t > Date.now());
    }

    /** Hours between the source's outputs. */
    const stepHours = (source?: string | null) => meta(source)?.stepHours ?? 1;

    /** [west, south, east, north] covering every source, for coordinate entry. */
    const unionBounds = computed<[number, number, number, number] | null>(() => {
        const b = sources.value.map(s => s.bounds);
        if (!b.length) return null;
        return [Math.min(...b.map(x => x[0])), Math.min(...b.map(x => x[1])), Math.max(...b.map(x => x[2])), Math.max(...b.map(x => x[3]))];
    });

    return { sources, sourceLabel, hasCapability, isForecast, stepHours, unionBounds };
}
