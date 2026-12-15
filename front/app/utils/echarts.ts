// The parts of ECharts this app draws with; importing the full 'echarts' bundles every chart type.
// A chart or component missing here renders nothing and logs "[ECharts] ... not imported" in dev — add it below.
import { use } from 'echarts/core'
import { LineChart, ScatterChart, CustomChart, HeatmapChart } from 'echarts/charts'
import {
  GridComponent, TooltipComponent, LegendComponent, DataZoomComponent, TitleComponent, ToolboxComponent,
  GraphicComponent, MarkLineComponent, MarkAreaComponent, BrushComponent, VisualMapComponent,
} from 'echarts/components'
import { CanvasRenderer, SVGRenderer } from 'echarts/renderers'
import type { ECharts } from 'echarts/core'
import { fmtDepth } from './format'
import { LegacyGridContainLabel } from 'echarts/features'

use([
  LineChart, ScatterChart, CustomChart, HeatmapChart,
  GridComponent, TooltipComponent, LegendComponent, DataZoomComponent, TitleComponent, ToolboxComponent,
  GraphicComponent, MarkLineComponent, MarkAreaComponent, BrushComponent, VisualMapComponent,
  CanvasRenderer, SVGRenderer, LegacyGridContainLabel,
])

export * from 'echarts/core'
export type { EChartsOption, SeriesOption } from 'echarts'

/**
 * Tooltip for a depth profile (x value, y depth), snapping to the depth under the cursor.
 * ECharts' axis trigger on a value axis keeps only the series nearest the cursor, so this
 * reads every series the legend shows at that depth itself: lines drawn without symbols
 * then still read on hover. A series' depth is added when its nearest point sits elsewhere.
 */
export function profileTooltip(getChart: () => ECharts | null, fmt: (value: number) => string) {
  return {
    trigger: 'axis' as const,
    axisPointer: { type: 'cross' as const, axis: 'y' as const },
    // Long rows (pinned profiles) outgrow the narrow drawer, which would clip the box.
    appendTo: 'body',
    formatter: (params: unknown) => {
      const depth = (params as { axisValue?: number }[])?.[0]?.axisValue
      const opt = getChart()?.getOption() as { series?: any[], legend?: { selected?: Record<string, boolean> }[] } | undefined
      if (depth == null || !opt) return ''
      const shown = opt.legend?.[0]?.selected ?? {}
      const rows = (opt.series ?? []).flatMap((s) => {
        if (shown[s.name] === false) return []
        let best: [number, number] | null = null
        for (const p of (s.data ?? []) as [number, number][]) {
          if (Number.isFinite(p?.[0]) && (!best || Math.abs(p[1] - depth) < Math.abs(best[1] - depth))) best = p
        }
        if (!best) return []
        const at = best[1] === depth ? '' : ` (${fmtDepth(best[1])})`
        return [`<span style="color:${s.itemStyle?.color ?? s.lineStyle?.color}">●</span> ${s.name}: ${fmt(best[0])}${at}`]
      })
      return [`Depth: ${fmtDepth(depth)}`, ...rows].join('<br/>')
    },
  }
}

/** A narrow slider on a profile's depth axis, as the timeseries has on time; the value axis refits. */
export function profileDepthZoom() {
  return [{ type: 'slider' as const, yAxisIndex: 0, width: 14, right: 6, filterMode: 'filter' as const, showDetail: false }]
}
