import { useEffect, useRef } from 'react'
import { init, use } from 'echarts/core'
import { BarChart, BoxplotChart, LineChart } from 'echarts/charts'
import { GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

use([BarChart, BoxplotChart, LineChart, GridComponent, LegendComponent, TooltipComponent, CanvasRenderer])

export type Series = { name: string; values: (number | null | number[])[]; kind?: 'line' | 'bar' | 'boxplot'; color?: string }

export default function ResearchChart({ dates, series, title }: { dates: string[]; series: Series[]; title: string }) {
  const element = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!element.current) return
    const chart = init(element.current)
    chart.setOption({
      color: ['#1658d4', '#198577', '#be6432', '#7f52b5', '#6a7c94'],
      tooltip: { trigger: 'axis', confine: true },
      legend: { top: 0 },
      grid: { left: 14, right: 16, top: 37, bottom: 16, containLabel: true },
      xAxis: { type: 'category', data: dates, axisLabel: { hideOverlap: true, color: '#62738a' }, axisTick: { show: false } },
      yAxis: { type: 'value', scale: true, splitLine: { lineStyle: { color: '#e8edf5' } }, axisLabel: { color: '#62738a' } },
      series: series.map(item => ({ name: item.name, data: item.values, type: item.kind ?? 'line',
        showSymbol: false, connectNulls: false, barMaxWidth: 38, itemStyle: item.color ? { color: item.color } : undefined })),
      animation: false,
    })
    const resize = new ResizeObserver(() => chart.resize())
    resize.observe(element.current)
    return () => { resize.disconnect(); chart.dispose() }
  }, [dates, series])
  return <div className="research-chart" role="img" aria-label={title} ref={element} />
}
