import { useState } from 'react'
import { Alert, Button, Form, Input, InputNumber, Select } from 'antd'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError, request, send } from './api'
import { fixed, money, pct, shares, time } from './format'
import { sourceName } from './market'
import { planStatus } from './overview'
import type { Calculation, Check, Plan, Profile, Spec } from './types'
import { Empty, ErrorNote, Header, Icon, Loading, Panel } from './ui'

const blank: Spec = { symbol: '', entry: '', mode: 'fixed', strategy: '', entry_reason: '', exit_rule: '' }
const statusText = { PASS: '通过', WARNING: '预警', BLOCK: '拦截' }

function checkValue(value: Check['current']) {
  if (value == null) return '—'
  return typeof value === 'number' || /^-?\d+\.\d+$/.test(value) ? fixed(value) : value
}

function Checks({ checks }: { checks: Check[] }) {
  return <div className="table-wrap"><table className="checks"><thead><tr><th>检查项</th><th>当前</th><th>计划后</th><th>上限 / 要求</th><th>结果</th><th>说明</th></tr></thead>
    <tbody>{checks.map(check => <tr key={check.name}><td>{check.name}</td><td>{checkValue(check.current)}</td>
      <td>{checkValue(check.after)}</td><td>{checkValue(check.limit)}</td>
      <td><span className={'state ' + check.status.toLowerCase()}>{statusText[check.status]}</span></td><td>{check.reason}</td></tr>)}</tbody>
  </table></div>
}

function CalculationPanel({ result }: { result?: Calculation }) {
  if (!result) return <Panel title="计算预览"><Empty>填写计划并计算，查看预估头寸和逐项校验。</Empty></Panel>
  const m = result.indicators
  return <Panel title="计算预览" extra={<span className={'state ' + (result.valid ? 'pass' : 'block')}>{result.valid ? '校验通过' : '风险拦截'}</span>}>
    <div className="result-totals">
      <div><span>最大可买数量</span><strong>{shares(result.shares)} <small>股</small></strong></div>
      <div><span>初始止损</span><strong>{money(result.stop)}</strong></div>
      <div><span>预计止损亏损</span><strong>{money(result.risk)}</strong></div>
    </div>
    <dl className="details metrics">
      <div><dt>账户权益</dt><dd>{money(result.equity)}</dd></div><div><dt>可用资金</dt><dd>{money(result.available_cash)}</dd></div>
      <div><dt>单笔预算</dt><dd>{money(result.risk_budget)}</dd></div><div><dt>每股风险</dt><dd>{money(result.per_share_risk)}</dd></div>
      <div><dt>名义买入金额</dt><dd>{money(result.notional)}</dd></div><div><dt>预计买入支出</dt><dd>{money(result.cash_required)}</dd></div>
      <div><dt>预计买入费用</dt><dd>{money(result.buy_fee)}</dd></div><div><dt>预计卖出费用</dt><dd>{money(result.sell_fee)}</dd></div>
      <div><dt>预计滑点</dt><dd>{money(result.slippage)}</dd></div><div><dt>实际计划风险</dt><dd>{pct(result.risk_ratio)}</dd></div>
      <div><dt>单股资金占比</dt><dd>{pct(result.symbol_ratio)}</dd></div><div><dt>计划交易日</dt><dd>{result.trade_day}</dd></div>
      <div><dt>收盘价</dt><dd>{fixed(m.price)}</dd></div><div><dt>MA20</dt><dd>{fixed(m.ma20)}</dd></div>
      <div><dt>MA60</dt><dd>{fixed(m.ma60)}</dd></div><div><dt>海龟理论 Unit</dt><dd>{fixed(result.turtle_unit)} 股</dd></div>
    </dl>
    <div className="quote-source muted">{result.provider ? `${sourceName[result.provider] ?? result.provider} · 不复权 · ${m.date ?? '无行情日期'} · ATR${m.atr_period ?? ''} ${fixed(m.atr)} · 更新 ${time(result.as_of)}` : '暂无行情快照'}</div>
    {result.limiting_factors.length > 0 && <div className="industry-list">{result.limiting_factors.map(name => <span className="chip" key={name}>{name}</span>)}</div>}
    <h3>逐项风险校验</h3><Checks checks={result.checks} />
    <h3>候选加仓路径</h3>
    {result.add_path.length ? result.add_path.map(stage => <details className="stage" key={stage.unit}>
      <summary>Unit {stage.unit} · {money(stage.price)} · {stage.quantity ? `加仓 ${shares(stage.quantity)} 股` : '不可加仓'}</summary>
      <dl className="details metrics">
        <div><dt>累计股数</dt><dd>{shares(stage.total_shares)}</dd></div><div><dt>累计投入</dt><dd>{money(stage.cash)}</dd></div>
        <div><dt>平均买入成本</dt><dd>{money(stage.average)}</dd></div><div><dt>共同止损</dt><dd>{money(stage.stop)}</dd></div>
        <div><dt>成本风险</dt><dd>{money(stage.cost_risk)}</dd></div><div><dt>开放风险</dt><dd>{money(stage.open_risk)}</dd></div>
        <div><dt>剩余风险预算</dt><dd>{money(stage.remaining_risk)}</dd></div>
      </dl><Checks checks={stage.checks} />
    </details>) : <Empty>当前计算没有候选加仓阶段</Empty>}
  </Panel>
}

