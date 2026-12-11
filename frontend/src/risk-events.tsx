import { useState } from 'react'
import { Alert, Button, Form, Input, InputNumber, Select, Switch } from 'antd'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { refreshResearch, request, send } from './api'
import { money, time } from './format'
import { shanghaiInput } from './lifecycle-format'
import type { CorporateAction, RiskEvent, Trade } from './lifecycle-types'
import { EventTable } from './positions'
import { Empty, ErrorNote, Header, Loading, Panel } from './ui'

type CashFlow = { id?: number; event_id?: number; kind: string; amount: string; created_at?: string; occurred_at?: string }
type CashLedger = { balance: string; withdrawable: string | null; receivables: string; items: CashFlow[] }
type AccountSnapshot = { day: string; complete: boolean; data: { cash: string; equity: string | null; receivables: string; invalidated_by_correction?: boolean } }
const actionLabel: Record<string, string> = { DIVIDEND: '现金分红', BONUS: '送股', TRANSFER: '转增', SPLIT: '拆股', MERGE: '并股', COMPLEX: '复杂事项' }
const flowLabels: Record<string, string> = { BUY: '买入支出', SELL: '卖出收入', DIVIDEND: '现金分红', CASH_ADJUST: '人工对账调整',
  EXECUTION_CORRECTION: '成交冲销和重建', EXPERIMENT_INITIALIZATION: '实验账户初始化' }

export function CashBook() {
  const query = useQuery({ queryKey: ['cash-flows'], queryFn: () => request<CashLedger>('/account/cash-flows') })
  const snapshots = useQuery({ queryKey: ['account-snapshots'], queryFn: () => request<AccountSnapshot[]>('/account/snapshots') })
  const client = useQueryClient()
  const [form] = Form.useForm()
  const adjust = useMutation({ mutationFn: (values: { amount: string; reason: string; equity_before?: string; valuation_source?: string; flow_class?: 'EXTERNAL' | 'RECONCILIATION' }) =>
    send('/account/cash-flows', 'POST', { ...values, request_key: crypto.randomUUID() }), onSuccess: () => {
    form.resetFields()
    refreshResearch(client)
    for (const key of ['cash-flows', 'account', 'ledger', 'portfolio']) void client.invalidateQueries({ queryKey: [key] })
  } })
  return <div className="overview-grid">
    <Panel title="现金对账" className="wide">
      {query.error ? <ErrorNote error={query.error} /> : !query.data ? <Loading /> : <>
        <dl className="details metrics"><div><dt>账本现金</dt><dd>{money(query.data.balance)}</dd></div>
          <div><dt>已确认应收资产</dt><dd>{money(query.data.receivables)}</dd></div>
          <div><dt>券商可取</dt><dd>{query.data.withdrawable == null ? '暂无券商数据' : money(query.data.withdrawable)}</dd></div></dl>
        <div className="table-wrap"><table><thead><tr><th>时间</th><th>流水类型</th><th>金额</th></tr></thead>
          <tbody>{query.data.items.map(row => <tr key={row.event_id ? 'event-' + row.event_id : 'initial-' + row.id}>
            <td>{time(row.occurred_at ?? row.created_at)}</td><td>{flowLabels[row.kind] ?? row.kind}</td><td>{money(row.amount)}</td>
          </tr>)}</tbody></table></div>
      </>}
    </Panel>
    <Panel title="人工调整流水">
      {adjust.error && <ErrorNote error={adjust.error} />}
      {adjust.isSuccess && <Alert type="success" showIcon title="已保存调整流水" />}
      <Form form={form} layout="vertical" initialValues={{ flow_class:'EXTERNAL' }} onFinish={values => adjust.mutate(values)}>
        <Form.Item name="flow_class" label="资金流水性质"><Select options={[{value:'EXTERNAL',label:'外部存取款'},{value:'RECONCILIATION',label:'已确认对账调整'}]}/></Form.Item>
        <Form.Item name="amount" label="调整金额（划出为负）" rules={[{ required: true }]}><InputNumber stringMode /></Form.Item>
        <Form.Item name="equity_before" label="转账前核验权益"><InputNumber stringMode min="0.01" /></Form.Item>
        <Form.Item name="valuation_source" label="转账前估值依据"><Input /></Form.Item>
        <Form.Item name="reason" label="调整原因及对账依据" rules={[{ required: true }]}><Input.TextArea /></Form.Item>
        <Button type="primary" htmlType="submit" loading={adjust.isPending}>保存调整流水</Button>
      </Form>
    </Panel>
    <Panel title="每日账本快照">
      {snapshots.error ? <ErrorNote error={snapshots.error} /> : snapshots.isPending ? <Loading /> :
        snapshots.data.length ? <div className="table-wrap"><table><thead><tr><th>交易日</th><th>现金</th><th>权益</th><th>状态</th></tr></thead>
          <tbody>{snapshots.data.map(row => <tr key={row.day}><td>{row.day}</td><td>{money(row.data.cash)}</td>
            <td>{row.data.invalidated_by_correction ? '待补算' : money(row.data.equity)}</td><td>{row.complete ? '完整' : '待核对'}</td></tr>)}</tbody>
        </table></div> : <Empty>尚无收盘快照</Empty>}
    </Panel>
  </div>
}

