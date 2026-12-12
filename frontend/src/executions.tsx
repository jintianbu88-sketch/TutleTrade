import { useRef, useState } from 'react'
import { Alert, Button, Form, Input, InputNumber, Select } from 'antd'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { refreshResearch, request, send } from './api'
import { fixed, money, shares, time } from './format'
import { eventLabels, executionLabels, shanghaiExecutionTime, shanghaiInput } from './lifecycle-format'
import type { Execution, ExecutionInput } from './lifecycle-types'
import type { Plan } from './types'
import { Empty, ErrorNote, Header, Loading, Panel } from './ui'

type InputValues = Omit<ExecutionInput, 'request_key' | 'execution_time'> & { execution_time: string; correction_reason?: string }
const clean = (values: InputValues) => Object.fromEntries(Object.entries(values).filter(([, value]) => value != null && value !== ''))

export function ExecutionTable({ items, onEdit }: { items: Execution[]; onEdit?: (item: Execution) => void }) {
  if (!items.length) return <Empty>暂无成交记录</Empty>
  return <div className="table-wrap"><table className="lifecycle-table"><thead><tr>
    <th>编号 / 证券</th><th>方向</th><th>数量</th><th>价格</th><th>费用</th><th>成交时间</th><th>状态 / 偏差</th>{onEdit && <th>操作</th>}
  </tr></thead><tbody>{items.map(item => <tr key={item.execution_id}>
    <td><strong>{item.instrument_id}</strong><small>成交 #{item.execution_id}{item.plan_id ? ` · 计划 #${item.plan_id}` : ''}</small></td>
    <td><span className={item.side === 'BUY' ? 'rise' : 'fall'}>{item.side === 'BUY' ? '买入' : '卖出'}</span><small>{item.execution_reason}</small></td>
    <td>{shares(item.quantity)}</td><td>{fixed(item.price)}</td><td>{money(item.fees)}</td><td>{time(item.execution_time)}</td>
    <td><span className={'state ' + (item.status === 'BOOKED' ? 'validated' : item.status === 'RECONCILIATION_REQUIRED' ? 'warning' : '')}>{executionLabels[item.status]}</span>
      {item.reconciliation_reason && <small>{item.reconciliation_reason}</small>}
      {item.violations?.length ? <small>{item.violations.map(value => eventLabels[value] ?? value).join(' · ')}</small> : null}
      {item.price_deviation != null && <small>价差 {fixed(item.price_deviation)} · 数量差 {shares(item.quantity_deviation)}<br/>费用差 {money(item.fee_deviation)} · 风险差 {money(item.risk_deviation)}</small>}
    </td>{onEdit && <td>{item.status !== 'SUPERSEDED' && <Button type="link" onClick={() => onEdit(item)}>更正</Button>}</td>}
  </tr>)}</tbody></table></div>
}

