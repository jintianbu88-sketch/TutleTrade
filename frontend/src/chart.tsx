import { useEffect, useRef } from 'react'
import { init, use } from 'echarts/core'
import { CandlestickChart, BarChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, AxisPointerComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { Bar } from './types'

use([CandlestickChart, BarChart, GridComponent, TooltipComponent, AxisPointerComponent, CanvasRenderer])

export default function DailyChart({ bars }: { bars: Bar[] }) {
  const container = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!container.current) return
    const chart = init(container.current)
    const data = bars.slice(-60)
    const dates = data.map(bar => bar.day.slice(5))
    chart.setOption({
      animation: false,
      axisPointer: { link: [{ xAxisIndex: 'all' }] },
      tooltip: { trigger: 'axis', axisPointer: { type: 'cross' }, confine: true },
      grid: [{ left: 55, right: 20, top: 15, height: '65%' }, { left: 55, right: 20, top: '76%', height: '15%' }],
      xAxis: [
        { type: 'category', data: dates, axisLabel: { show: false }, axisTick: { show: false } },
        { type: 'category', gridIndex: 1, data: dates, axisLabel: { color: '#65748b', hideOverlap: true }, axisTick: { show: false } },
      ],
      yAxis: [
        { scale: true, splitLine: { lineStyle: { color: '#edf1f6' } }, axisLabel: { color: '#65748b' } },
        { gridIndex: 1, splitNumber: 1, axisLabel: { show: false }, splitLine: { show: false } },
      ],
      series: [
        { type: 'candlestick', name: '开 / 收 / 低 / 高',
          data: data.map(bar => [bar.open, bar.close, bar.low, bar.high].map(Number)),
          itemStyle: { color: '#cc3545', borderColor: '#cc3545', color0: '#16815f', borderColor0: '#16815f' } },
        { type: 'bar', name: '成交量（股）', xAxisIndex: 1, yAxisIndex: 1,
          data: data.map(bar => ({ value: bar.volume == null ? null : Number(bar.volume),
            itemStyle: { color: Number(bar.close) >= Number(bar.open) ? '#e59aa1' : '#75b5a0' } })) },
      ],
    })
    const resize = new ResizeObserver(() => chart.resize())
    resize.observe(container.current)
    return () => { resize.disconnect(); chart.dispose() }
  }, [bars])
  return <div ref={container} className="daily-chart" role="img" aria-label="最近六十个交易日的日线蜡烛图及成交量" />
}
