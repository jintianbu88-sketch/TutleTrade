import { lazy, Suspense, useState } from 'react'
import { Alert, Button, Form, Input, InputNumber, Select } from 'antd'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { request, send } from './api'
import { ExecutionTable } from './executions'
import { fixed, money, shares, time } from './format'
import { eventLabels, tradeLabels } from './lifecycle-format'
import type { AddPreview, Review, RiskEvent, Trade, TradeDetail } from './lifecycle-types'
import { Empty, ErrorNote, Header, Icon, Loading, Panel } from './ui'
import type { Snapshot } from './types'

const DailyChart = lazy(() => import('./chart'))

const stopLabels: Record<string, string> = { INITIAL: '初始止损', TURTLE_ADD: '加仓共同止损', MANUAL: '手动', ATR_TRAIL: 'ATR 移动止损',
  DONCHIAN_10: '唐奇安 10 日', DONCHIAN_20: '唐奇安 20 日', CORPORATE_ACTION: '除权调整' }

export function TradeTable({ items, select, log = false }: { items: Trade[]; select: (id: number) => void; log?: boolean }) {
  if (!items.length) return <Empty>{log ? '暂无符合条件的交易' : '暂无进行中的持仓'}</Empty>
  return <div className="table-wrap"><table className="lifecycle-table"><thead><tr>
    <th>证券 / 交易</th>{log ? <><th>首次入场</th><th>退出时间</th><th>策略</th><th>净盈亏 / R 倍数</th></> :
      <><th>持仓 / 可卖</th><th>平均成本</th><th>最新价格</th><th>浮动盈亏 / R</th><th>止损 / 下一加仓</th><th>成本 / 开放风险</th></>}
    <th>状态</th>
  </tr></thead><tbody>{items.map(item => <tr key={item.id}>
    <td><Button type="link" onClick={() => select(item.id)}>{item.symbol} · #{item.id}</Button></td>
    {log ? <><td>{time(item.opened_at)}</td><td>{time(item.closed_at)}</td><td>{item.strategy || '—'}</td>
      <td>{money(item.net_pnl)} <small>{fixed(item.r_multiple)} R</small></td></> : <>
      <td>{shares(item.quantity)} <small>{shares(item.sellable)} 股可卖</small></td><td>{money(item.average_cost)}</td>
      <td>{money(item.current_price)}<small>{item.market_day || '待估值'}</small></td>
      <td>{money(item.unrealized_pnl)}<small>{fixed(item.current_r)} R</small></td>
      <td>{money(item.stop)}<small>{money(item.next_add)}</small></td>
      <td>{money(item.cost_risk)}<small>{money(item.open_risk)}</small></td></>}
    <td><span className={'state ' + (item.status === 'RECONCILIATION_REQUIRED' ? 'warning' : 'validated')}>{tradeLabels[item.status]}</span></td>
  </tr>)}</tbody></table></div>
}

export function EventTable({ events, acknowledge }: { events: RiskEvent[]; acknowledge?: (id: number) => void }) {
  if (!events.length) return <Empty>暂无风险事件</Empty>
  return <div className="table-wrap"><table className="lifecycle-table"><thead><tr>
    <th>发生时间</th><th>风险事件</th><th>交易</th><th>详情</th><th>状态</th>
  </tr></thead><tbody>{events.map(item => <tr key={item.id}><td>{time(item.recorded_at)}</td>
    <td><span className={'state ' + (item.kind.includes('STOP') || item.kind.includes('EXCEEDED') ? 'block' : 'warning')}>{eventLabels[item.kind] ?? item.kind}</span></td>
    <td>{item.trade_id ? `#${item.trade_id}` : '—'}</td><td>
      {typeof item.detail.reason === 'string' && <span>{item.detail.reason}</span>}
      {typeof item.detail.day === 'string' && <span>交易日 {item.detail.day} </span>}
      {typeof item.detail.penetration === 'string' && <span>穿透 {money(item.detail.penetration)} </span>}
      {item.detail.limit_down_locked === true && <span>一字跌停 </span>}
      {item.detail.t_plus_one_blocked === true && <span>T+1 受限 </span>}
      {typeof item.detail.trigger === 'string' && <span>候选价 {money(item.detail.trigger)} </span>}
      {Array.isArray(item.detail.limits) && <span>{item.detail.limits.join('、')}</span>}
    </td><td>{item.acknowledged_at ? '已确认' : acknowledge ? <Button size="small" onClick={() => acknowledge(item.id)}>确认已阅</Button> : '待处理'}</td>
  </tr>)}</tbody></table></div>
}

