/**
 * Model − observation over a depth x time (or depth x profile) grid, shared by
 * the Comparison pane's profiler sections and glider/Argo sections: the
 * difference colour scale and the agreement statistics.
 */
import { chart as palette } from '@/config/palette'
import { hexToRgb } from '~~/composables/useFieldColorRamp'

/** One depth row's mean model − observation and its spread. */
export type BiasRow = { depth: number, mean: number, sd: number }

export type ResidualStats = { n: number, bias: number, rmse: number, r: number, rows: BiasRow[] }

type Grid = (number | null | undefined)[][]

// Rows with a handful of matched cells would wiggle on noise alone.
const MIN_ROW_CELLS = 3

/**
 * Bias, RMSE, r and n over every cell where both grids ([row][column]) have a
 * value, plus the bias per depth row; `cols` limits it to those columns.
 * Null when no cell matches.
 */
export function residualStats(depths: number[], model: Grid, obs: Grid, cols?: number[]): ResidualStats | null {
    let n = 0, sd = 0, sdd = 0, so = 0, sm = 0, soo = 0, smm = 0, som = 0
    const rows: BiasRow[] = []
    depths.forEach((depth, r) => {
        const mRow = model[r] ?? [], oRow = obs[r] ?? []
        let rn = 0, rs = 0, rss = 0
        for (const c of cols ?? mRow.keys()) {
            const m = mRow[c], o = oRow[c]
            if (m == null || o == null) continue
            const d = m - o
            rn++; rs += d; rss += d * d
            so += o; sm += m; soo += o * o; smm += m * m; som += o * m
        }
        n += rn; sd += rs; sdd += rss
        if (rn >= MIN_ROW_CELLS) rows.push({ depth, mean: rs / rn, sd: Math.sqrt(Math.max(0, rss / rn - (rs / rn) ** 2)) })
    })
    if (!n) return null
    const cov = som / n - (so / n) * (sm / n)
    const r = cov / Math.sqrt((soo / n - (so / n) ** 2) * (smm / n - (sm / n) ** 2))
    return { n, bias: sd / n, rmse: Math.sqrt(sdd / n), r: Number.isFinite(r) ? r : NaN, rows }
}

/** ± the difference scale's reach: the 95th percentile of |value|, rounded up to one significant figure; 1 when empty. */
export function residualReach(diffs: Grid): number {
    const abs = diffs.flat().filter((v): v is number => v != null).map(Math.abs).sort((a, b) => a - b)
    const p95 = abs[Math.floor(abs.length * 0.95)] ?? 0
    if (!(p95 > 0)) return 1
    const mag = 10 ** Math.floor(Math.log10(p95))
    return Math.ceil(p95 / mag) * mag
}

const RAMP = palette.residualRamp.map(hexToRgb)

/** Difference -> [r, g, b] on `palette.residualRamp`, from −reach to +reach. */
export function residualRgb(reach: number): (v: number) => number[] {
    return (v) => {
        const t = Math.max(0, Math.min(1, (v + reach) / (2 * reach))) * (RAMP.length - 1)
        const i = Math.min(Math.floor(t), RAMP.length - 2), f = t - i
        return RAMP[i]!.map((a, k) => a + (RAMP[i + 1]![k]! - a) * f)
    }
}

/** The ramp as a CSS gradient, for its legend. */
export const RESIDUAL_RAMP_CSS = `linear-gradient(to right, ${palette.residualRamp.join(', ')})`