export function Executions() {
  const client = useQueryClient()
  const [form] = Form.useForm<InputValues>()
  const [editing, setEditing] = useState<Execution>()
  const [filter, setFilter] = useState('')
  const requestKey = useRef(crypto.randomUUID())
  const fills = useQuery({ queryKey: ['executions', filter], queryFn: () => request<Execution[]>('/executions' + (filter ? '?status=' + filter : '')) })
  const plans = useQuery({ queryKey: ['plans'], queryFn: () => request<Plan[]>('/plans') })
  const save = useMutation({
    mutationFn: (values: InputValues) => {
      const { correction_reason, ...input } = values
      const fact = { ...clean(input), request_key: requestKey.current, execution_time: shanghaiExecutionTime(input.execution_time) }
      return editing ? send<Execution>(`/executions/${editing.execution_id}/correct`, 'POST', {
        replacement: fact, reason: correction_reason,
      }) : send<Execution>('/executions', 'POST', fact)
    },
    onSuccess: () => {
      refreshResearch(client)
      requestKey.current = crypto.randomUUID()
      setEditing(undefined)
      form.resetFields()
      form.setFieldValue('execution_time', shanghaiInput())
      for (const name of ['executions', 'positions', 'position', 'trades', 'trade', 'plans', 'account', 'ledger', 'portfolio', 'events', 'cash-flows']) {
        void client.invalidateQueries({ queryKey: [name] })
      }
    },
  })
  function edit(fill: Execution) {
    requestKey.current = crypto.randomUUID()
    save.reset()
    setEditing(fill)
    const base: InputValues = { instrument_id: fill.instrument_id, plan_id: fill.plan_id, broker_execution_id: fill.broker_execution_id,
      side: fill.side, execution_reason: fill.execution_reason, quantity: fill.quantity, price: fill.price,
      commission: fill.commission, stamp_duty: fill.stamp_duty, transfer_fee: fill.transfer_fee, other_fees: fill.other_fees,
      source: fill.source, notes: fill.notes, reference_price: fill.reference_price, manual_n: fill.manual_n,
      manual_initial_stop: fill.manual_initial_stop, execution_time: shanghaiInput(new Date(fill.execution_time)), correction_reason: '' }
    form.setFieldsValue(base)
  }
  function reset() {
    setEditing(undefined)
    requestKey.current = crypto.randomUUID()
    save.reset()
    form.resetFields()
  }
  return <>
    <Header title="成交录入" description="按券商回报登记买卖、实际费用和成交时间。待核对记录会保留原始事实。" />
    <div className="overview-grid">
      <Panel title={editing ? `更正成交 #${editing.execution_id}` : '券商成交事实'} className="wide">
        {save.error && <ErrorNote error={save.error} />}
        {save.data && <Alert showIcon type={save.data.status === 'BOOKED' ? 'success' : 'warning'}
          title={`成交 #${save.data.execution_id} · ${executionLabels[save.data.status]}`} description={save.data.reconciliation_reason} />}
        <Form<InputValues> layout="vertical" form={form} onFinish={values => save.mutate(values)}
          initialValues={{ side: 'BUY', source: 'manual', execution_time: shanghaiInput() }}>
          <div className="form-grid dense-grid">
            <Form.Item name="instrument_id" label="成交证券代码" rules={[{ required: true, pattern: /^\d{6}$/ }]}><Input placeholder="例如 600519" /></Form.Item>
            <Form.Item name="plan_id" label="关联计划"><Select allowClear options={(plans.data ?? []).map(plan => ({ value: plan.id, label: `#${plan.id} · ${plan.symbol}` }))} /></Form.Item>
            <Form.Item name="side" label="买卖方向"><Select options={[{ value: 'BUY', label: '买入' }, { value: 'SELL', label: '卖出' }]} /></Form.Item>
            <Form.Item name="execution_time" label="实际成交时间（北京时间）" rules={[{ required: true }]}><Input type="datetime-local" /></Form.Item>
            <Form.Item name="quantity" label="实际成交股数" rules={[{ required: true }]}><InputNumber min={1} precision={0} /></Form.Item>
            <Form.Item name="price" label="实际成交价格" rules={[{ required: true }]}><InputNumber stringMode min="0.00000001" /></Form.Item>
            <Form.Item name="broker_execution_id" label="券商成交号"><Input /></Form.Item>
            <Form.Item name="reference_price" label="参考价格"><InputNumber stringMode min="0.00000001" /></Form.Item>
            {Object.entries({ commission: '佣金', stamp_duty: '印花税', transfer_fee: '过户费', other_fees: '其他费用' }).map(([name, label]) =>
              <Form.Item name={name} key={name} label={label}><InputNumber stringMode min="0" placeholder="0.00" /></Form.Item>)}
            <Form.Item name="manual_initial_stop" label="无计划时的初始止损"><InputNumber stringMode min="0.01" /></Form.Item>
            <Form.Item name="manual_n" label="无计划时的初始 N"><InputNumber stringMode min="0.0001" /></Form.Item>
            <Form.Item name="source" label="记录来源"><Input /></Form.Item>
            <Form.Item name="execution_reason" label="成交原因" rules={[{ required: true }]}><Input placeholder="首次买入、顺势加仓或退出原因" /></Form.Item>
          </div>
          <Form.Item name="notes" label="成交备注"><Input.TextArea rows={2} /></Form.Item>
          {editing && <Form.Item name="correction_reason" label="更正原因" rules={[{ required: true }]}><Input /></Form.Item>}
          <div className="inline-actions"><Button type="primary" htmlType="submit" loading={save.isPending}>{editing ? '提交冲销与重建' : '登记实际成交'}</Button>
            {editing && <Button onClick={reset}>退出更正</Button>}</div>
        </Form>
      </Panel>
      <Panel title="成交明细" className="wide" extra={<Select aria-label="筛选成交状态" value={filter} onChange={setFilter}
        options={[{ value: '', label: '全部状态' }, ...Object.entries(executionLabels).map(([value, label]) => ({ value, label }))]} />}>
        {fills.error ? <ErrorNote error={fills.error} /> : fills.isPending ? <Loading /> : <ExecutionTable items={fills.data} onEdit={item => {
          edit(item)
          window.scrollTo({ top: 0, behavior: 'smooth' })
        }} />}
      </Panel>
    </div>
  </>
}