function PositionSnapshot({ trade }: { trade: TradeDetail }) {
  return <Panel title={`${trade.symbol} · 交易 #${trade.id}`} extra={<span className="chip">{tradeLabels[trade.status]}</span>}>
    {trade.quantity > 0 && !trade.complete && <Alert showIcon type="warning"
      title={trade.stop_breached ? '止损已穿透，退出风险估计不完整' : '估值或风险待核对'}
      description={trade.stop_breached ? `止损穿透 ${money(trade.penetration)}，请核对可执行退出价格。` : '行情更新前，最新价格和开放风险可能缺失。'} />}
    <dl className="details metrics lifecycle-metrics">
      <div><dt>当前持仓 / 可卖</dt><dd>{shares(trade.quantity)} / {shares(trade.sellable)}</dd></div>
      <div><dt>平均成本 / 最新价</dt><dd>{money(trade.average_cost)} / {money(trade.current_price)}</dd></div>
      <div><dt>持仓市值基准日</dt><dd>{trade.market_day ?? '—'}</dd></div>
      <div><dt>浮动盈亏 / 当前 R</dt><dd>{money(trade.unrealized_pnl)} / {fixed(trade.current_r)}</dd></div>
      <div><dt>冻结 N / 当前尺度 N</dt><dd>{fixed(trade.frozen_n)} / {fixed(trade.current_n)}</dd></div>
      <div><dt>冻结 R₀</dt><dd>{trade.frozen_r0 != null ? money(trade.frozen_r0) : `${money(trade.temporary_r0)} · 临时`}</dd></div>
      <div><dt>当前止损 / 下一加仓价</dt><dd>{money(trade.stop)} / {money(trade.next_add)}</dd></div>
      <div><dt>已登记 Unit</dt><dd>{trade.units.length}</dd></div>
      <div><dt>整笔成本风险 / 开放风险</dt><dd>{money(trade.cost_risk)} / {money(trade.open_risk)}</dd></div>
      <div><dt>剩余持仓独立成本风险</dt><dd>{money(trade.remaining_cost_risk)}</dd></div>
      <div><dt>累计买入 / 实际费用</dt><dd>{money(trade.buy_amount)} / {money(trade.total_fees)}</dd></div>
      <div><dt>最大资金占用</dt><dd>{money(trade.max_cash)}</dd></div>
      {trade.closed_at && <>
        <div><dt>完整交易净盈亏 / R 倍数</dt><dd>{money(trade.net_pnl)} / {fixed(trade.r_multiple)}</dd></div>
        <div><dt>持仓交易日</dt><dd>{trade.holding_sessions}{!trade.holding_sessions_complete && ' · 日历覆盖不全'}</dd></div>
        <div><dt>已实现退出原因</dt><dd>{trade.exit_reason || '—'}</dd></div>
      </>}
      <div><dt>收盘 MAE / MFE</dt><dd>{money(trade.mae)} / {money(trade.mfe)}</dd></div>
      <div><dt>最大成本 / 开放风险</dt><dd>{money(trade.max_cost_risk)} / {money(trade.max_open_risk)}</dd></div>
      <div><dt>最大止损穿透</dt><dd>{money(trade.max_stop_penetration)}</dd></div>
    </dl>
    <p className="field-help">{trade.estimation_limit}</p>
  </Panel>
}