function CorporatePanel() {
  const client = useQueryClient()
  const [form] = Form.useForm()
  const actions = useQuery({ queryKey: ['actions'], queryFn: () => request<CorporateAction[]>('/corporate-actions') })
  const trades = useQuery({ queryKey: ['trades'], queryFn: () => request<Trade[]>('/trades') })
  const add = useMutation({ mutationFn: (data: Record<string, unknown>) => send('/corporate-actions', 'POST',
    Object.fromEntries(Object.entries(data).filter(([, value]) => value != null && value !== ''))), onSuccess: () => {
    form.resetFields()
    for (const key of ['actions', 'events', 'account']) void client.invalidateQueries({ queryKey: [key] })
  } })
  return <div className="overview-grid">
    <Panel title="登记公司行为">
      {add.error && <ErrorNote error={add.error} />}
      {add.isSuccess && <Alert showIcon type="success" title="已登记，等待每日处理" />}
      <Form form={form} layout="vertical" initialValues={{ kind: 'DIVIDEND' }} onFinish={values => add.mutate(values)}>
        <div className="form-grid">
          <Form.Item name="trade_id" label="关联交易" rules={[{ required: true }]}><Select options={(trades.data ?? []).map(trade => ({ value: trade.id, label: `${trade.symbol} · #${trade.id}` }))} /></Form.Item>
          <Form.Item name="kind" label="行为类型"><Select options={Object.entries(actionLabel).map(([value, label]) => ({ value, label }))} /></Form.Item>
          <Form.Item name="external_key" label="公告事项标识" rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item name="source" label="公告来源" rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item name="announcement_date" label="公告日期" rules={[{ required: true }]}><Input type="date" /></Form.Item>
          <Form.Item name="record_date" label="股权登记日" rules={[{ required: true }]}><Input type="date" /></Form.Item>
          <Form.Item name="ex_date" label="除权日" rules={[{ required: true }]}><Input type="date" /></Form.Item>
          <Form.Item name="payment_date" label="到账日"><Input type="date" /></Form.Item>
          <Form.Item name="cash_amount" label="对应交易实收金额"><InputNumber stringMode min="0" /></Form.Item>
          <Form.Item name="share_factor" label="数量调整系数"><InputNumber stringMode min="0.0001" /></Form.Item>
          <Form.Item name="price_factor" label="价格调整系数"><InputNumber stringMode min="0.0001" /></Form.Item>
        </div><Button type="primary" htmlType="submit" loading={add.isPending}>登记公司行为</Button>
      </Form>
    </Panel>
    <Panel title="公司行为清单">{actions.error ? <ErrorNote error={actions.error} /> : actions.isPending ? <Loading /> :
      actions.data.length ? <div className="table-wrap"><table><thead><tr><th>行为 / 交易</th><th>除权日</th><th>状态</th></tr></thead>
        <tbody>{actions.data.map(item => <tr key={item.id}><td>{actionLabel[item.data.kind]} · #{item.trade_id}<small>{item.data.source}</small></td>
          <td>{item.data.ex_date}</td><td>{item.status === 'APPLIED' ? '已处理' : '待处理'}</td></tr>)}</tbody></table></div> : <Empty>暂无公司行为记录</Empty>}
    </Panel>
  </div>
}

export function RiskEvents() {
  const client = useQueryClient()
  const [pending, setPending] = useState(false)
  const [day, setDay] = useState(shanghaiInput().slice(0, 10))
  const events = useQuery({ queryKey: ['events', pending], queryFn: () => request<RiskEvent[]>('/risk/events' + (pending ? '?unacknowledged=true' : '')) })
  const acknowledge = useMutation({ mutationFn: (id: number) => send(`/risk/events/${id}/acknowledge`, 'POST'),
    onSuccess: () => void client.invalidateQueries({ queryKey: ['events'] }) })
  const sync = useMutation({ mutationFn: () => send<{ day: string; complete: boolean; status: string }>('/jobs/daily-sync?day=' + encodeURIComponent(day), 'POST'),
    onSuccess: () => {
      refreshResearch(client)
      for (const key of ['events', 'actions', 'positions', 'position', 'trades', 'account', 'cash-flows', 'account-snapshots']) {
        void client.invalidateQueries({ queryKey: [key] })
      }
    },
  })
  return <>
    <Header title="风险事件中心" description="核对止损、加仓、行情和公司行为。收盘任务生成风险记录及估值快照。" />
    <div className="lifecycle-stack">
      <Panel title="收盘任务" extra={<span className="chip">北京时间</span>}>
        <div className="inline-actions"><Input type="date" aria-label="补算交易日" value={day} onChange={event => setDay(event.target.value)} />
          <Button type="primary" onClick={() => sync.mutate()} loading={sync.isPending} disabled={!day}>手动补算</Button></div>
        {sync.error && <ErrorNote error={sync.error} />}
        {sync.data && <Alert type={sync.data.complete ? 'success' : 'warning'} showIcon
          title={`${sync.data.day} · ${sync.data.complete ? '已保存收盘快照' : '快照或日历待核验'}`} />}
      </Panel>
      <Panel title="待处理事项" extra={<span className="inline-actions"><Switch checked={pending} onChange={setPending} aria-label="仅看未确认" />仅看未确认</span>}>
        {acknowledge.error && <ErrorNote error={acknowledge.error} />}
        {events.error ? <ErrorNote error={events.error} /> : events.isPending ? <Loading /> : <EventTable events={events.data} acknowledge={id => acknowledge.mutate(id)} />}
      </Panel>
      <CorporatePanel />
      <CashBook />
    </div>
  </>
}
