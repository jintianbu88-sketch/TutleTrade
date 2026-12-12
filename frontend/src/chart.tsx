import { useEffect, useRef } from 'react'
import { init, use } from 'echarts/core'
import { CandlestickChart, BarChart, LineChart, ScatterChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, AxisPointerComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { shanghaiDay } from './lifecycle-format'
import type { Execution, StopHistory } from './lifecycle-types'
import type { Bar } from './types'

use([CandlestickChart, BarChart, LineChart, ScatterChart, LineChart, ScatterChart, GridComponent, TooltipComponent, AxisPointerComponent, CanvasRenderer])

export default function DailyChart({ bars, executions, stops }: { bars: Bar[]; executions?: Execution[]; stops?: StopHistory[] }) {
  const container = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!container.current) return
    const chart = init(container.current)
    const data = bars.slice(-60)
    const dates = data.map(bar => bar.day)
    const actual = (executions ?? []).filter(item => item.status === 'BOOKED' && dates.includes(item.trade_date))
    const stopPath = data.map(bar => {
      const active = stops?.filter(stop => shanghaiDay(stop.effective_at) <= bar.day).at(-1)
      return active ? Number(active.new_stop) : null
    })
    chart.setOption({
      animation: false,
      axisPointer: { link: [{ xAxisIndex: 'all' }] },
      tooltip: { trigger: 'axis', axisPointer: { type: 'cross' }, confine: true },
      grid: [{ left: 55, right: 20, top: 15, height: '65%' }, { left: 55, right: 20, top: '76%', height: '15%' }],
      xAxis: [
        { type: 'category', data: dates, axisLabel: { show: false }, axisTick: { show: false } },
        { type: 'category', gridIndex: 1, data: dates, axisLabel: { color: '#65748b', hideOverlap: true, formatter: (value: string) => value.slice(5) }, axisTick: { show: false } },
      ],
      yAxis: [
        { scale: true, splitLine: { lineStyle: { color: '#edf1f6' } }, axisLabel: { color: '#65748b' } },
        { gridIndex: 1, splitNumber: 1, axisLabel: { show: false }, splitLine: { show: false } },
      ],
      series: [
        { type: 'candlestick', name: '开 / 收 / 低 / 高',
          data: data.map(bar => [bar.open, bar.close, bar.low, bar.high].map(Number)),
          itemStyle: { color: '#cc3545', borderColor: '#cc3545', color0: '#16815f', borderColor0: '#16815f' } },
        ...(stops ? [{ type: 'line', name: '生效止损', data: stopPath, step: 'end', showSymbol: false,
          lineStyle: { width: 1.4, type: 'dashed', color: '#c17b17' } }] : []),
        ...(['BUY', 'SELL'] as const).map(side => ({
          type: 'scatter', name: side === 'BUY' ? '实际买入' : '实际卖出', symbol: 'triangle',
          symbolRotate: side === 'BUY' ? 0 : 180, symbolSize: 11,
          itemStyle: { color: side === 'BUY' ? '#cc3545' : '#16815f' },
          data: actual.filter(item => item.side === side).map(item => [item.trade_date, Number(item.price)]),
        })),
        { type: 'bar', name: '成交量（股）', xAxisIndex: 1, yAxisIndex: 1,
          data: data.map(bar => ({ value: bar.volume == null ? null : Number(bar.volume),
            itemStyle: { color: Number(bar.close) >= Number(bar.open) ? '#e59aa1' : '#75b5a0' } })) },
      ],
    })
    const resize = new ResizeObserver(() => chart.resize())
    resize.observe(container.current)
    return () => { resize.disconnect(); chart.dispose() }
  }, [bars, executions, stops])
  return <div ref={container} className="daily-chart" role="img" aria-label="最近六十个交易日的日线蜡烛图及成交量" />
}