function TradeControls({ trade }: { trade: TradeDetail }) {
  const client = useQueryClient()
  const [price, setPrice] = useState<string | null>(null)
  const add = useMutation({ mutationFn: (preview: boolean) => send<AddPreview>(`/positions/${trade.id}/add-plan`, 'POST', {
    preview, candidate_price: price || undefined,
  }), onSuccess: () => { for (const key of ['positions', 'plans', 'account', 'portfolio']) void client.invalidateQueries({ queryKey: [key] }) } })
  const stop = useMutation({ mutationFn: (values: Record<string, unknown>) =>
    send<{ new_stop: string; effective_at: string }>(`/positions/${trade.id}/stop`, 'POST', values),
  onSuccess: () => {
    for (const key of ['position', 'trade', 'positions', 'account', 'portfolio']) void client.invalidateQueries({ queryKey: [key] })
  } })
  const result = add.data
  return <div className="overview-grid">
    <Panel title="顺势加仓">
      {add.error && <ErrorNote error={add.error} />}
      {result?.plan_id && <Alert type="success" showIcon title={`加仓计划 #${result.plan_id} 已预占`} />}
      <Form layout="vertical"><Form.Item label="候选成交价"><InputNumber aria-label="候选成交价" stringMode min="0.01" value={price}
        placeholder={trade.next_add ?? '暂无候选触发价'} onChange={value => { setPrice(value); add.reset() }} /></Form.Item></Form>
      <div className="inline-actions"><Button onClick={() => add.mutate(true)} loading={add.isPending}>计算加仓</Button>
        <Button type="primary" disabled={!result?.valid || !!result.plan_id} onClick={() => add.mutate(false)}>确认加仓计划</Button></div>
      {result && <><dl className="details columns">
        <div><dt>加仓前 → 后数量</dt><dd>{shares(result.prior_quantity)} → {shares(result.total_shares)}</dd></div>
        <div><dt>新增 / 预计资金</dt><dd>{shares(result.shares)} 股 / {money(result.cash_required)}</dd></div>
        <div><dt>候选价 / 共同止损</dt><dd>{money(result.entry)} / {money(result.stop)}</dd></div>
        <div><dt>平均成本前 → 后</dt><dd>{money(result.prior_cost)} → {money(result.after_cost)}</dd></div>
        <div><dt>开放风险前 → 后</dt><dd>{money(result.prior_open_risk)} → {money(result.open_risk)}</dd></div>
        <div><dt>成本风险 / 新增预占</dt><dd>{money(result.cost_risk)} / {money(result.risk)}</dd></div>
      </dl>{!result.valid && <Alert type="warning" showIcon title="不可加仓" description={result.checks.filter(check => check.status === 'BLOCK').map(check => check.name).join('、')} />}</>}
    </Panel>
    <Panel title="止损管理">
      {trade.next_stop && <Alert showIcon type="info" title={`候选移动止损 ${money(trade.next_stop.price)}`}
        description={`最早生效 ${time(trade.next_stop.effective_at)}`} />}
      {stop.error && <ErrorNote error={stop.error} />}
      {stop.data && <Alert type="success" showIcon title={`止损已记录 · ${money(stop.data.new_stop)}`} description={`生效 ${time(stop.data.effective_at)}`} />}
      <Form layout="vertical" onFinish={values => stop.mutate(values)} initialValues={{ method: 'MANUAL', multiple: '2' }}>
        <div className="form-grid">
          <Form.Item name="method" label="止损方式"><Select options={['MANUAL', 'ATR_TRAIL', 'DONCHIAN_10', 'DONCHIAN_20'].map(value => ({ value, label: stopLabels[value] }))} /></Form.Item>
          <Form.Item name="price" label="手动止损价格"><InputNumber stringMode min="0.01" /></Form.Item>
          <Form.Item name="multiple" label="ATR 倍数"><InputNumber stringMode min="0.01" /></Form.Item>
          <Form.Item name="reason" label="止损调整原因" rules={[{ required: true }]}><Input /></Form.Item>
        </div>
        <Button type="primary" htmlType="submit" loading={stop.isPending}>保存止损</Button>
      </Form>
    </Panel>
  </div>
}

function ReviewPanel({ trade }: { trade: TradeDetail }) {
  const client = useQueryClient()
  const [form] = Form.useForm<Review>()
  const save = useMutation({ mutationFn: (values: Review) => send(`/trades/${trade.id}/review`, 'POST', values), onSuccess: () => {
    form.resetFields()
    void client.invalidateQueries({ queryKey: ['trade', trade.id] })
  } })
  return <Panel title="交易复盘" className="wide">
    {save.error && <ErrorNote error={save.error} />}
    <Form form={form} layout="vertical" onFinish={values => save.mutate(values)}>
      <div className="form-grid dense-grid">
        <Form.Item name="entry_logic" label="入场逻辑"><Input.TextArea /></Form.Item>
        <Form.Item name="exit_reason" label="退出原因"><Input.TextArea /></Form.Item>
        <Form.Item name="followed_rules" label="是否遵守规则"><Select allowClear options={[{ value: true, label: '是' }, { value: false, label: '否' }]} /></Form.Item>
        <Form.Item name="execution_issues" label="执行问题"><Input.TextArea /></Form.Item>
        <Form.Item name="improvements" label="改进建议"><Input.TextArea /></Form.Item>
      </div><Button type="primary" htmlType="submit" loading={save.isPending}>保存复盘</Button>
    </Form>
    {trade.reviews.map(item => <details className="stage" key={item.id}>
      <summary>{time(item.created_at)} · 复盘 #{item.id}</summary>
      <p>入场逻辑：{item.data.entry_logic || '—'}</p><p>退出原因：{item.data.exit_reason || '—'}</p>
      <p>规则执行：{item.data.followed_rules == null ? '未填写' : item.data.followed_rules ? '遵守' : '偏离'}</p>
      <p>执行问题：{item.data.execution_issues || '—'}</p><p>改进建议：{item.data.improvements || '—'}</p>
    </details>)}
  </Panel>
}