export function Plans({ initialSymbol }: { initialSymbol: string }) {
  const [form] = Form.useForm<Spec>()
  const [selected, setSelected] = useState<Plan>()
  const [result, setResult] = useState<Calculation>()
  const [changed, setChanged] = useState(false)
  const client = useQueryClient()
  const listing = useQuery({ queryKey: ['plans'], queryFn: () => request<Plan[]>('/plans') })
  const profiles = useQuery({ queryKey: ['profiles'], queryFn: () => request<Profile[]>('/risk/profiles') })
  const profile = profiles.data?.[0]
  const calculate = useMutation({ mutationFn: (spec: Spec) => send<Calculation>('/plans/calculate', 'POST', spec), onSuccess: setResult })
  const update = useMutation({
    mutationFn: ({ path, method, value }: { path: string; method: string; value?: unknown }) => send<Plan>(path, method, value),
    onSuccess: plan => {
      setSelected(plan)
      setChanged(false)
      setResult(plan.validation_snapshot ?? undefined)
      for (const key of ['plans', 'account', 'portfolio']) void client.invalidateQueries({ queryKey: [key] })
    },
    onError: error => {
      if (error instanceof ApiError && error.detail && typeof error.detail === 'object' && 'calculation' in error.detail) {
        setResult(error.detail.calculation as Calculation)
      }
      void client.invalidateQueries({ queryKey: ['plans'] })
    },
  })
  function select(plan?: Plan) {
    setSelected(plan)
    setResult(plan?.validation_snapshot ?? undefined)
    update.reset()
    calculate.reset()
    setChanged(false)
    form.resetFields()
    form.setFieldsValue(plan?.spec ?? { ...blank, symbol: initialSymbol })
  }
  async function submit(action: 'calculate' | 'save') {
    const values = await form.validateFields().catch(() => undefined)
    if (!values) return
    const spec = Object.fromEntries(Object.entries(values).filter(([, value]) => value !== '' && value != null)) as Spec
    if (action === 'calculate') calculate.mutate(spec)
    else update.mutate(selected
      ? { path: '/plans/' + selected.id, method: 'PATCH', value: { ...spec, revision: selected.revision } }
      : { path: '/plans', method: 'POST', value: spec })
  }
  const editable = !selected || (!selected.spec.lifecycle_trade_id && ['DRAFT', 'VALIDATED'].includes(selected.status))
  const remainingCancelable = selected && ['VALIDATED', 'PARTIALLY_FILLED'].includes(selected.status) && !editable
  return <>
    <Header title="交易计划" description="输入交易设想，核对头寸、止损和可用风险额度。"
      action={<Button icon={<Icon name="plus" />} onClick={() => select()}>新建草稿</Button>} />
    <div className="plans-grid">
      <Panel title={selected ? `计划 #${selected.id}` : '计划参数'} extra={<span className="chip">
        {selected ? planStatus[selected.status] : `配置 v${profile?.id ?? '—'}`}</span>}>
        {update.error && <ErrorNote error={update.error} />}
        {calculate.error && <ErrorNote error={calculate.error} />}
        {selected && selected.status === 'DRAFT' && selected.validation_snapshot && selected.profile_id !== profile?.id &&
          <Alert type="warning" showIcon title="配置已更新，需重新校验" />}
        {selected?.expires_at && selected.status === 'VALIDATED' && <p className="muted">有效至 {time(selected.expires_at)}（北京时间）</p>}
        <Form<Spec> form={form} layout="vertical" initialValues={{ ...blank, symbol: initialSymbol }}
          disabled={!editable} onValuesChange={() => { setChanged(true); setResult(undefined) }}>
          <div className="form-grid">
            <Form.Item name="symbol" label="股票代码" rules={[{ required: true, pattern: /^\d{6}$/, message: '请输入六位股票代码' }]}><Input inputMode="numeric" placeholder="例如 600519" /></Form.Item>
            <Form.Item name="entry" label="计划入场价格" rules={[{ required: true, message: '请输入入场价格' }]}><InputNumber stringMode min="0.01" step="0.01" placeholder="元 / 股" /></Form.Item>
            <Form.Item name="mode" label="头寸计算模式"><Select options={[{ value: 'fixed', label: '固定风险' }, { value: 'turtle', label: '原版海龟 Unit' }]} /></Form.Item>
            <Form.Item name="risk_ratio" label="风险比例"><InputNumber stringMode min="0" max="1" step="0.001" placeholder={String(profile?.parameters.first_risk ?? '0.005')} /></Form.Item>
            <Form.Item name="stop_multiple" label="ATR 止损倍数"><InputNumber stringMode min="0.01" step="0.1" placeholder={String(profile?.parameters.stop_multiple ?? '2')} /></Form.Item>
            <Form.Item name="add_interval" label="加仓间隔（N）"><InputNumber stringMode min="0.01" step="0.1" placeholder={String(profile?.parameters.add_interval ?? '0.5')} /></Form.Item>
            <Form.Item name="max_units" label="最大 Unit 数量"><InputNumber min={1} max={4} precision={0} placeholder={String(profile?.parameters.max_units ?? 4)} /></Form.Item>
            <Form.Item name="trade_day" label="指定交易日"><Input type="date" /></Form.Item>
            <Form.Item name="target" label="目标价格（可选）"><InputNumber stringMode min="0.01" step="0.01" /></Form.Item>
            <Form.Item name="strategy" label="入场策略"><Input maxLength={200} /></Form.Item>
            <Form.Item name="tags" label="研究标签"><Select mode="tags" tokenSeparators={[',', '，']} /></Form.Item>
          </div>
          <p className="field-help">风险比例使用小数，例如 0.005 表示 0.50%。留空使用当前风险配置。</p>
          <Form.Item name="entry_reason" label="入场理由"><Input.TextArea rows={2} maxLength={2000} /></Form.Item>
          <Form.Item name="exit_rule" label="退出规则"><Input.TextArea rows={2} maxLength={2000} /></Form.Item>
        </Form>
        {editable && <div className="inline-actions">
          <Button loading={calculate.isPending} onClick={() => void submit('calculate')}>计算头寸</Button>
          <Button loading={update.isPending} onClick={() => void submit('save')}>{selected ? '保存修改' : '保存草稿'}</Button>
          {selected && <Button type="primary" disabled={changed || update.isPending || calculate.isPending}
            onClick={() => update.mutate({ path: `/plans/${selected.id}/validate`, method: 'POST' })}>{selected.status === 'VALIDATED' ? '重新校验' : '确认计划'}</Button>}
          {selected && <Button danger disabled={update.isPending} onClick={() => update.mutate({ path: `/plans/${selected.id}/cancel`, method: 'POST' })}>取消计划</Button>}
        </div>}
        {remainingCancelable && <Button danger disabled={update.isPending} onClick={() => update.mutate({
          path: `/plans/${selected.id}/cancel`, method: 'POST',
        })}>取消剩余计划</Button>}
      </Panel>
      {selected?.spec.lifecycle_trade_id ? <Panel title="海龟加仓计划">
        <p>关联交易 #{selected.spec.lifecycle_trade_id}</p><p>已成交 {shares(selected.filled_quantity)} 股 · 当前预占 {money(selected.reserved_cash)}</p>
      </Panel> : <CalculationPanel result={result} />}
      <Panel title="已保存计划" className="wide">
        {listing.error ? <ErrorNote error={listing.error} /> : listing.isPending ? <Loading /> : listing.data.length === 0 ? <Empty>暂无已保存计划</Empty> :
          <div className="table-wrap"><table><thead><tr><th>计划</th><th>入场价格</th><th>交易日</th><th>配置版本</th><th>状态</th><th>预占资金</th></tr></thead>
            <tbody>{listing.data.map(plan => <tr key={plan.id}><td><Button type="link" onClick={() => select(plan)}>{plan.symbol} · #{plan.id}</Button></td>
              <td>{money(plan.spec.entry)}</td><td>{plan.spec.trade_day ?? '—'}</td><td>v{plan.profile_id}</td>
              <td><span className={'state ' + plan.status.toLowerCase()}>{planStatus[plan.status]}</span></td>
              <td>{money(plan.reserved_cash)}</td></tr>)}</tbody>
          </table></div>}
      </Panel>
    </div>
  </>
}