function TradeWorkspace({ id, log }: { id: number; log: boolean }) {
  const query = useQuery({ queryKey: [log ? 'trade' : 'position', id], queryFn: () => request<TradeDetail>(`/${log ? 'trades' : 'positions'}/${id}`) })
  const trade = query.data
  const bars = useQuery({ queryKey: ['trade-chart', trade?.symbol, trade?.closed_at],
    queryFn: () => request<Snapshot>(`/market/${trade?.symbol}/bars?adjustment=raw`), enabled: !!trade })
  if (query.error) return <ErrorNote error={query.error} />
  if (!trade) return <Loading />
  return <div className="lifecycle-stack">
    <PositionSnapshot trade={trade} />
    {!log && trade.quantity > 0 && <TradeControls trade={trade} />}
    <Panel title="日线与实际成交标记" extra={<span className="chip">不复权 · 成交与生效止损</span>}>
      {bars.error ? <ErrorNote error={bars.error} /> : bars.isPending ? <Loading /> :
        <Suspense fallback={<Loading />}><DailyChart bars={bars.data.bars} executions={trade.executions} stops={trade.stops} /></Suspense>}
    </Panel>
    <div className="overview-grid">
      <Panel title="批次持仓 · FIFO"><div className="table-wrap"><table className="lifecycle-table"><thead><tr>
        <th>买入日</th><th>Unit</th><th>剩余 / 买入</th><th>买入价</th><th>可卖日</th>
      </tr></thead><tbody>{trade.lots.map(lot => <tr key={lot.id}><td>{lot.day}</td><td>{lot.unit}</td>
        <td>{shares(lot.remaining)} / {shares(lot.quantity)}</td><td>{money(lot.price)}</td><td>{lot.sellable_on ?? '待日历确认'}</td></tr>)}</tbody></table></div></Panel>
      <Panel title="止损调整历史"><div className="table-wrap"><table className="lifecycle-table"><thead><tr>
        <th>方法 / 原因</th><th>原价 → 新价</th><th>生效时间</th>
      </tr></thead><tbody>{trade.stops.map((item, i) => <tr key={i}><td>{stopLabels[item.method] ?? item.method}<small>{item.reason}</small></td>
        <td>{money(item.old_stop)} → {money(item.new_stop)}</td><td>{time(item.effective_at)}</td></tr>)}</tbody></table></div></Panel>
      <Panel title="成交明细" className="wide"><ExecutionTable items={trade.executions} /></Panel>
      <Panel title="相关风险事件" className="wide"><EventTable events={trade.events} /></Panel>
      {log && <ReviewPanel trade={trade} />}
    </div>
  </div>
}

export function Positions({ onExecution }: { onExecution: () => void }) {
  const [selected, setSelected] = useState<number>()
  const positions = useQuery({ queryKey: ['positions'], queryFn: () => request<Trade[]>('/positions') })
  return <>
    <Header title="持仓管理" description="核对分批持仓、可卖数量、共同止损与下一次海龟加仓。"
      action={<Button type="primary" icon={<Icon name="plus"/>} onClick={onExecution}>录入实际成交</Button>} />
    <div className="lifecycle-stack">
      <Panel title="活跃持仓">{positions.error ? <ErrorNote error={positions.error} /> : positions.isPending ? <Loading /> :
        <TradeTable items={positions.data} select={setSelected} />}</Panel>
      {selected && <TradeWorkspace key={selected} id={selected} log={false} />}
    </div>
  </>
}

export function Trades() {
  const [filters, setFilters] = useState<Record<string, string>>({})
  const [selected, setSelected] = useState<number>()
  const query = useQuery({ queryKey: ['trades', filters],
    queryFn: () => request<Trade[]>('/trades?' + new URLSearchParams(Object.entries(filters).filter(([, value]) => value))) })
  return <>
    <Header title="交易日志" description="以首次建仓至持仓归零为一个交易周期，查看执行偏差与复盘。" />
    <div className="lifecycle-stack">
      <Panel title="交易记录">
        <Form layout="vertical" onFinish={setFilters}>
          <div className="form-grid dense-grid">
            <Form.Item name="symbol" label="筛选证券"><Input /></Form.Item>
            <Form.Item name="status" label="交易状态"><Select allowClear options={Object.entries(tradeLabels).map(([value, label]) => ({ value, label }))} /></Form.Item>
            <Form.Item name="from_date" label="入场开始日"><Input type="date" /></Form.Item>
            <Form.Item name="to_date" label="入场结束日"><Input type="date" /></Form.Item>
            <Form.Item name="strategy" label="策略标签"><Input /></Form.Item>
          </div><Button htmlType="submit">筛选交易</Button>
        </Form>
        {query.error ? <ErrorNote error={query.error} /> : query.isPending ? <Loading /> :
          <TradeTable items={query.data} select={setSelected} log />}
      </Panel>
      {selected && <TradeWorkspace key={selected} id={selected} log />}
    </div>
  </>
}
